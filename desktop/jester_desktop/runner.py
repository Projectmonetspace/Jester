"""Runs tasks on the real desktop behind the HUD.

The agent loop runs on a worker thread. The HUD, command bar and listeners stay on the GUI
thread. QtInteraction is the loop's Interaction: approvals, hand-offs, questions and point mode
are answered only by a physical click on the HUD (or Stop), never by anything on the screen.
"""
from __future__ import annotations

import logging
import queue
import re
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from jester_core import clauses, conductor, history, memory
from jester_core.budget import Budget
from jester_core.config import Config
from jester_core.datatypes import ActionResult, Observation
from jester_core.history import History
from jester_core.loop import Agent, AgentControl, Begun, TaskResult, warm
from jester_core.memory import Memory
from jester_core.providers.router import Router
from jester_core.safety.gate import RiskGate
from jester_core.schedule import Schedules, is_briefing, parse
from jester_core.secrets import hide_secrets
from jester_core.skills import Skills
from jester_core.stats import Said, same
from jester_core.tools import documents
from jester_core.taskstore import MARK, TaskStore, done_steps, handover_text, resume_text
from jester_core.tools.kit import Kit
from jester_core.usage import UsageTracker

from . import pdf
from .background import APPROVAL_S, CARD_S, Background, Job
from .device import DesktopDevice
from .guard import DEFAULT_HOTKEYS, Guard
from .link import ScreenLink
from .page import PageLink
from .together import RemoteAsk, Together, also

log = logging.getLogger(__name__)
documents.make_pdf = pdf.write

EARLY_WAIT_S = 20.0       # after the longest sentence: until its text must be there
WATCH_STATES = {"thinking", "acting"}  # strict: any input of yours while Jester works pauses it
SHARE_WATCH_STATES = {"acting"}        # share (default): only while it is using the mouse or keyboard
READY_AFTER_S = 1.6                    # the done tick shows this long before the pill waits for the next task
TOAST_MS = 2600
MAX_QUEUE = 20
EXPIRE_S = 6 * 3600.0
RESUME = re.compile(r"^(please )?(resume|continue|carry on|finish (it|that|the (last|old) (one|task)))( it| please)?[.!]?$",
                    re.I)
FORGET = re.compile(r"^(forget|drop|skip|never ?mind) (it|that|the (last|old) (one|task))[.!]?$", re.I)


class QtInteraction:
    def __init__(self, post: Callable[[dict[str, Any]], None], guard: Guard | None,
                 watch: set[str] | None = None) -> None:
        self.post = post
        self.guard = guard
        self.watch = watch if watch is not None else WATCH_STATES
        self.answers: queue.Queue[tuple[str, str]] = queue.Queue()
        self.last_state = "hidden"
        self.queued: Callable[[], list[str]] = list
        self.asking = False
        self.say: Callable[[str], None] = lambda text: None  # read aloud (the app decides whether to)
        self.needs_you: Callable[[str], None] | None = None  # a scheduled task: you may not be looking, so notify
        self.remote: RemoteAsk | None = None   # your phone may answer too

    # ---------------------------------------------------------------- loop → HUD

    def hud(self, state: dict[str, Any]) -> None:
        self.last_state = state.get("state", "hidden")
        if self.guard is not None:
            if self.last_state in self.watch:
                if not self.guard.armed:
                    self.guard.arm(_pointer())
            else:
                self.guard.disarm()
        state.setdefault("queue", self.queued())
        self.post(state)
        if self.remote is not None:
            self.remote.hud(state)

    def _also(self, kind: str, prompt: str, category: str = "", limit_s: float | None = None) -> also:
        return also(self.remote, kind, prompt, category, limit_s, lambda k, text: self.answers.put((k, text)))

    def _drain(self) -> None:
        while True:
            try:
                self.answers.get_nowait()
            except queue.Empty:
                return

    def _wait(self, control: AgentControl, accept: set[str], timeout_s: float | None = None) -> tuple[str, str]:
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        while not control.stopped:
            if deadline is not None and time.monotonic() > deadline:
                return "timeout", ""
            try:
                kind, text = self.answers.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind in accept or kind == "stop":
                return kind, text
        return "stop", ""

    # ---------------------------------------------------------------- Interaction

    def _call(self, text: str) -> None:
        if self.needs_you is not None:
            self.needs_you(text)

    def approve(self, prompt: str, category: str, timeout_s: float, control: AgentControl) -> bool:
        self._drain()
        self._call(prompt)
        said = prompt if len(prompt) <= 160 else prompt[:140] + "… The rest is on the card."
        self.say(f"{hide_secrets(said)} Click Approve if that's right.")  # only a click approves, never a voice
        with self._also("approve", prompt, category, timeout_s):
            kind, _ = self._wait(control, {"approve", "cancel"}, timeout_s + 0.5)  # the HUD ring cancels at timeout_s
        return kind == "approve"

    def handoff(self, prompt: str, control: AgentControl) -> bool:
        self._drain()
        self._call(prompt)
        with self._also("handoff", prompt):
            kind, _ = self._wait(control, {"resume"})
        return kind == "resume"

    def ask(self, question: str, control: AgentControl) -> str | None:
        self._drain()
        self._call(question)
        self.asking = True
        try:
            self.post({"state": "paused", "text": question[:200], "buttons": ["stop"], "ask": True,
                       "reply": question[:600]})
            self.say(question)
            with self._also("ask", question):
                kind, text = self._wait(control, {"answer"})
        finally:
            self.asking = False
            self.post({"_keep": True, "reply": ""})
        return text if kind == "answer" else None

    def point(self, point: tuple[int, int], label: str, shape: str, control: AgentControl) -> bool:
        self._drain()
        kind, _ = self._wait(control, {"done"})
        return kind == "done"


def _pointer() -> tuple[float, float] | None:
    from .capture import pointer_position
    return pointer_position()


@dataclass
class _Early:
    """An app that opens while you are still speaking (begin_early). Its sentence may still turn out to be another one."""

    app: Said                       # its name, with the number of the sentence and when things happened
    have: Sequence[str]             # the apps there were to choose from
    thread: threading.Thread | None = None
    ok: bool | None = None          # None: still opening
    undo: Any = None                # how to put things back, if that can be done
    over: threading.Event = field(default_factory=threading.Event)     # nobody waits for its sentence any more


class Session:
    """One desktop session: HUD + device + guard, running one task at a time.

    Everything you say or type goes through submit(). While a task runs, the conductor decides
    whether a new message steers it, waits in the queue, replaces it or stops it. When a task
    ends, the next queued one starts; with nothing queued, a resident session waits in the
    "ready" state with its reply on the screen instead of closing.
    """

    @property
    def kit(self) -> Kit | None:
        """Files, MCP connections, browser: what you turned on besides the screen."""
        return self._kit

    @kit.setter
    def kit(self, kit: Kit | None) -> None:
        self._kit = kit
        if (lists := getattr(kit, "lists", None)) is not None:
            lists.workers = lambda: self.background.admission.site_slots(self.cfg.browser.get("capacity", "auto"))

    def __init__(self, cfg: Config, hud: Any, *, router: Any = None, device: DesktopDevice | None = None,
                 on_finished: Callable[[TaskResult], None] | None = None, resident: bool = False,
                 store: TaskStore | None = None, kit: Kit | None = None) -> None:
        self.cfg = cfg
        self._memory: Memory | None = None
        self.suggestions: Any = None  # only allocated by the local Tools session opt-in
        self._skills: Skills | None = None
        self._last_good: tuple[str, list[Any], str] | None = None  # the last task that worked, to save as a skill
        self.kit = kit
        self.hush: Callable[[], None] = lambda: None   # stop talking (set by the app with a voice)
        self.resident = resident
        self.queue: list[tuple[str, str | None]] = []
        # The resident app keeps its tasks on disk: a crash is offered back with "resume", never re-run blindly.
        self.store = store if store is not None else (TaskStore() if resident else None)
        self.recovered = self.store.recover() if self.store is not None else None
        self.current = ""
        self.active_usage = None
        self.step = 0
        self.tasks_changed: Callable[[], None] = lambda: None
        self.on_tasks: Callable[[], None] = lambda: None
        self._lock = threading.RLock()
        self._cancel_epoch = 0
        self._soft_stop = False     # the conductor stopped this task: carry on with the queue
        self._gen = 0               # bumps on every start, so a late "ready" never covers a new task
        self._router_cache: Any = None
        self._expiry: threading.Timer | None = None   # when the oldest part of the history is to go
        self._budget: Budget | None = None            # of the request on screen
        self.ready_text = "Ready for the next task"
        self.away_text = ""         # hands-free: what the pill says once it wants the wake word
        self.ready_idle_s = 0.0     # >0 (hands-free): listen without the wake word only this long
        self.ready_open = False     # the waiting pill is listening without the wake word
        self.ready_free: Callable[[], bool] = lambda: True   # may it, right now? (set by the app)
        self.conversation_over: Callable[[], None] = lambda: None   # nobody is talking to Jester any more
        self._ready_seq = 0
        self.hud = hud
        self.router = router
        self.link = ScreenLink()
        desk = dict(getattr(cfg, "desktop", {}) or {})
        self.device = device or DesktopDevice(desk, self.link,
                                              max_elements=int(cfg.observation.get("max_elements", 150)))
        self.device.link = self.link
        self.guard = Guard(self.device.injected, hotkeys={**DEFAULT_HOTKEYS, **dict(desk.get("hotkeys") or {})},
                           deadband_px=float(desk.get("takeover_deadband_px", 8)))
        strict = str(desk.get("pointer", "share")) == "strict"
        self.ui = QtInteraction(hud.post, self.guard, WATCH_STATES if strict else SHARE_WATCH_STATES)
        self.ui.queued = self.queued_texts
        if not strict:  # while Jester works through the page, you can go on using the mouse without pausing it
            self.device.on_hands = lambda using: self.guard.arm(_pointer()) if using else self.guard.disarm()
        self.device.on_wait = lambda text: hud.post({"state": "acting", "text": text})
        self.device.hears = lambda: self.guard.listening
        self.control: AgentControl | None = None
        self.thread: threading.Thread | None = None
        self.on_finished = on_finished or (lambda res: None)
        self.result: TaskResult | None = None
        self._review_window = False
        self._reviewable = False
        self.notify: Callable[[str, str], None] = lambda title, text: None   # a system notification (set by the app)
        self.background = Background(self)
        self.schedules = Schedules() if resident and cfg.schedules.get("enabled", True) else None
        self.typing: Callable[[], bool] = lambda: False   # you are writing or saying something (set by the app)
        self.scheduler: Any = None
        self._early: _Early | None = None
        self._final_ids: deque[int] = deque(maxlen=64)  # recent consumed or withdrawn voice sentences, no text
        self._last_id = 0           # the last sentence that arrived whole, or began early
        self.together: Together | None = None   # your phone, once the app has set it up
        self._left: dict[str, Any] | None = None   # the last task if it wasn't finished: "continue this on my phone"
        self._handed = False
        hud.attach_link(self.link)
        hud.view.on_button = self.on_button
        hud.on_steer = self.on_steer
        if hasattr(hud, "on_pill"):
            hud.on_pill = self.on_pill
        cb = self.guard.callbacks
        cb.stop = self.stop
        cb.takeover = self.on_takeover
        if sys.platform == "win32":
            cb.window_input = self.background.window_input
        cb.hotkey = self.on_hotkey
        self.on_command_bar: Callable[[], None] = lambda: None
        self.on_talk: Callable[[bool], None] = lambda down: None
        cb.talk = lambda down: self.on_talk(down)

    @property
    def running(self) -> bool:
        worker = self.thread
        return worker is not None and worker.is_alive()

    def start_listening(self) -> bool:
        return self.guard.start()

    def warm(self) -> None:
        """Load what the first task needs, once, in the background, so that its first action doesn't wait for it."""
        def work() -> None:
            try:
                warm(self.cfg)
                if sys.platform == "win32" and isinstance(self.device, DesktopDevice) and self.device.cfg.get("accessibility", True):
                    from .a11y import uia
                    uia.warm()
            except Exception:  # noqa: BLE001 - then the first task does it, as before
                log.debug("couldn't get ready early", exc_info=True)
        threading.Thread(target=work, name="jester-warm", daemon=True).start()

    # ---------------------------------------------------------------- tasks

    def queued_texts(self) -> list[str]:
        with self._lock:
            return [t for t, _ in self.queue]

    def submit(self, text: str, mode: str | None = None) -> str:
        """The one way in for tasks and remarks (command bar, voice, the pill's box).

        Returns what happened: "start", "answer", or "routing" (the conductor is deciding).
        """
        text = same(text, " ".join(text.split()))
        if not text:
            return ""
        with self._lock:
            if isinstance(text, Said) and text.id > 0:
                if text.id in self._final_ids:
                    return ""
                self._final_ids.append(text.id)
                self._last_id = max(self._last_id, text.id)
            epoch, gen = self._cancel_epoch, self._gen
        if conductor.stop_scope(text) == "all":
            self.stop()
            return "answer"
        if self._review_open():
            self._toast("Close Shared conversation before starting a task.")
            return "answer"
        if self.resident and (reply := self.background.swarm_control(text, mode)) is not None:
            if self.hud.view.model.state in ("approval", "paused"):
                self._toast(reply)
            else:
                self._answer(reply)
            return "answer"
        if text.casefold().rstrip("!?.") in ("stop", "cancel") and self.running:
            with self._lock:
                if gen == self._gen and self.running:
                    self.apply(conductor.Route("stop"))
            return "answer"
        # A spoken response to a click-only card must not launch a second task.
        if getattr(getattr(self.hud.view, "model", None), "state", None) == "approval" and re.fullmatch(
                r"(?:(?:yes|ok|okay|please)[, ]+)?(?:yes|ok|okay|go ahead|(?:i )?(?:approve|confirm|allow)(?: it| that)?)(?: please)?[.!?]*",
                text, re.I):
            self._toast("Use the approval card to approve or cancel this action.")
            return "answer"
        reminders_on = self.cfg.memory.get("context_reminders", False)
        if memory.reminder_command(text):
            if self.running or self.background.asking or self.hud.view.model.state in ("approval", "paused"):
                self._toast("Finish the current task or card before managing a reminder.")
                return "answer"
            from jester_core import reminders
            try:
                message = reminders.command(text, reminders_on)
            except (OSError, ValueError):
                message = "Could not access local reminders."
            self.hud.post({"state": "ready", "text": "Local reminder", "reply": message, "buttons": ["hide"]})
            return "answer"
        if self.running and self.ui.last_state == "paused" and self._asking:
            self.ui.answers.put(("answer", text))  # it asked you a question: this is the answer
            return "answer"
        if self.background.asking:
            self.background.answer(text)
            return "answer"
        if reminders_on and self.hud.view.model.state not in ("approval", "paused"):
            from jester_core.reminders import Reminders
            try:
                if Reminders().match(text):
                    self._toast("A local reminder is ready. Say “show my reminder” when finished.")
            except (OSError, ValueError):
                self._toast("Could not check local reminders.")
        if (self.resident and self.cfg.browser.get("orchestrator") and self.cfg.browser.get("swarm")
                and not self.running and not self.background.running and self.hud.view.model.state not in ("approval", "paused")):
            from .background import Job, automatic_research
            from .research_route import admission_problem
            if (automatic_research(text) and not admission_problem(self.cfg, text)
                    and not self.background.start_team(Job(str(text)), mode)):
                self._answer("Comparing sources in parallel. Say “swarm status” or “stop swarm”.")
                return "answer"
        reply = self._memory_command(text)
        if reply is None and self.resident and (reply := (self.together.handle(text) if self.together is not None else None)
                                                or self._later(text) or self.background.handle(text, mode)) is not None:
            self._answer(reply)
        if reply is not None:
            return "answer"
        if self.store is not None and self.store.interrupted() and not self.running:
            if RESUME.match(text):
                return "start" if self.resume() else ""
            if FORGET.match(text):
                self.store.forget_interrupted()
                self.recovered = None
                self._toast("Forgot the unfinished task")
                return "answer"
        with self._lock:
            if epoch != self._cancel_epoch:
                return ""
            if not self.running and not self.queue:
                if self.resident and self._early is None and not self.background.running and self.cfg.browser.get("split"):
                    from . import crew
                    if crew.allowed(self, text, mode):
                        self._split(text, mode, epoch)
                        return "start"
                self.start(text, mode)
                return "start"
        window = getattr(self.device, "window_command", None)
        if (mode or self.cfg.mode) == "act" and window and window(text):
            # Keep the desktop single-owner. An explicit command from the user
            # needs no model to decide whether it belongs to a running task.
            with self._lock:
                if epoch != self._cancel_epoch:
                    return ""
                self.apply(conductor.Route("queue", text), mode)
            return "queued"
        self._toast(f"Got it: {text}")
        threading.Thread(target=self._route, args=(text, mode, epoch, gen), name="jester-conductor", daemon=True).start()
        return "routing"

    def _split(self, text: str, mode: str | None, epoch: int) -> None:
        """Your request may hold several tasks. Ask, for at most a few seconds; without a plan it is done as one task.
        This counts as the running task meanwhile: Stop ends it, and what you say next waits or corrects it."""
        from . import crew
        control, until = AgentControl(), time.monotonic() + crew.PLAN_S

        class Enough:
            @staticmethod
            def is_set() -> bool:
                return control.stopped or time.monotonic() > until

        def work() -> None:
            made, budget = None, Budget.request(self.cfg.limits)      # one for this request, whether it becomes several tasks or one
            try:
                made = crew.Crew(*crew.plan(self, text, Enough(), budget), budget)
            except crew.NotSplit as e:
                log.info("not split: %s", e)
            except Exception:  # noqa: BLE001 - the request itself must not be lost
                log.exception("couldn't plan the tasks")
            with self._lock:
                if self.thread is threading.current_thread():
                    self.thread = None
                self.current = ""
                if control.stopped or epoch != self._cancel_epoch:
                    self.hud.post({"state": "hidden"})
                    self._start_next()
                    return
                more = control.take_steering()
                if made is None or more or self.background.start_crew(text, made):
                    self._launch(text, mode, budget=budget)
                    for note in more:
                        self.control.steer(note)  # type: ignore[union-attr]
                    return
            self._answer(f"Working on {len(made.parts)} tasks:\n{made.status()}")
            with self._lock:
                self._start_next()

        self.control, self.current = control, text
        self._soft_stop = False
        self._gen += 1
        self.hud.post({"state": "thinking", "text": "Looking at what can be done at once…", "task": text, "clear_notes": True, "steps": [],
                       "queue": self.queued_texts()})
        self.thread = threading.Thread(target=work, name="jester-split", daemon=True)
        self.thread.start()

    def begin_early(self, app: Said, have: Sequence[str]) -> bool:
        """You are still speaking, and began with "open <app> and …" (jester_core.clauses): open it now. Any thread; returns at
        once. The rest of the sentence follows in submit(), or never.

        Only when nothing else is going on, and only what the safety rules allow without asking you."""
        opener, front = getattr(self.device, "open_early", None), getattr(self.device, "front", None)
        if opener is None or front is None or self.cfg.mode != "act" or not str(app):
            return False
        gate = RiskGate(self.cfg.safety.get("extra_risk_words") or None, self.cfg.safety)
        gate.set_task(f"open {app}")
        now = front() if gate.blocked_apps else Observation("desktop", 0, 0)
        if now is None:
            return False          # a blocked app might be in front, and this system doesn't say
        for obs in (now, Observation("desktop", 0, 0, app=str(app))):         # the app you are in, and the one that opens
            if (d := gate.evaluate({"action": "open_app", "name": str(app)}, obs)).decision != "allow":
                log.info("early: not opening %s: %s", app, d.reason)
                return False

        def work() -> None:
            with self._lock:
                if epoch != self._cancel_epoch:
                    return
            app.moments.mark("act")
            try:
                got = opener(str(app))
            except Exception as e:  # noqa: BLE001 - the whole sentence is still to come
                log.exception("opening an app early failed")
                got = ActionResult(False, str(e)[:200])
            if got.ok and got.data.get("window"):
                app.moments.mark("window")
            with self._lock:
                early.ok, early.undo = got.ok, got.data.get("undo")
                if early is self._early and self.store is not None and got.ok:
                    self.store.checkpoint(1, f"Opening {app}")

        with self._lock:
            if app.id <= self._last_id or not self._idle_now():
                return False
            self._last_id = app.id
            self._early = early = _Early(app, have)
            if self.store is not None:
                self.store.begin(f"Open {app}", None, [])
                self.store.intent(1, f"Opening {app}", "")
            # Publish only a joinable opener. The final transcript can arrive even
            # during the HUD notification. Never hold the session lock over OS I/O.
            epoch = self._cancel_epoch
            early.thread = threading.Thread(target=work, name="jester-early-open", daemon=True)
            try:
                early.thread.start()
            except RuntimeError:
                self._early = None
                if self.store is not None:
                    self.store.end()
                return False
        self.hud.post({"_keep": True, "note": {"text": f"Opening {app}", "ttl_ms": TOAST_MS}})

        threading.Thread(target=self._forget_early, args=(early,), name="jester-early-wait", daemon=True).start()
        return True

    def _review_open(self) -> bool:
        # Keep the guard until the dialog has cleared its widgets, even if the link already closed.
        return self._review_window or getattr(self.together, "conversation", None) is not None

    def _idle_now(self) -> bool:
        return not (self._review_open() or self.running or self.queue or self._early is not None or self._asking or self.background.asking)

    def _forget_early(self, early: _Early) -> None:
        """Its sentence didn't come: it wasn't meant for Jester, or couldn't be understood."""
        early.over.wait(float((self.cfg.voice or {}).get("max_sentence_s") or 15) + EARLY_WAIT_S)
        with self._lock:
            if self._early is early:
                self._drop_early()

    def _drop_early(self) -> None:
        early, self._early = self._early, None
        if early is not None:
            # A late transcript after Stop or expiry must not launch the app again.
            if early.app.id > 0 and early.app.id not in self._final_ids:
                self._final_ids.append(early.app.id)
            early.over.set()
            if self.store is not None and not self.running:
                self.store.end()

    def _take_early(self, task: str) -> tuple[_Early, Begun | None] | None:
        """The app that was opened for the first part of this sentence, and the rest of it. No rest: that isn't what you said."""
        early, self._early = self._early, None
        if early is None:
            return None
        early.over.set()
        if not isinstance(task, Said) or task.id != early.app.id:
            return None
        left = clauses.rest(task, str(early.app), early.have)
        return early, None if left is None else Begun(str(early.app), left.text, left.changed)

    def _put_back(self, early: _Early) -> bool:
        """An app that opened too soon goes away again, if that can be done without touching anything of yours."""
        early.thread.join()  # type: ignore[union-attr]
        if not early.ok:
            return False
        done, undo = "", getattr(self.device, "undo_early", None)
        if undo is not None and early.undo is not None:
            try:
                done = undo(early.undo)
            except Exception:  # noqa: BLE001 - then it stays
                log.warning("couldn't put an early app back", exc_info=True)
        log.info("early: %s %s", early.app, done or "stays open")
        if done != "back":
            self._toast(f"I had opened {early.app} too soon and closed it again" if done else f"{early.app} stays open")
        return bool(done)

    def aside(self, text: str) -> str | None:
        """What a task from the phone may ask for that needs no screen: "remind me at 6 …", "what is scheduled"."""
        return self._later(text)

    def hand_over(self) -> dict[str, Any] | None:
        """The task that is running (it stops here) or that wasn't finished, to go on on another device."""
        with self._lock:
            rec, self._left = self._left, None
            if self.running and self.store is not None:
                rec, self._handed = self.store.current(), True
                self._stop_current()
        if rec is None and self.store is not None and (old := self.store.interrupted()) and old.get("task"):
            rec = old["task"]
            self.store.take_interrupted()
            self.recovered = None
        return rec

    def stop_task(self, text: str) -> None:
        """Stop the task on screen if it is this one; what waits after it goes on."""
        with self._lock:
            if self.running and self.current == text:
                self._stop_current()

    def _later(self, text: str) -> str | None:
        """ "Every morning at 9 …", "remind me at 6 to …", "what is scheduled"."""
        if self.schedules is None:
            return None
        if self.scheduler is not None and is_briefing(text):
            return self.scheduler.brief_now()
        place, job = "", self.background.job(text)
        if job is not None:                 # "in the background, every morning …": the time is in the rest
            got = parse(job.text, self.schedules.now())
            if got is None or got.intent != "add":
                return None
            place, text = (f"in the background, in {job.where}, " if job.window else f"on {job.where}, " if job.where
                           else "in the background, "), job.text
        reply = self.schedules.handle(text, [str(f) for f in self.cfg.files.get("folders") or []], place=place)
        if reply is not None and self.scheduler is not None:
            self.scheduler.wake()
        return reply

    def free(self) -> bool:
        """Nothing is going on: no task, nothing waiting, no question on the pill, and you aren't talking to Jester."""
        return (not self._review_open() and not self.running and not self.queue and not self.typing() and self._early is None
                and self.hud.view.model.state in ("hidden", "ready", "done", "error"))

    def show_card(self, title: str, text: str, buttons: list[str]) -> None:
        """Something on the pill that stays until you act on it."""
        with self._lock:
            self._ready_seq += 1        # the waiting pill's timer must not write over it
            self.ready_open = False
        self.hud.post({"state": "ready", "text": title, "reply": text[:600], "buttons": buttons, "steps": []})

    def cancel_external(self, control: AgentControl) -> None:
        """Never stop a newer task or discard unrelated work waiting behind this one."""
        with self._lock:
            if self.control is control and self.running:
                self._halt()            # only this one: what else waits, of you or of other programs, is still wanted

    def start_external(self, task: str, epoch: int, on_end: Callable, direct: Any = None, agreed: frozenset[str] = frozenset(),
                       routine: bool = False, ask_act: str = "", ask_closing: bool = False) -> AgentControl | None:
        """A locally approved MCP request uses the normal agent and its own cancellation handle. direct: exactly this is done, and
        no model is asked. agreed: questions you have already answered in the same words. routine: you gave full access, plain form
        buttons need no card. ask_act: this is still to be asked, when it is done. ask_closing: nobody asked you before it began, so closing is asked."""
        with self._lock:
            if self.cfg.mode != "act" or epoch != self._cancel_epoch or not self.free():
                return None
            if not self._launch(task, "act", on_end=on_end, external=True, direct=direct, agreed=agreed, routine=routine, ask_act=ask_act,
                                ask_closing=ask_closing):
                return None
            return self.control

    def start_scheduled(self, text: str, given: list[Any], on_end: Callable[[TaskResult | None, bool], None],
                        remote: RemoteAsk | None = None, done: list[Any] | None = None, kept: dict[str, str] | None = None,
                        control: AgentControl | None = None, budget: Budget | None = None) -> bool:
        """A scheduled task, or one from your phone, takes the screen now. False if something else was quicker."""
        with self._lock:
            if not self.free() or (control is not None and control.stopped):
                return False
            task = handover_text({"text": text, "done": done}, "phone") if done else text
            return self._launch(task, "act", given, on_end, remote, done, kept, control=control, budget=budget)

    def _memory_command(self, text: str) -> str | None:
        """ "remember …", "save this as a skill called …", "what do you remember": answered here, never run as a
        screen task."""
        if self.cfg.skills.get("enabled", True):
            self._skills = Skills()  # read again: the Tools window and the CLI change it too
            reply = self._skills.handle(text, self._last_good, busy=self.running)
            if reply is not None:
                return self._answer(reply)
        if self._memory is None and self.cfg.memory.get("enabled", True):
            self._memory = Memory()
        reply = memory.handle(text, self._memory if self.cfg.memory.get("enabled", True) else None)
        return None if reply is None else self._answer(reply)

    def _answer(self, reply: str) -> str:
        if self.running:
            self._toast(reply)
        else:
            self.hud.post({"state": "ready", "text": reply[:200], "reply": reply[:600], "buttons": ["hide"]})
        self.ui.say(reply)
        return reply

    def background_ended(self, job: Job, res: TaskResult | None) -> None:
        """Tell you how a background task went, without getting in the way of what is on screen."""
        if res is None or (res.status == "stopped" and res.summary == "Stopped by you"):
            return
        if job.team:
            title = getattr(job.team, "title", None)
            self.tell(title(res.success) if title else "Research complete" if res.success else "Research incomplete", res.summary)
            return
        if job.phone:
            self.tell(f"Done on {job.where}" if res.success else f"It didn't finish on {job.where}", res.summary or job.text, False)
            return
        if job.lane:
            title = (f"{job.where} task {job.lane} " if job.window else f"Browser task {job.lane} ") + ("finished" if res.success else "didn't finish")
            text = res.summary or job.text
            if job.replies is None:
                self.tell(title, text)
            else:
                with job.replies.lock:
                    self.tell(title, text, swarm_reply=job.replies.add(job.lane, res.success, text))
            return
        self.tell("Done in the background" if res.success else "A background task didn't finish",
                  res.summary or job.text)

    def news(self, title: str, text: str, elsewhere: bool = True) -> None:
        """A notification here and, if you aren't at the computer, on your phone."""
        self.notify(title, text if len(text) <= 240 else text[:239].rstrip() + "…")
        if elsewhere and self.together is not None:
            self.together.news(title, text)

    def tell(self, title: str, text: str, elsewhere: bool = True, *, swarm_reply: str = "") -> None:
        """News that can come at any time: a notification, and on the pill if it is free."""
        self.news(title, text, elsewhere)
        if self.running or self.hud.view.model.state not in ("hidden", "ready", "done"):
            self._toast(f"{title}: {text}")
            return
        self.hud.post({"state": "ready", "text": "Swarm results" if swarm_reply else title,
                       "reply": swarm_reply or text[:600], "buttons": ["hide"]})
        self.ui.say(text)

    def card_done(self, before: str) -> None:
        """You answered a background task's card: put the pill back as it was."""
        if self.running:
            return
        if self.resident and before != "hidden":
            self._ready(self._gen)
        else:
            self.hud.post({"state": "hidden"})

    @property
    def _asking(self) -> bool:
        return self.ui.asking

    def _conductor_router(self) -> Any:
        if self.router is not None:
            return self.router
        if self._router_cache is None or self._router_cache.cfg is not self.cfg:
            try:
                self._router_cache = Router(self.cfg)
            except Exception:
                log.exception("conductor router unavailable")
                return None
        try:
            if self._router_cache.first_available("planner") is None:
                return None  # no key yet: don't wait on a call that can't work
        except Exception:  # noqa: BLE001
            return None
        return self._router_cache

    def _route(self, text: str, mode: str | None, epoch: int, gen: int) -> None:
        with self._lock:
            if epoch != self._cancel_epoch:
                return
            current, waiting = self.current, [t for t, _ in self.queue]
            budget = self._budget if self.running else None
        models = self._conductor_router()
        if models is not None and models is not self.router:       # deciding what you meant belongs to the request it is about
            models.budget = budget or Budget.request(self.cfg.limits)
        r = conductor.route(text, current, waiting, models, running=self.running,
                            platform=getattr(self.device, "platform", "desktop"))
        log.info("conductor: %s (%s) %r", r.intent, r.source, r.text[:60])
        with self._lock:
            if epoch != self._cancel_epoch or (gen != self._gen and r.intent != "queue"):
                return
            if r.intent == "cancel" and waiting != self.queued_texts():
                return
            self.apply(r, mode)

    def apply(self, r: conductor.Route, mode: str | None = None) -> None:
        """Carry out a conductor decision."""
        with self._lock:
            running = self.running
            if r.intent == "same":
                if running:
                    self._toast("I'm on it" if r.text not in self.queued_texts() else f"Already on the list: {r.text}")
                    return
                r = conductor.Route("queue", r.text)
            if r.intent == "steer" and running:
                self.control.steer(r.text)  # type: ignore[union-attr]
                self._toast(f"Noted: {r.text}")
                return
            if r.intent in ("steer", "queue"):
                if len(self.queue) >= MAX_QUEUE:
                    self._toast("The list is full; say “clear the list” to start over")
                    return
                self.queue.append((r.text, mode))
                if running:
                    self._toast(f"Next up: {r.text}" if len(self.queue) == 1 else f"Queued ({len(self.queue)}): {r.text}")
                else:
                    self._start_next()
                return
            if r.intent == "replace":
                self.queue.insert(0, (r.text, mode))
                self._toast(f"Switching to: {r.text}")
                self._stop_current() if running else self._start_next()
                return
            if r.intent == "stop":
                self._toast("Stopped that" + (f"; {len(self.queue)} still queued" if self.queue else ""))
                self._stop_current()
                return
            if r.intent == "cancel" and r.index is not None and 0 <= r.index < len(self.queue):
                gone, _ = self.queue.pop(r.index)
                self._toast(f"Dropped: {gone}")
                return
            if r.intent == "clear":
                self.queue.clear()
                self._toast("Stopped, and cleared the list")
                self._stop_current()
                return
            if running:  # anything else is extra detail for the task at hand
                self.control.steer(r.text)  # type: ignore[union-attr]

    def _stop_current(self) -> None:
        self._cancel_epoch += 1
        self._halt()

    def _halt(self) -> None:
        self.hush()
        if self.control is not None and self.running:
            self._soft_stop = True
            self.control.stop()
            self.device.input.release_all()
            self.ui.answers.put(("stop", ""))

    def resume(self) -> bool:
        """Start the task a crash cut off again, told what was already done; its queue comes back after it."""
        rec = self.store.take_interrupted() if self.store is not None else None
        self.recovered = None
        if not rec:
            return False
        with self._lock:
            self.queue[:0] = [(str(q.get("text", "")), q.get("mode")) for q in rec.get("queue") or []
                              if q.get("text")]
        text = resume_text(rec)
        if text is None:
            self._persist()
            return self._start_next()
        mode = ((rec.get("task") or {}).get("mode")) or None
        return self._launch(text, mode, done=done_steps(rec.get("task") or {}), kept=(rec.get("task") or {}).get("kept"))

    def recovery_note(self) -> str:
        """What to say at start-up about work a crash cut off ("" if nothing)."""
        lost = self.background.cut_off
        return " ".join(filter(None, (self._unfinished(), lost and "Cut off in the background, and not run again: "
                                      + "; ".join(t[:60] for t in lost[:4]) + ".")))

    def _unfinished(self) -> str:
        rec = self.recovered or {}
        task, queued = rec.get("task") or {}, rec.get("queue") or []
        if task.get("text"):
            n = len(task.get("done") or [])
            return (f"Last time, “{str(task['text'])[:60]}” was cut off after {n} step{'s' if n != 1 else ''}"
                    + (f" (and {len(queued)} more waited)" if queued else "") + ". Say “resume” to finish it.")
        if queued:
            return f"{len(queued)} task{'s' if len(queued) != 1 else ''} were still waiting last time. Say “resume” to run them."
        return ""

    def _persist(self) -> None:
        if self.store is not None:
            with self._lock:
                self.store.save_queue(list(self.queue))

    def _toast(self, text: str) -> None:
        self._persist()
        self.hud.post({"_keep": True, "note": {"text": text[:120], "ttl_ms": int(float(self.cfg.appearance.get("note_s") or TOAST_MS / 1000) * 1000)}, "queue": self.queued_texts()})

    def start(self, task: str, mode: str | None = None) -> bool:
        task = same(task, task.strip())
        if not task:
            return False
        if self.running and threading.current_thread() is not self.thread:
            self.submit(task, mode)
            return False
        return self._launch(task, mode)

    def _use_browser(self, link: Any) -> None:
        if not isinstance(self.device, DesktopDevice):
            return
        if link is None:
            self.device.page = None
        elif self.device.page is None or self.device.page.link is not link:
            self.device.page = PageLink(link)

    def _start_next(self) -> bool:
        with self._lock:
            if not self.queue:
                return False
            task, mode = self.queue.pop(0)
            return self._launch(task, mode)

    def _launch(self, task: str, mode: str | None, given: list[Any] | None = None,
                on_end: Callable[[TaskResult | None, bool], None] | None = None, remote: RemoteAsk | None = None,
                done: list[Any] | None = None, kept: dict[str, str] | None = None, *,
                external: bool = False, direct: Any = None, agreed: frozenset[str] = frozenset(),
                routine: bool = False, ask_act: str = "", ask_closing: bool = False,
                budget: Budget | None = None, control: AgentControl | None = None) -> bool:
        """on_end: nobody may be watching this one (a schedule, your phone); it is called with the result and whether
        something you approved was done. done: the steps of an earlier run that `task` tells about. kept: the exact values it had kept.
        budget: what was asked for this request before. control: whoever started it already holds its controls."""
        words = task.partition(MARK)[0]
        with self._lock:
            if self._review_open():
                return False
            taken = self._take_early(task)
        begun = taken if taken is not None and taken[1] is not None else None
        self.ready_open = False
        if on_end is not None:
            self.conversation_over()     # a schedule or your phone started this one
        self.hush()  # a new task: stop reading the last answer
        self.control = control or AgentControl()
        self._soft_stop = False
        self.ui._drain()
        cfg, approved = self.cfg, []
        if on_end is not None:
            cfg = replace(cfg, safety={**cfg.safety, "approval_timeout_s":
                                       float(cfg.safety.get("background_approval_timeout_s", APPROVAL_S))})
        if external:
            # An approved client request can't resolve a personal shortcut, use
            # saved facts or leave a task transcript behind for future runs.
            cfg = replace(cfg, memory={"enabled": False}, skills={"enabled": False},
                          log={**cfg.log, "enabled": False, "screenshots": False})
        self.ui.needs_you = None if on_end is None else (lambda text: self.notify("Jester needs you", text[:240]))
        self.ui.remote = remote or (self.together.ask_away(words) if not external and on_end is not None and self.together is not None else None)
        self._left, self._handed = None, False
        budget = self._budget = budget or Budget.request(cfg.limits)
        # A part of a larger request has its own count, which the request's includes.
        models = Router(cfg, budget.usage if control is None else None) if self.router is None else self.router
        models.budget = budget
        agent = Agent(cfg, self.device, self.ui, models, control=self.control,
                      settle_s=float(self.cfg.planner.get("settle_s", 0.35)))
        if self.kit is not None:
            agent.tools = self.kit.box
            self._use_browser(self.kit.browser)
        if self.resident:
            agent.done_hide_ms = 0
        agent.moments = task.moments if isinstance(task, Said) else None
        agent.given = list(given or [])
        agent.kept = dict(kept or {})
        agent.earlier = [d for d in done or [] if isinstance(d, dict)]
        agent.direct, agent.agreed, agent.routine, agent.ask_act, agent.ask_closing = direct, agreed, routine, ask_act, ask_closing
        agent.card_s = CARD_S if external else 0.0
        driver = getattr(self.device, "input", None)
        if driver is not None:           # Stop, or your own mouse, also ends a long text half-way
            driver.cancelled = lambda: self.control.stopped or self.control.paused
        store = None if given or external else self.store   # without its files a run can't be resumed; the schedule tells about it
        if store is not None:
            with self._lock:
                waiting = list(self.queue)
            with self._lock:
                opening = f"Opening {begun[0].app}" if begun else ""
                store.begin(words, mode, waiting, [*(done or []), {"step": 1, "did": opening}] if begun and begun[0].ok else done, kept)
                if begun and begun[0].ok is None:
                    store.intent(1, opening, "")

        def checkpoint(step: int, text: str, approved_as: str) -> None:
            self.step = step
            if approved_as:
                approved.append(approved_as)
            if store is not None:
                store.checkpoint(step, text, approved_as)

        agent.on_checkpoint = checkpoint
        agent.on_intent = store.intent if store is not None else None
        agent.on_kept = store.keep if store is not None else None
        with self._lock:
            self.current = words
            self.active_usage, self.step = agent.usage, 0
            self._gen += 1
            gen = self._gen
        self.tasks_changed()
        self.hud.post({"state": "thinking", "text": "Starting…", "task": words, "clear_notes": True,
                       "model": "", "models": [], "steps": [], "tokens": 0, "cost_usd": 0,
                       "queue": self.queued_texts()})

        learning = self.suggestions if (not external and on_end is None and not given and not done
                                        and not remote and not kept and task == words and not begun
                                        and (mode or cfg.mode) == "act" and cfg.skills.get("enabled", True)) else None

        def work() -> None:
            res = None
            try:
                if taken is not None and begun is None:
                    self._put_back(taken[0])
                if begun is not None:
                    begun[0].thread.join()                  # until its window is there; at most launcher.WINDOW_S
                    if begun[0].ok:
                        agent.begun = replace(begun[1], undone=self._put_back(begun[0])) if begun[1].changed else begun[1]
                        for k in ("act", "window"):
                            if k in begun[0].app.moments.at and agent.moments is not None:
                                agent.moments.mark(k, begun[0].app.moments.at[k])
                self.device.begin_task()
                res = agent.run(task, mode=mode)
                if not external and res.status == "done" and res.success and res.steps:
                    self._last_good = (agent.said, list(res.history), res.evidence)
                    if (learning and self.suggestions is learning and not approved and agent.said == words
                            and not getattr(agent, "_skill", None) and self.cfg.skills.get("enabled", True)):
                        try:
                            if learning.consider(words, res.history) and self.suggestions is learning:
                                self._toast("Repeated task. Review a skill suggestion in Tools → Skills.")
                        except Exception:
                            log.debug("Skipped workflow suggestion")
            except Exception as e:  # never leave the HUD stuck
                log.exception("task crashed")
                self.hud.post({"state": "error", "text": f"Crashed: {e}"[:200], "buttons": ["retry"]})
            finally:
                self.guard.disarm()
                self.device.end_task()
                if self.kit is not None and (free := getattr(self.kit.box, "release", None)):
                    free()
                if self.router is None:
                    agent.router.close()
                if store is not None:
                    if (res is None or not res.success) and not self._handed:
                        self._left = store.current()
                    store.end()  # finished, failed or stopped: nothing to recover
                self.result = res
                self._reviewable = bool(not external and on_end is None and not given and not done and not remote
                                        and not kept and words == task and res and res.success and res.status == "done")
                if on_end is not None:
                    try:
                        on_end(res if res is not None or self.control.stopped else  # type: ignore[union-attr]
                               TaskResult("", "error", "it crashed", False, 0, UsageTracker()), bool(approved))
                    except Exception:
                        log.exception("after a scheduled task")
                if not external:
                    self.keep_history(words, res)
                self._after(res, gen)

        self._reviewable = False
        self._last = None if external else (task, mode)
        self.thread = threading.Thread(target=work, name="jester-task", daemon=True)
        self.thread.start()
        return True

    def review_exchange(self) -> str:
        """A local user may explicitly load the last ordinary reply into an editable draft."""
        with self._lock:
            if self.running or not self._reviewable or not self.result or not self._last:
                return ""
            from jester_core.secrets import redact
            return redact(f"Request — {self._last[0]}\nReply — {self.result.summary}")

    def keep_history(self, words: str, res: TaskResult | None) -> None:
        """If you chose to keep what you ask: this task and its answer (Tools, History). Never a reason to fail."""
        if res is None or not history.may_store(self.cfg.log):
            return
        try:
            h = History(history.days(self.cfg.log))
            if h.add(words, res.summary, ok=res.success, where=self.together.peers.name if self.together is not None else ""):
                self._expire_history(h)
        except Exception:
            log.debug("couldn't keep the history", exc_info=True)

    def prune_history(self) -> None:
        """What you no longer want kept goes, also when no new task comes."""
        try:
            h = History(history.days(self.cfg.log))
            h.prune()
            self._expire_history(h)
        except Exception:
            log.debug("couldn't tidy the history", exc_info=True)

    def _expire_history(self, h: History) -> None:
        """Look again when the next one gets too old, and not before (a computer that slept is late by at most EXPIRE_S). It is
        already left out of everything by then; this takes it off the disk."""
        with self._lock:
            if self._expiry is not None:
                self._expiry.cancel()
                self._expiry = None
            if (due := h.due()) is not None:
                self._expiry = threading.Timer(min(max(1.0, due - h.clock() + 1), EXPIRE_S), self.prune_history)
                self._expiry.daemon = True
                self._expiry.start()

    def _after(self, res: TaskResult | None, gen: int) -> None:
        """A task ended: start the next one, or wait for you."""
        with self._lock:
            soft = self._soft_stop
            self.current = ""
            self.active_usage = None
            self.tasks_changed()
            if res is not None and res.status == "stopped" and not soft and gen == self._gen:
                # A hard stop inside the agent also cancels pending routing.
                self._cancel_epoch += 1
                self.queue.clear()
                self._persist()
            if self.queue:
                if res is not None and not res.success and res.status != "stopped":
                    self._toast(f"Didn't finish: {res.summary}"[:120])
                self._start_next()
                return
        try:
            if res is not None:
                self.on_finished(res)
                if res.summary and (res.status != "stopped" or soft) and gen == self._gen:
                    self.ui.say(res.summary)
        finally:
            # A submission during callbacks still saw a live worker. Hand it
            # over or mark idle atomically with respect to apply()/submit().
            with self._lock:
                if self.thread is threading.current_thread():
                    self.thread = None
                    self._start_next()
        if not self.resident:
            return
        if res is not None and res.status == "stopped" and not soft:
            return  # Esc Esc / Stop: the pill went away, as you asked
        if res is not None and res.status not in ("done", "stopped"):
            return  # an error stays up with Retry; Hide or a new task moves on
        delay = float(self.cfg.appearance.get("done_s") or READY_AFTER_S) if res is not None and res.status == "done" else 0.0
        timer = threading.Timer(delay, self._ready, args=(gen,))
        timer.daemon = True
        timer.start()

    def _ready(self, gen: int) -> None:
        with self._lock:
            if gen != self._gen or self.running:
                return
            self._ready_seq += 1
            seq = self._ready_seq
            self.ready_open = free = not self.away_text or self.ready_free()
        self.hud.post({"state": "ready", "text": self.ready_text if free else self.away_text, "buttons": ["hide"],
                       "queue": [], "steps": []})
        if free and self.ready_idle_s > 0:
            timer = threading.Timer(self.ready_idle_s, self._idle, args=(gen, seq))
            timer.daemon = True
            timer.start()

    def _idle(self, gen: int, seq: int) -> None:
        """Nobody spoke to the waiting pill for a while: from now on it wants the wake word.

        (A song or video Jester just started must not be taken for your next task.)
        """
        with self._lock:
            if gen != self._gen or seq != self._ready_seq or self.running:
                return
            self.ready_open = False
        self.conversation_over()
        if self.hud.view.model.state == "ready" and self.away_text:
            self.hud.post({"state": "ready", "text": self.away_text, "buttons": ["hide"]})

    def show_ready(self) -> None:
        """Back to waiting for your next task (after hands-free heard nothing meant for it)."""
        if not self.running:
            self._ready(self._gen)

    def stop(self) -> None:
        """Esc Esc / the Stop key: stop now and drop the queue."""
        with self._lock:
            self._cancel_epoch += 1
            self.queue.clear()
            self._gen += 1
            self._drop_early()
            self._soft_stop = False
            if self.control is not None:
                self.control.stop()
            self.guard.disarm()
            self.device.input.release_all()
            self.ui.answers.put(("stop", ""))
        self.background.stop()
        if self.together is not None:
            self.together.drop_waiting()
        self._persist()
        if not self.running:
            self.hud.post({"state": "hidden"})

    def hide(self) -> None:
        """Put the pill and Jester's notes away (it comes back with the next task)."""
        if self.running:
            return
        with self._lock:
            self._gen += 1
            self.ready_open = False
        self.hud.post({"state": "hidden", "clear_notes": True})

    def wait(self, timeout: float | None = None) -> TaskResult | None:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self._lock:
                t = self.thread
            if t is None:
                return self.result
            t.join(None if deadline is None else max(0.0, deadline - time.monotonic()))
            if t is self.thread or (deadline is not None and time.monotonic() >= deadline):
                return self.result

    # ---------------------------------------------------------------- events (GUI or listener threads)

    def on_button(self, name: str, auto: bool) -> None:
        if name == "tasks":
            if not auto:
                self.on_tasks()
            return
        if name in ("start", "skip"):
            if self.scheduler is not None:
                self.scheduler.start_now() if name == "start" else self.scheduler.skip()
            if name == "skip":
                self.hide()
            return
        if name in ("approve", "cancel", "resume", "show", "stop") and self.background.click(name, auto):
            return
        if name == "stop":
            self.stop()
        elif name == "hide":
            self.hide()
        elif name == "clear":
            self.hud.post({"_keep": True, "clear_notes": True})
        elif name == "resume":
            self.resume_foreground()
            self.ui.answers.put(("resume", ""))
        elif name in ("approve", "cancel", "done"):
            self.ui.answers.put((name, ""))
        elif name == "retry" and not self.running and getattr(self, "_last", None):
            self.start(*self._last)

    def resume_foreground(self) -> None:
        if self.control is not None and self.control.paused:
            self.control.resume()
            self.guard.arm(_pointer())

    def on_steer(self, text: str) -> None:
        self.submit(text)

    def on_pill(self) -> bool:
        """A click on the waiting pill opens the command bar."""
        if self.hud.view.model.state == "ready":
            self.on_command_bar()
            return True
        return False

    def on_takeover(self, reason: str) -> None:
        if self.control is not None and self.running and not self.control.paused:
            self.control.pause(reason)
            self.device.input.release_all()

    def on_hotkey(self, name: str) -> None:
        if name == "command_bar":
            self.on_command_bar()
        elif name == "panel":
            self.hud.docReceived.emit({"_toggle_panel": True})
