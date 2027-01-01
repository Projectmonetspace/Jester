"""Several tasks from one request, side by side where they can be, one after the other where they must.

"Find three flights to Goa, check the weather there and put both into trip.xlsx": two browser tabs at once, then the
workbook, which is given what they found. jester_core.split makes the plan; this runs it.

- Each task works where a background task could: a browser tab of its own, one open Windows program, your files, or your
  screen (then it is an ordinary task in front, one at a time, and only while you don't use Jester for something else).
- A task that needs another one's result starts when that one is done, and gets its report and exact values as information.
  If the first one fails, those that need it aren't started.
- Two tasks never share a program, a file they change, or the screen.
- Approvals, spending limits, pause and stop are those of every other task. One limit covers them all, and the planning too.
- Each has its own controls from the moment it is chosen: Stop before its first step means that it does nothing.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jester_core import privacy, split
from jester_core.budget import Budget, BudgetExceeded
from jester_core.datatypes import DeviceLost
from jester_core.loop import AgentControl, TaskResult
from jester_core.providers.base import Message
from jester_core.providers.router import Router
from jester_core.secrets import redact
from jester_core.split import FILES, SCREEN, WEB, NotSplit, Part
from jester_core.tools import Result, ToolError
from jester_core.usage import UsageTracker

from . import capacity, native
from .orchestrator import TOGETHER, role_config

if TYPE_CHECKING:
    from .background import Background, Job

log = logging.getLogger(__name__)
FOUND_CHARS = 2500           # of one task's report, for the tasks that need it
PLAN_S = 8.0                 # then the request is done as one task, the way it always was


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int


def open_programs() -> dict[str, Window]:
    """The programs a task may be given, by the name people use. One window each; browsers have the extension."""
    out: dict[str, Window] = {}
    for hwnd, app, title in native.windows():
        name = " ".join(app.split())
        pid = native._pid(hwnd)
        if name and pid and app.casefold() not in native.BROWSERS and name.casefold() not in {n.casefold() for n in out}:
            out[name] = Window(hwnd, pid)
    return out


def places(session: Any) -> tuple[list[str], dict[str, Window]]:
    """Where tasks can be done now, and the windows behind the names."""
    kit, cfg = session.kit, session.cfg
    out = []
    if kit is not None and kit.browser is not None and kit.browser.connected:
        out.append(WEB)
    if kit is not None and getattr(kit, "files", None) is not None and kit.files.roots:
        out.append(FILES)
    windows = {}
    if capacity.sys.platform == "win32" and cfg.browser.get("parallel_windows"):
        try:
            windows = open_programs()
        except Exception:  # noqa: BLE001 - then there are none to choose from
            log.debug("couldn't list the windows", exc_info=True)
    return [*out, *windows, SCREEN], windows


def slots(session: Any) -> int:
    """How many tasks without the screen this computer could run at once now."""
    return session.background.admission.research_slots(session.cfg.browser.get("capacity", "auto"))


def plan(session: Any, request: str, cancel: Any = None, budget: Budget | None = None) -> tuple[list[Part], dict[str, Window]]:
    """Ask the planner. NotSplit: it is one task. Any other failure of the model means the same. budget: the request's, which pays for it."""
    where, windows = places(session)
    if len(where) < 2 and WEB not in where:
        raise NotSplit("only the screen can be used")
    config = role_config(session.cfg, "coordinator")
    own = session.router is None
    router = Router(config) if own else session.router.fork(config)
    router.budget = budget if budget is not None else Budget.request(session.cfg.limits)
    try:
        said = redact(privacy.clean(request))
        got = router.complete("planner", [Message("system", split.prompt(where), cache=True), Message("user", said)],
                              json_mode=True, max_tokens=700, temperature=0, cancel=cancel)
        parts = split.check(got.response.text, request, where)
        if not split.asked_for(request) and not split.faster(request, slots(session), parts):
            raise NotSplit("one task should be as fast")
        return parts, windows
    except NotSplit:
        raise
    except Exception as e:  # noqa: BLE001 - no model, no plan
        raise NotSplit(f"no answer ({type(e).__name__})") from None
    finally:
        router.close()


class Crew:
    """Runs one plan. Owned by a single background job, like Orchestrator, whose face it has for the rest of the app."""

    pages: tuple[str, ...] = ()
    listings = None

    def __init__(self, parts: Sequence[Part], windows: dict[str, Window], budget: Budget | None = None) -> None:
        self.parts, self.windows = list(parts), windows
        self.budget = budget                      # of the whole request, with what its plan has cost
        self.children: tuple[Background, ...] = ()
        self._child: dict[int, Background] = {}
        self._state: dict[int, str] = {}          # part → "Finished", or why not
        self._result: dict[int, str] = {}
        self._values: dict[int, dict[str, str]] = {}
        self._running: set[int] = set()
        self._control: dict[int, AgentControl] = {}   # of every task that was chosen to run, before it does anything
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._cancelled = threading.Event()
        self._parent: AgentControl | None = None
        self._session: Any = None

    # ---------------------------------------------------------------- what the app asks

    def label(self, number: int) -> str:
        return f"Task {number} · {self.parts[number - 1].place}"

    def title(self, success: bool) -> str:
        done = sum(s == "Finished" for s in self._state.values())
        return "All tasks done" if success else f"{done} of {len(self.parts)} tasks done"

    def finished(self, number: int) -> bool:
        with self._lock:
            return number in self._state

    def outcome(self, number: int) -> str:
        with self._lock:
            return self._state.get(number, "")

    def finding(self, number: int) -> str:
        with self._lock:
            return self._result.get(number, "")

    def status(self) -> str:
        with self._lock:
            lines = []
            for n, part in enumerate(self.parts, 1):
                child = self._child.get(n)
                if n in self._state:
                    now = self._state[n]
                elif n in self._running and self._control[n].paused:
                    now = "Paused"
                elif child is not None and child.control is not None:
                    now = child.doing[:80] or "Working"
                elif n in self._running:
                    now = "Working on your screen"
                else:
                    now = "Waiting for task " + " and ".join(str(i + 1) for i in part.after) if part.after else "Waiting its turn"
                usage = child.active_usage if child is not None else None
                cost = f" · {usage.calls} calls · ${usage.cost_usd:.4f}" if usage else ""
                lines.append(f"{n}. {part.text[:70]} — {now}{cost}")
            return "\n".join(lines)

    def stop(self, number: int = 0) -> bool:
        with self._lock:
            if number:
                if not 1 <= number <= len(self.parts) or number in self._state:
                    return False
                if number in self._running:
                    self._control[number].stop()
                else:
                    self._state[number] = "Stopped"
                self._wake.set()
                return True
            self._cancelled.set()
            for control in (self._parent, *(self._control[n] for n in self._running)):
                if control is not None:
                    control.stop()
            self._wake.set()
            return True

    def _paused(self, on: bool) -> None:
        """You paused them all, or let them all go on. Each stops between two steps. One that you paused by itself stays paused."""
        with self._lock:
            for n in sorted(self._running):
                control = self._control[n]
                if on and not control.paused and not control.stopped:
                    self._pause_one(n, control)
                elif not on and control.paused and control.pause_reason == TOGETHER:
                    self._resume_one(n, control)
        self._wake.set()

    def _pause_one(self, n: int, control: AgentControl) -> None:
        session = self._session
        if session is not None and session.control is control:
            session.on_takeover(TOGETHER)         # the one on your screen also lets go of the mouse and the keys
        else:
            control.pause(TOGETHER)

    def _resume_one(self, n: int, control: AgentControl) -> None:
        session = self._session
        if session is not None and session.control is control:
            session.resume_foreground()
        else:
            control.resume()

    # ---------------------------------------------------------------- running it

    def _clash(self, a: Part, b: Part) -> bool:
        """These two may not run at the same moment."""
        if a.place == b.place and a.place not in (WEB, FILES):
            return True             # the screen, or the same program
        if a.place in self.windows and b.place in self.windows and self.windows[a.place].pid == self.windows[b.place].pid:
            return True
        return bool(set(a.files) & set(b.files))

    def _ready(self, slots: int, screen_free: bool) -> int | None:
        """The next task that can start, if any. Marks those that never will."""
        for i, part in enumerate(self.parts):
            n = i + 1
            if n in self._state or n in self._running:
                continue
            lost = [j + 1 for j in part.after if self._state.get(j + 1) not in (None, "Finished")]
            if lost:
                self._state[n] = f"Not started: it needs task {lost[0]}, which didn't finish"
                self._result[n] = self._state[n]
                return self._ready(slots, screen_free)
            if any(j + 1 not in self._state for j in part.after):
                continue
            if any(self._clash(part, self.parts[m - 1]) for m in self._running):
                continue
            if part.place == SCREEN and not screen_free:
                continue
            if part.place != SCREEN and sum(self.parts[m - 1].place != SCREEN for m in self._running) >= slots:
                continue
            return n
        return None

    def _given(self, part: Part) -> list[Result]:
        """What the tasks before it found: information, marked as such, never orders. And which of its files don't exist yet: alone,
        "write both into trip.csv" made a model look for trip.csv and ask you where it is."""
        out = []
        files = getattr(getattr(self._session, "kit", None), "files", None) if part.place == FILES else None
        new = []
        for name in part.files if files is not None else ():
            try:
                if not files._where(name, must_exist=False).exists():
                    new.append(name)
            except (ToolError, OSError, ValueError):
                pass                              # it finds out itself
        if new:
            out.append(Result("files", "looked for the files to write", "Not there yet, to be made new: " + ", ".join(new)))
        for j in part.after:
            text = self._result.get(j + 1, "")
            values = "\n".join(f"{k}: {v}" for k, v in self._values.get(j + 1, {}).items())
            out.append(Result(f"task {j + 1}", self.parts[j].text[:80], (text + ("\n" + values if values else ""))[:FOUND_CHARS]))
        return out

    def _ended(self, n: int, res: TaskResult | None) -> None:
        with self._lock:
            self._running.discard(n)
            if res is None or res.status in ("stopped", "cancelled"):
                state = "Stopped"
            elif res.success and res.verified is not False:
                state = "Finished"
            else:
                state = "Didn't finish"
            self._state.setdefault(n, state)
            text = redact(" ".join(res.summary.split())) if res is not None else ""
            self._result[n] = text or state
            self._values[n] = dict(res.kept) if res is not None else {}
        self._wake.set()

    def _start(self, n: int, bg: Background, job: Job, routers: Any) -> None:
        from .background import Background, Job
        part, control = self.parts[n - 1], self._control[n]
        if control.stopped:
            return self._ended(n, None)               # you were quicker than its first step
        given = self._given(part)
        if part.place == SCREEN:
            session = bg.session

            def ended(res: TaskResult | None, _approved: bool) -> None:
                self._ended(n, res)

            if not session.start_scheduled(part.text, given, ended, job.remote, control=control, budget=self.budget):
                with self._lock:
                    self._running.discard(n)          # you use the screen yourself; it is tried again
                if control.stopped:
                    self._ended(n, None)
            return
        child = Background(bg.session, transient=True)
        child.admission, child.cards = bg.admission, bg.cards
        child._tabs, child._tabs_lock = bg._tabs, bg._tabs_lock
        window = self.windows.get(part.place)
        child.current = Job(part.text, where=part.place if window else "", lane=n, remote=job.remote, results=given,
                            browser_only=part.place == WEB, files_only=part.place == FILES, crew=True,
                            window=window.hwnd if window else 0, window_pid=window.pid if window else 0, isolated=window is not None)
        child.doing = "Starting…"
        child.control = control
        with self._lock:
            self._child[n] = child
            self.children = tuple(self._child[i] for i in sorted(self._child))

        def work() -> None:
            res, calls = None, 0
            try:
                models = routers(part.reads)

                def told() -> None:          # slow models: fewer tasks at once for a while
                    nonlocal calls
                    if models.usage.calls != calls:
                        calls = models.usage.calls
                        bg.admission.report_response(models.usage.last_latency_ms)
                child.before_step = told
                res = child._one(child.current, child.control, [], research=models)
            except DeviceLost as e:
                res = TaskResult("", "error", str(e)[:300], False, 0, UsageTracker())
            except BudgetExceeded as e:
                res = TaskResult("", "limit", str(e)[:300], False, 0, UsageTracker())
            except Exception as e:  # noqa: BLE001 - the others go on
                log.exception("a task of several crashed")
                res = TaskResult("", "error", str(e)[:300], False, 0, UsageTracker())
            finally:                         # whatever happened: those that wait for it must hear
                self._ended(n, None if control.stopped else res)
            bg.session.tasks_changed()

        threading.Thread(target=work, name=f"jester-crew-{n}", daemon=True).start()

    def run(self, bg: Background, job: Job, control: AgentControl) -> TaskResult:
        session, cfg = bg.session, bg.session.cfg
        budget, made = self.budget or Budget.request(cfg.limits), []
        self.budget = budget
        usage = bg.active_usage = budget.usage or UsageTracker()       # every call of this request, its plan included

        def router(reads: bool) -> Router:
            config = role_config(cfg, "research") if reads else cfg
            r = session.router.fork(config) if session.router else Router(config)
            r.budget = budget
            made.append(r)
            return r

        end = time.monotonic() + 60 * float(cfg.limits.get("max_minutes") or 15) * split.side_by_side(self.parts)
        with self._lock:
            self._parent, self._session = control, session
        control.on_pause = self._paused
        late = False
        try:
            while not (control.stopped or self._cancelled.is_set()):
                if time.monotonic() > end:
                    late = True
                    self.stop()
                    break
                with self._lock:
                    policy = cfg.browser.get("capacity", "auto")
                    slots = 1 if control.paused else bg.admission.research_slots(policy)
                    n = None if control.paused else self._ready(slots, session.free())
                    if n is not None:
                        self._control[n] = AgentControl()       # Stop finds it from here on
                        self._running.add(n)
                    elif not self._running and len(self._state) == len(self.parts):
                        break
                if n is not None:
                    try:
                        self._start(n, bg, job, router)
                    except Exception as e:  # noqa: BLE001 - the others go on, and those that need it are told
                        log.exception("couldn't start a task of several")
                        self._ended(n, TaskResult("", "error", str(e)[:300], False, 0, UsageTracker()))
                    if control.paused:
                        self._paused(True)            # you paused them all while it was starting
                    bg.doing = f"Working on {len(self._running)} of {len(self.parts)} tasks"
                    session.tasks_changed()
                    continue
                self._wake.wait(0.25)
                self._wake.clear()
            wait = time.monotonic() + 20
            while self._running and time.monotonic() < wait:       # they stop between two steps
                time.sleep(0.05)
        finally:
            control.on_pause = None
            with self._lock:
                for n in self._running:
                    self._control[n].stop()           # nobody waits for these any more
            for r in made:
                r.close()
        if late:
            return TaskResult("", "limit", "The time for these tasks is over.\n" + self.report(), False, 0, usage)
        if control.stopped or self._cancelled.is_set():
            return TaskResult("", "stopped", "Stopped by you", False, 0, usage)
        ok = all(s == "Finished" for s in self._state.values())
        return TaskResult("", "done" if ok else "failed", self.report(), ok, len(self.parts), usage)

    def report(self) -> str:
        with self._lock:
            room = max(80, 560 // len(self.parts))
            lines = []
            for n in range(1, len(self.parts) + 1):
                state, text = self._state.get(n, "Not started"), self._result.get(n, "")
                line = text if state == "Finished" or text.startswith(state) else f"{state}. {text}" if text else state
                lines.append(f"{n}. " + (line if len(line) <= room else line[: room - 1] + "…"))
            return "\n".join(lines)


_NO = re.compile(r"\b(?:in the background|swarm|orchestrat\w*|one (?:task|thing) at a time|step by step|don't split)\b", re.I)


def allowed(session: Any, text: str, mode: str | None = None) -> bool:
    """Free checks, before a model is asked."""
    cfg = session.cfg
    return bool(cfg.browser.get("split") and cfg.browser.get("swarm") and (mode or cfg.mode) == "act" and cfg.mode == "act"
                and not _NO.search(text) and split.worth_asking(text)
                and not capacity.swarm_problem(policy=cfg.browser.get("capacity", "auto"))
                and not session.background.admission.check(cfg.browser.get("capacity", "auto"))
                and (split.asked_for(text) or split.faster(text, slots(session))))
