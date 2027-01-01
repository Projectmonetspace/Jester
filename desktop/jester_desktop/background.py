"""Background tasks: a second task that works while you keep the mouse, the keyboard and the screen.

"In the background, find the three cheapest flights to Goa on Friday." It works in a browser tab of its own (through
the browser extension), with your files and connections, and never touches your tabs, your mouse or what is in front.
A worker (workers.py) runs the same way, on another screen.

- One background task at a time by default. Explicit swarm pairs may use a second browser tab.
- Nothing risky happens unseen: sending, buying, deleting and the rest still wait for your click. The card shows on
  Jester's pill once no other task is using it, with a notification, and no answer in ten minutes means no.
- Esc twice stops background tasks too.
"""
from __future__ import annotations

import logging
import queue
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from jester_core import vault
from jester_core.datatypes import ActionResult, DeviceLost, Element, Observation
from jester_core.loop import Agent, AgentControl, TaskResult
from jester_core.paths import data_dir
from jester_core.taskstore import TaskStore
from jester_core.tools import ToolBox, ToolError
from jester_core.tools.browser import Link
from jester_core.usage import UsageTracker

from . import capacity, native, workers
from .page import UNSURE, _parse
from .together import RemoteAsk, also

if TYPE_CHECKING:
    from jester_core.providers.router import Router
    from .crew import Crew
    from .orchestrator import Orchestrator
    from .runner import Session

log = logging.getLogger(__name__)
MAX_WAITING = 10
KEEP_TABS = 3             # finished tabs left open for you to look at; the oldest are closed
APPROVAL_S = 600.0
CARD_S = 60.0             # a card for another program's request: you may be looking at that program
SETTLED_S = 1.5           # the pill must have been free this long before a card takes it
CLICK_GUARD_S = 0.7       # a click this soon after the card appeared was meant for something else

_START = [re.compile(p, re.I) for p in (
    r"^(?:(?:hey |ok )?jester,? )?(?:please )?in the background(?! of\b| music\b| noise\b| colou?r\b| image\b),? (?:please )?(.+)$",
    r"^(?:please )?background (?:mein|me|main) (.+)$",
    r"^बैकग्राउंड में (.+)$",
    r"^(.+?),? (?:and )?(?:do|run) (?:it|this|that) in the background[.!]?$")]
_STOP = re.compile(r"^(?:stop|cancel|end) (?:the |that |my |all )*background (?:tasks?|jobs?|work)[.!]?$", re.I)
_WHAT = re.compile(r"^(?:what(?:'s|’s| is) (?:running|happening|going on) in the background"
                   r"|(?:how is|how's) the background (?:task|job)(?: going)?)[?.]?$", re.I)


# Speech engines differ on punctuation and on "one" versus "1". A bare
# invocation starts a local dialogue. Never guess work from history or the screen.
_SWARM = re.compile(r"(?:start |enable )?swarm(?: mode| the fuck out of it)?", re.I)
_FIRST = re.compile(r"(?:first task|task (?:one|1))[:,. ]+(.+)", re.I)
_SECOND = re.compile(r"(?:second task|task (?:two|2))[:,. ]+(.+)", re.I)
_SPLIT = re.compile(r"\s*\|\s*|[, .;]+(?:in parallel with|(?:and )?(?:second task|task (?:two|2))[:,.]?) +", re.I)
_GUIDE = ("Swarm runs two web tasks at once in separate tabs while you keep working. "
          "Say “first task” and what to find, then “second task” and what to compare. Say “stop swarm” to cancel.")
_HELP = "Say “Swarm, first web task in parallel with second web task”, or use “swarm: first web task | second web task”."


def wanted(text: str) -> str | None:
    """The task, if you asked for it to run in the background."""
    return next((m[1].strip() for m in (p.match(text.strip()) for p in _START) if m), None)


# ------------------------------------------------------------------------------ its screen: one browser tab

class BackgroundDevice:
    platform = "browser"

    def __init__(self, link: Link | None, max_elements: int = 150) -> None:
        self.link = link
        self.research_only = False
        self.cancel: threading.Event | None = None
        self.max_elements = max_elements
        self.tab: int | None = None
        self.browser = ""
        self.acted = False
        self._els: dict[int, Element] = {}
        self._names: dict[str, str] = {}

    def ask(self, op: str, args: dict[str, Any] | None = None, timeout: float = 6.0,
            cancel: threading.Event | None = None) -> Any:
        """One question about our own tab. TimeoutError: it may or may not have been done."""
        if self.research_only and op not in ("bg_open", "bg_page", "bg_text", "bg_scroll", "bg_back", "bg_close"):
            raise ToolError("Research tabs cannot click, type or submit.")
        if self.link is None:
            raise ToolError("the browser extension isn't connected")
        if self.tab is None and op != "bg_open":
            raise ToolError("no page is open yet; use browser.open")
        if op != "bg_close":
            cancel = self.cancel or cancel
        if cancel is not None and cancel.is_set():
            raise ToolError("stopped")
        p = self.link.post(op, {**(args or {}), "tab": self.tab}, self.browser if self.tab is not None else "", cancel=cancel)
        if p is None:
            raise ToolError("the browser isn't connected any more")
        try:
            got = p.result(timeout, cancel)
        except TimeoutError:
            if op in ("bg_click", "bg_type", "bg_enter"):
                raise
            raise ToolError("the page didn't answer in time") from None
        except ToolError as e:
            if "was closed" in str(e):
                self.tab = None
            raise
        if op == "bg_open":
            self.tab, self.browser = int(got["id"]), p.browser
        return got

    def observe(self) -> Observation:
        def nothing(why: str) -> Observation:
            self._els, self._names = {}, {}
            return Observation("browser", 1280, 800, [], time.time(), "browser", f"({why})")

        if self.tab is None:
            return nothing("no page is open in your tab yet")
        try:
            raw = self.ask("bg_page", {}, 12)
            page = _parse(raw)
            width, height = max(1, int(page["view"]["w"])), max(1, int(page["view"]["h"]))
        except ToolError as e:
            return nothing(str(e))
        except (KeyError, TypeError, ValueError):
            log.debug("odd answer from the page", exc_info=True)
            return nothing("the page couldn't be read")
        els = []
        for i, it in enumerate(page["items"], start=1):
            secret = bool(it.get("password"))
            role = it["role"]
            els.append(Element(
                id=i, role=role, bounds=tuple(it["box"]), name=it["name"], value="" if secret else it["value"],
                enabled=it.get("enabled") is not False, focused=bool(it.get("focused")),
                editable=bool(it.get("editable")), clickable=role not in ("text", "image"),
                checked=it["checked"] if isinstance(it.get("checked"), bool) else None, password=secret,
                filled=secret and it.get("filled") is True,
                selected=bool(it.get("selected")), native_id=it["ref"],
                options=[str(o)[:40] for o in list(it.get("options") or [])[:25]]))
        self._els = {e.id: e for e in els}
        self._names = {it["ref"]: it["name"] for it in page["items"]}
        host = urlsplit(str(page.get("url") or "")).hostname or ""
        title = " ".join(str(page.get("title") or "").split())[:200]
        return Observation("browser", width, height, els, time.time(), "browser",
                           f"{title} — {host}" if host and host not in title else title)

    def _ref(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> str | None:
        t = action.get("target")
        if isinstance(t, dict) and t.get("element") in self._els:
            return self._els[t["element"]].native_id
        if "target" in points:
            x, y = points["target"]
            here = [e for e in self._els.values() if e.bounds[0] <= x < e.bounds[0] + e.bounds[2]
                    and e.bounds[1] <= y < e.bounds[1] + e.bounds[3]]
            if here:
                return min(here, key=lambda e: e.bounds[2] * e.bounds[3]).native_id
        return None

    def line_breaks(self, action: dict[str, Any]) -> str:
        return "text"  # the page puts it in, without any key

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        name, ref = action["action"], self._ref(action, points)
        if ref is None and "target" in action:
            return ActionResult(False, "that isn't on the page now; look again")
        if name == "type" and ref is None:
            ref = next((e.native_id for e in self._els.values() if e.focused and e.editable), None)
            if ref is None:
                return ActionResult(False, "no field has the keyboard: say which one to type in (target)")
        at = {} if ref is None else {"ref": ref, "name": self._names.get(ref)}
        try:
            if name == "click":
                if action.get("button", "left") != "left":
                    return ActionResult(False, "only plain clicks work in a background tab")
                self.ask("bg_click", at)
            elif name == "scroll":
                r = self.ask("bg_scroll", {**at, "direction": action.get("direction", "down"),
                                           "amount": int(action.get("amount", 3) or 3)})
                if r and r.get("moved") is True:
                    return ActionResult(True, data={"scrolled": True})
                return ActionResult(False, "it doesn't scroll any further")
            elif name == "type":
                if action.get("text") or action.get("clear") or "target" in action:
                    self.ask("bg_type", {**at, "text": str(action.get("text", "")), "clear": bool(action.get("clear"))})
                if action.get("submit"):
                    self.ask("bg_enter")
            else:
                return ActionResult(False, f"{name} doesn't work in a background tab")
        except TimeoutError:
            return UNSURE
        except ToolError as e:
            return ActionResult(False, str(e))
        self.acted = True
        return ActionResult(True)

    def show(self) -> None:
        """Bring our tab to the front (you pressed the button)."""
        try:
            self.ask("bg_show")
        except (ToolError, TimeoutError) as e:
            log.info("couldn't show the tab: %s", e)

    def close(self) -> None:
        """Close our tab, unless you are looking at it."""
        try:
            if self.tab is not None:
                self.ask("bg_close")
        except (ToolError, TimeoutError):
            pass


class FilesDevice:
    """A task that only makes or changes documents: it has tools and no screen at all."""

    platform = "files"

    def observe(self) -> Observation:
        return Observation("files", 0, 0, [], time.time(), "", "")

    def line_breaks(self, action: dict[str, Any]) -> str:
        return "text"

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        return ActionResult(False, "there is no screen here; use a tool")

    def close(self) -> None:
        pass


# ------------------------------------------------------------------------------ asking you

class BackgroundInteraction:
    """The loop's way to ask you something while the pill may belong to another task."""

    def __init__(self, bg: Background, control: AgentControl, device: Any) -> None:
        self.bg, self.control, self.device = bg, control, device
        self.answers: queue.Queue[tuple[str, str]] = queue.Queue()
        self.card: dict[str, Any] | None = None    # what you are being asked now
        self.details = ""
        self.place = "In the background"
        self.remote: RemoteAsk | None = None       # your phone may answer too
        self._shown_at = 0.0
        self.cursor: tuple[int, int, int, int] | None = None

    def moved(self, point: tuple[int, int], width: int, height: int) -> None:
        """Last accepted target in this worker's coordinate system. Never inject input."""
        x, y = point
        self.cursor = (x, y, width, height) if 0 <= x < width and 0 <= y < height else None

    def hud(self, state: dict[str, Any]) -> None:
        if self.bg.current and self.bg.current.lane and state.get("state") == "thinking":
            self.bg.admission.check(self.bg.session.cfg.browser.get("capacity", "auto"), active=True)
        self.details = str(state.get("reply") or "")
        if self.remote is not None:
            self.remote.hud(state)
        text = str(state.get("text") or "")
        if text and state.get("state") in ("thinking", "acting"):
            self.bg.doing = text

    @property
    def on_screen(self) -> bool:
        """The card is what the pill shows now."""
        m, c = self.bg.session.hud.view.model, self.card
        return c is not None and not self.bg.session.running and (m.state, m.text) == (c["state"], c["text"])

    def click(self, name: str, auto: bool = False) -> None:
        """A button on the card. Only a real click gets here: a voice or a model never does."""
        if name == "show":
            self.device.show()
        elif auto or name != "approve" or time.monotonic() - self._shown_at >= CLICK_GUARD_S:
            self.answers.put((name, ""))

    def _wait(self, card: dict[str, Any], accept: set[str], limit_s: float | None, say: str) -> tuple[str, str]:
        # The foreground and both browser tasks share one pill. Only one background
        # task can own an approval, handoff or question at a time.
        while not self.bg.cards.acquire(timeout=0.1):
            if self.control.stopped:
                return "stop", ""
        try:
            if self.control.stopped:
                return "stop", ""
            if self.bg.current and self.bg.current.lane:
                card["text"] = f"Task {self.bg.current.lane}: {card['text']}"[:200]
            return self._show_card(card, accept, limit_s, say)
        finally:
            self.bg.cards.release()

    def _show_card(self, card: dict[str, Any], accept: set[str], limit_s: float | None, say: str) -> tuple[str, str]:
        s = self.bg.session
        while not self.answers.empty():
            self.answers.get_nowait()
        end = None if limit_s is None else time.monotonic() + limit_s
        before, busy_at, posted, spoken = "hidden", time.monotonic() - SETTLED_S, 0.0, False
        self.card = card
        s.notify("Jester needs you", str(card.get("reply") or card["text"])[:200])
        if s.running:
            s._toast(f"{self.who} needs you: {card['text']}"[:110])
        with also(self.remote, "approve" if card["state"] == "approval" else "ask" if card.get("ask") else "handoff",
                  str(card["text"]), str((card.get("approval") or {}).get("category") or ""), limit_s,
                  lambda kind, text: self.answers.put((kind, text))):
            return self._answered(card, accept, end, say, before, busy_at, posted, spoken)

    @property
    def who(self) -> str:
        return "The background task" if self.place == "In the background" else f"The task {self.place[0].lower()}{self.place[1:]}"

    def _answered(self, card: dict[str, Any], accept: set[str], end: float | None, say: str, before: str,
                  busy_at: float, posted: float, spoken: bool) -> tuple[str, str]:
        s = self.bg.session
        try:
            while not self.control.stopped:
                now = time.monotonic()
                if end is not None and now > end:
                    return "timeout", ""
                state = s.hud.view.model.state
                if self.on_screen:
                    busy_at = 0.0
                elif s.running or state not in ("hidden", "ready", "done", "error"):
                    busy_at = now
                elif now - posted > 1.0 and now - busy_at >= (6.0 if state == "error" else SETTLED_S):
                    before = state
                    doc = {**card, "task": self.bg.current_text, "steps": [], "queue": s.queued_texts()}
                    if card["state"] == "approval":
                        left = 600.0 if end is None else end - now
                        doc["approval"] = {**card["approval"], "timeout_ms": max(1000, int(left * 1000))}
                    s.hud.post(doc)
                    self._shown_at = posted = now
                    if not spoken:
                        spoken = True
                        s.ui.say(say)
                try:
                    kind, text = self.answers.get(timeout=0.1)
                except queue.Empty:
                    continue
                if kind in accept or kind in ("stop", "cancel", "elsewhere"):
                    return kind, text
            return "stop", ""
        finally:
            shown, self.card = self.on_screen, None
            if shown:
                s.card_done(before)

    def approve(self, prompt: str, category: str, timeout_s: float, control: AgentControl) -> bool:
        limit = float(self.bg.session.cfg.safety.get("background_approval_timeout_s", APPROVAL_S))
        card = {"state": "approval", "text": prompt[:200], "buttons": ["approve", "cancel"],
                "approval": {"prompt": prompt, "category": category},
                "reply": (self.details if self.details not in ("", prompt)
                          else f"{self.place}: {self.bg.current_text[:200]}\n{prompt}")[:900]}
        kind, _ = self._wait(card, {"approve"}, max(limit, timeout_s),
                             f"{self.who} asks: {prompt} Click Approve if that's right.")
        return kind == "approve"

    def handoff(self, prompt: str, control: AgentControl) -> bool:
        if getattr(self.device, "virtual", False):
            return False            # nobody can sit down at a virtual screen
        show = ["show"] if isinstance(self.device, native.WindowDevice) or (
            isinstance(self.device, BackgroundDevice) and self.device.tab is not None) else []
        card = {"state": "paused", "text": prompt[:200], "buttons": [*show, "resume", "stop"],
                "reply": f"{prompt}\n{self.place}: {self.bg.current_text}"[:600]}
        return self._wait(card, {"resume"}, None, prompt)[0] == "resume"

    def ask(self, question: str, control: AgentControl) -> str | None:
        card = {"state": "paused", "text": question[:200], "buttons": ["stop"], "ask": True, "reply": question[:600]}
        kind, text = self._wait(card, {"answer"}, None, question)
        return text if kind == "answer" else None

    def point(self, point: tuple[int, int], label: str, shape: str, control: AgentControl) -> bool:
        return True


# ------------------------------------------------------------------------------ running them

@dataclass
class SwarmReplies:
    """Shared by just the two jobs in one pair. Publish their updates in order."""
    lock: threading.Lock = field(default_factory=threading.Lock)
    lines: dict[int, str] = field(default_factory=dict)

    def add(self, lane: int, success: bool, text: str) -> str:
        line = f"Task {lane}" + (": " if success else " didn't finish: ") + " ".join(text.split())
        self.lines[lane] = line if len(line) <= 299 else line[:298] + "…"
        return "\n".join(self.lines[i] for i in (1, 2)) if len(self.lines) == 2 else ""


@dataclass
class Job:
    text: str
    where: str = ""                                                      # "" = a browser tab; else a worker's name
    on_end: Callable[[TaskResult | None, bool], None] | None = None      # (result, something you approved was done)
    results: list[Any] = field(default_factory=list)                     # information that comes with it (new files)
    phone: str = ""                                                      # it runs on this paired phone (together.py)
    done: list[Any] = field(default_factory=list)                        # what was already done, if you passed it on
    kept: dict[str, str] = field(default_factory=dict)                   # and the exact values it had kept (kept.py)
    window: int = 0                                                      # it works in this open window (native.py)
    window_pid: int = 0  # bind an explicitly targeted window to its process at submission
    isolated: bool = False  # UI Automation only, no file or connection tools
    browser_only: bool = False
    files_only: bool = False  # documents and connections, no screen (crew.py)
    crew: bool = False        # one of several tasks from one request (crew.py)
    lane: int = 0  # 1 or 2 for an explicitly requested pair of independent web tasks
    remote: RemoteAsk | None = None                                      # it came from the phone, which may answer
    replies: SwarmReplies | None = None
    team: Orchestrator | Crew | None = None
    external: bool = False  # MCP phone requests cannot be saved, resumed or sent after reconnection
    routine: bool = False   # from a connected program with full access: plain form buttons need no card
    phone_stage: str = ""
    source: str = ""  # explicit comparison page from the user


# A comparison needs independent subjects and a public lookup, not just a long sentence.
# Keep in sync with PublicResearch.kt on paired Android.
_QUERY = re.compile(r"^(?:please |can you |could you )?(?:compare|research|check|find|look up|which|what are|when do|how much|who has)\b", re.I)
_RESEARCH_SPLIT = re.compile(r"\s(?:and|or|versus|vs\.?)\s+\S", re.I)
_FACT = re.compile(r"\b(?:prices?|costs?|hours|times?|admission|tickets?|closing|opens|closes|flights?|fares?|schedules?|reviews?|specifications|specs|features|availability|weather|policies|rates?|online|websites?)\b|https?://", re.I)
_EXCLUDE = re.compile(r"\b(?:open|opening and closing|prices and hours|hours and prices|pros and cons|my|our|private|local|files?|folders?|documents?|email|inbox|account|password|secret|token|api key|calendar|screen|clipboard|send|write|save|delete|download|upload|buy|book|purchase|order|post|submit|click|type|install|launch|minimize|then|without|never|avoid|offline|instead|not|don’t|don't|single|one tab|one agent|no)\b|[|;]", re.I)


def automatic_research(text: str) -> bool:
    if len(text) > 4000 or _EXCLUDE.search(text):
        return False
    from .research_route import independent, unsuitable
    if _QUERY.match(text) and _RESEARCH_SPLIT.search(text) and _FACT.search(text):
        return not unsuitable(text)
    return bool(independent(text))


class Background:
    def __init__(self, session: Session, store: TaskStore | None = None, *, transient: bool = False) -> None:
        self.session = session
        self.transient = transient
        self.admission = capacity.Admission()
        self.sources: list[str] = []
        self.on_read: Callable[[str, str], None] | None = None
        self.last_report = ""
        self.last_listings = None
        self.last_pages: tuple[str, ...] = ()
        self.active_usage: UsageTracker | None = None
        self.queue: list[Job] = []
        self.current: Job | None = None
        self.control: AgentControl | None = None
        self.ui: BackgroundInteraction | None = None
        self.before_step: Callable[[], None] | None = None
        self.step = 0
        self.doing = ""
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self.cards = threading.Lock()
        self.second: Background | None = None
        self._draft: tuple[float, str] | None = None
        self._tabs: list[BackgroundDevice] = []
        self._tabs_lock = threading.Lock()
        self.store = store if store is not None else TaskStore(data_dir() / "background.json") if session.resident and not transient else None
        self.cut_off: list[str] = []
        if self.store is not None:
            self._recover(self.store)
            if store is None and vault.where(data_dir() / "swarm-2.json").exists():
                self._recover(TaskStore(data_dir() / "swarm-2.json"))

    def _recover(self, store: TaskStore) -> None:
        if cut := store.recover():
            lost = [cut.get("task"), *(cut.get("queue") or [])]
            self.cut_off.extend(str(t["text"]) for t in lost if t and t.get("text"))
            store.forget_interrupted()

    @property
    def running(self) -> bool:
        return self.current is not None

    @property
    def current_text(self) -> str:
        return self.current.text if self.current else ""

    def why_not(self) -> str:
        """Why a background task can't run ("" = it can)."""
        kit = self.session.kit
        if kit is None:
            return "Background tasks need Jester's tools, which are turned off."
        if kit.browser is not None and kit.browser.connected:
            return ""
        if kit.background_box(lambda *a: None).all():
            return ""
        return ("Background tasks work in a browser tab of their own, so they need Jester's browser extension. "
                "Set it up under Tools in the tray menu." + (" Or name a program that is open: “in the background, in Notepad, …”."
                                                             if sys.platform == "win32" else ""))

    def _lanes(self) -> tuple[Background, ...]:
        return (self, self.second) if self.second else (self,)

    def _swarm(self, text: str, mode: str | None) -> str:
        self._draft = None
        tasks = [part.strip() for part in _SPLIT.split(text)]
        if first := _FIRST.fullmatch(tasks[0]):
            tasks[0] = first[1]
            if len(tasks) == 1:
                if why := self.web_problem(True, mode):
                    return why
                self._draft = time.monotonic() + 90, first[1]
                return "Got the first task. Say “second task” followed by the other web task, or “stop swarm”."
        if len(tasks) != 2 or not all(tasks) or any(len(task) > 4000 for task in tasks):
            return _HELP
        if tasks[0].casefold() == tasks[1].casefold():
            return "Those tasks sound identical. Please give me two different web tasks."
        why = self.start_web([Job(text) for text in tasks], mode)
        return why or "Started two web tasks. Say “swarm status”, “stop task 1”, “stop task 2” or “stop swarm”."

    def team_problem(self, mode: str | None = None, *, check_busy: bool = True) -> str:
        if (mode or self.session.cfg.mode) != "act" or self.session.cfg.mode != "act":
            return "Switch to act mode on the computer."
        if why := capacity.swarm_problem(orchestrator=True, policy=self.session.cfg.browser.get("capacity", "auto")):
            return why
        if not self.session.cfg.browser.get("orchestrator", False):
            return "Enable Orchestrator under Tools → Parallel tasks on the computer."
        return self.web_problem(True, mode, check_busy=check_busy)

    def start_team(self, job: Job, mode: str | None = None) -> str:
        from .orchestrator import Orchestrator
        with self._lock:
            if not job.text.strip() or len(job.text) > 4000:
                return "Give a web research goal of up to 4,000 characters."
            if why := self.team_problem(mode):
                return why
            self.last_report = ""
            self.last_pages = ()
            self.last_listings = None
            job.team = Orchestrator()
            self._enqueue(job)
            return ""

    def start_crew(self, text: str, crew: Crew, remote: RemoteAsk | None = None) -> str:
        """Several tasks from one request. Why not, or an empty string."""
        with self._lock:
            if any(bg._thread is not None for bg in self._lanes()):
                return "Background work is still running."
            self.last_report, self.last_pages, self.last_listings = "", (), None
            self._enqueue(Job(text, team=crew, remote=remote))
            return ""

    def _team(self) -> Orchestrator | Crew | None:
        with self._lock:
            job = self.current or next(iter(self.queue), None)
            return job.team if job else None

    def web_problem(self, pair: bool, mode: str | None = None, *, check_busy: bool = True) -> str:
        if pair and (problem := capacity.swarm_problem(policy=self.session.cfg.browser.get("capacity", "auto"))):
            return problem
        if pair and (problem := self.admission.check(self.session.cfg.browser.get("capacity", "auto"))):
            return problem
        if pair and not self.session.cfg.browser.get("swarm", False):
            return "Swarm is off. Allow it under Tools → Parallel tasks on the computer."
        if (mode or self.session.cfg.mode) != "act":
            return "Switch to act mode on the computer."
        kit = self.session.kit
        if kit is None or kit.browser is None or not kit.browser.connected:
            return "Connect the Jester browser extension in Chrome or Edge on the computer."
        if pair and check_busy and any(bg._thread is not None for bg in self._lanes()):
            return "Background work is still running. Wait for it to finish before starting a swarm."
        return ""

    def start_web(self, jobs: list[Job], mode: str | None = None) -> str:
        """One or two browser-only jobs. Return a refusal or an empty string on success."""
        with self._lock:
            if len(jobs) not in (1, 2):
                return "Choose one or two web tasks."
            if why := self.web_problem(len(jobs) == 2, mode):
                return why
            if len(jobs) == 1:
                if why := self.refuse(jobs[0]):
                    return why
                self._enqueue(jobs[0])
                return ""
            self._second_lane()
            replies = SwarmReplies()
            for lane, bg in enumerate(self._lanes(), 1):
                job = jobs[lane - 1]
                job.lane = lane
                job.replies = replies
                bg._enqueue(job)
        return ""

    def _second_lane(self) -> Background:
        if self.second is None:
            self.second = Background(self.session, TaskStore(data_dir() / "swarm-2.json"))
            self.second.admission = self.admission
            self.second.cards = self.cards
            self.second._tabs, self.second._tabs_lock = self._tabs, self._tabs_lock
        return self.second

    def window_input(self, position: tuple[int, int] | None) -> None:
        """Use existing input hooks. Never wait for a worker lock on the listener thread."""
        if not self.current and not (self.second and self.second.current):
            return
        pid = None
        for lane in self._lanes():
            control, job = lane.control, lane.current
            if not control or not job or not job.window_pid or not job.window or control.stopped:
                continue
            if pid is None:
                try:
                    pid = native.input_process(position)
                except (OSError, AttributeError, ValueError):
                    pid = 0
            if pid and pid != job.window_pid:
                continue
            if lane.control is not control or lane.current is not job:
                continue
            ui = lane.ui
            if ui and ui.control is control and isinstance(ui.device, native.WindowDevice):
                ui.device.interrupt()
            control.pause("You used this program" if pid else "Could not identify the active program")

    def _window_queue(self, job: Job) -> str:
        """Route only local, explicit, tool-free Windows work. Never split a process."""
        with self._lock:
            cfg = self.session.cfg
            if cfg.mode != "act":
                return "Switch to act mode on the computer."
            if not job.window_pid:
                return "The window is no longer available."
            job.isolated = True
            if self._team():
                return "Wait for the research team to finish or say stop swarm."
            for bg in self._lanes():
                with bg._lock:
                    if any(j.window_pid == job.window_pid for j in ([bg.current] if bg.current else []) + bg.queue):
                        job.lane = 1 if bg is self else 2
                        return bg.refuse(job) or bg._enqueue(job)
            busy = [bg for bg in self._lanes() if bg.current or bg.queue]
            lane = self
            why = ""
            if len(busy) == 1:
                active = busy[0]
                head = active.current or next(iter(active.queue), None)
                if head and head.isolated:
                    policy = cfg.browser.get("capacity", "auto")
                    why = capacity.swarm_problem(native=True, policy=policy) or self.admission.check(policy)
                    lane = active if why else self._second_lane() if active is self else self
                else:
                    lane = active
            job.lane = 1 if lane is self else 2
            return lane.refuse(job) or lane._enqueue(job) + (" " + why if why else "")

    def _swarm_status(self) -> list[str]:
        active = []
        for bg in self._lanes():
            with bg._lock:
                job = bg.current or next(iter(bg.queue), None)
                if job and job.lane:
                    progress = "Paused" if bg.control and bg.control.paused else bg.doing[:60] or "Starting…"
                    usage = bg.active_usage
                    cost = f" · {usage.calls} calls · ${usage.cost_usd:.4f}" if usage else ""
                    target = f"{job.where} · " if job.window else ""
                    active.append(f"{job.lane}: {target}{job.text[:100]} — {progress}{cost}")
        return active

    def swarm_control(self, text: str, mode: str | None = None) -> str | None:
        text = text.strip().rstrip("!?.").strip()
        if _STOP.match(text):
            return self.handle(text, mode)
        if self._draft and time.monotonic() >= self._draft[0]:
            self._draft = None
        key = text.casefold()
        if m := re.fullmatch(r"(pause|resume) (?:swarm )?task (one|two|three|four|five|[1-5])", key):
            number = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}.get(m[2]) or int(m[2])
            team = self._team()
            if team and team.finished(number):
                return "No matching task is running."
            for bg in team.children if team else self._lanes():
                with bg._lock:
                    if bg.current and bg.current.lane == number and bg.control and not bg.control.stopped:
                        if bg.ui and bg.ui.card is not None:
                            return "Answer the current card first."
                        if m[1] == "pause":
                            bg.control.pause("Paused by you")
                            return f"Pausing task {number} at the next safe step."
                        bg.control.resume()
                        return f"Resuming task {number}."
            return "No matching task is running."
        if m := re.fullmatch(r"(?:orchestrator|research) results page (one|two|three|[0-9]{1,3})", key):
            number = {"one": 1, "two": 2, "three": 3}.get(m[1]) or int(m[1])
            pages = self.last_pages
            return pages[number - 1] if 1 <= number <= len(pages) else "No such research page."
        if key in ("orchestrator status", "swarm status", "stop orchestrator", "cancel orchestrator", "orchestrator results",
                   "task results"):
            if key in ("orchestrator results", "task results"):
                return self.last_report or "No research report yet."
            team = self._team()
            if key in ("stop orchestrator", "cancel orchestrator"):
                if team:
                    team.stop()
                return "Stopping research." if team else "No research is running."
            if team:
                return team.status()
            if key == "orchestrator status":
                return "No research is running."
        if key in ("orchestrate", "orchestrator"):
            return self.team_problem(mode) or "Say “orchestrate” and a web research goal. I can compare up to three sources."
        if key.startswith(("orchestrate ", "orchestrate:", "orchestrate,")):
            self._draft = None
            goal = text[len("orchestrate"):].lstrip(" ,:")
            return self.start_team(Job(goal), mode) or "Starting research. Say “swarm status” or “stop swarm”."
        if _SWARM.fullmatch(text) or key == "swarm status":
            active = self._swarm_status()
            if active:
                return "\n".join(active)
            if text.casefold() == "swarm status":
                return ("Waiting for the next swarm task." if self._draft else
                        self.web_problem(True, mode) or "Swarm is off. Say “Swarm” to get started.")
            self._draft = None
            if why := self.web_problem(True, mode):
                return "Swarm runs two web tasks in separate tabs. " + why
            self._draft = time.monotonic() + 90, ""
            return _GUIDE
        if m := re.fullmatch(r"swarm(?: mode)?(?:[:,] *| +)(.+)", text, re.I):
            if not m[1].lower().startswith("of "):
                return self._swarm(m[1], mode)
        if self._draft:
            if _FIRST.fullmatch(text):
                return self._swarm(text, mode)
            if second := _SECOND.fullmatch(text):
                if not self._draft[1]:
                    return "Please give me the first task first."
                return self._swarm(self._draft[1] + " | " + second[1], mode)
            if text.casefold() in ("stop", "cancel", "cancel swarm", "stop swarm"):
                self._draft = None
                if self.session.running and text.casefold() in ("stop", "cancel"):
                    return None  # the foreground task must still receive its stop
                return "Swarm setup cancelled. No tasks started."
            self._draft = None  # unrelated requests never become a task in the pair
        if re.fullmatch(r"(?:parallel tasks?|parallel mode)", text, re.I):
            return self.web_problem(False, mode) or (
                "Say “in the background” followed by a web task. You can give me a desktop task while it runs.")
        if m := re.fullmatch(r"(?:stop|cancel) (?:swarm|(?:swarm )?task (one|two|three|four|five|[1-5]))", text, re.I):
            number = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}.get((m[1] or "").lower(), m[1])
            if team := self._team():
                if not team.stop(int(number or 0)):
                    return "No matching research task is running."
                return f"Stopping task {number}" if number else "Stopping these tasks." if hasattr(team, "parts") else "Stopping research."
            stopped = []
            for bg in self._lanes():
                with bg._lock:
                    job = bg.current or next(iter(bg.queue), None)
                    if job and job.lane and (not number or job.lane == int(number)):
                        bg.stop_current(job)
                        bg.drop(lambda j: j is job)
                        stopped.append(str(job.lane))
            return "Stopping task " + " and ".join(stopped) if stopped else "No matching swarm task is running."
        return None

    def handle(self, text: str, mode: str | None = None) -> str | None:
        """ "In the background, …" and questions about it. The reply for you, or None if this is something else."""
        if _STOP.match(text):
            n = sum(len(bg.queue) + bg.running for bg in self._lanes())
            self.stop()
            return "Stopped the background work." if n else "Nothing is running in the background."
        if _WHAT.match(text):
            if active := self._swarm_status():
                return "\n".join(active)
            if self.current is None:
                return "Nothing is running in the background."
            more = f" ({len(self.queue)} more waiting)" if self.queue else ""
            return f"In the background: {self.current.text}{more}. {self.doing}".strip()
        job = self.job(text)
        if job is None:
            return None
        if (mode or self.session.cfg.mode) != "act":
            return "Switch to act mode on the computer."
        if job.window and not job.window_pid:
            return "The window is no longer available."
        if job.window:
            with self._lock:
                if self.session.cfg.browser.get("parallel_windows"):
                    return self._window_queue(job)
                if self.second and self.second._thread is not None:
                    return "Wait for task two to finish before starting another window task."
        return self.submit(job)

    def job(self, text: str) -> Job | None:
        """The background job these words ask for, if they do."""
        on = workers.wanted(text, self.session.cfg)
        if on is not None:
            return Job(on[1], where=on[0])
        task = wanted(text)
        if task is None:
            return None
        there = native.wanted(task)
        if there:
            return Job(there[2], where=there[1], window=there[0], window_pid=native._pid(there[0]))
        return Job(task)

    def refuse(self, job: Job) -> str:
        """Why this one can't be taken on now ("" = it can)."""
        if len(self.queue) >= MAX_WAITING:
            return "There is already a lot waiting in the background."
        return "" if job.where else self.why_not()

    def start_external_phone(self, who: str, text: str, epoch: int, finished: Callable) -> Job | None:
        s = self.session
        with s._lock, self._lock:
            if (s._cancel_epoch != epoch or s.cfg.mode != "act" or not s.free() or not s.together
                    or not s.together.peers.connected(who) or any(b._thread or b.queue for b in self._lanes())):
                return None
            job = Job(text, where=s.together.peers.phones[who], phone=who, external=True, on_end=finished)
            self._enqueue(job)
            return job

    def why_external(self) -> str:
        """Why a connected program can't have a web task done beside the screen. "" = it can."""
        return self.web_problem(False)

    def lane_external(self) -> Background | None:
        """A worker that is free for one now: the first, and a second where you allow two and this computer takes them."""
        with self._lock:
            lanes = self._lanes()
            if self._team() or any(j and (j.phone or j.isolated or j.where) for b in lanes for j in (b.current, *b.queue)):
                return None
            busy = [b for b in lanes if b._thread is not None]
            if not busy:
                return self
            if len(busy) == 1 and not self.web_problem(True, check_busy=False):
                return self._second_lane() if busy[0] is self else self
            return None

    def start_external_tab(self, text: str, epoch: int, finished: Callable, routine: bool = False) -> Job | None:
        """A connected program's web task, in a tab of its own. It has that tab and nothing else of yours."""
        s = self.session
        with s._lock, self._lock:
            lane = self.lane_external()
            if s._cancel_epoch != epoch or self.why_external() or lane is None:
                return None
            job = Job(text, external=True, browser_only=True, routine=routine, lane=1 if lane is self else 2, on_end=finished)
            lane._enqueue(job)
            return job

    def submit(self, job: Job) -> str:
        why = self.refuse(job)
        if why:
            return why
        return self._enqueue(job)

    def _enqueue(self, job: Job) -> str:
        with self._lock:
            self.queue.append(job)
            waiting = len(self.queue) + self.running
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="jester-background", daemon=True)
                self._thread.start()
            else:
                self._persist()
        where = f"in {job.where}" if job.window else f"on {job.where}" if job.where else "in the background"
        return f"Working on it {where}: {job.text}" if waiting == 1 else f"Next {where}: {job.text}"

    def stop(self) -> None:
        with self._lock:
            self._draft = None
            if self.second:
                self.second.stop()
            if self.current and self.current.team:
                self.current.team.stop()
            dropped, self.queue = self.queue, []
            if self.control is not None:
                self.control.stop()
        for job in dropped:
            if job.on_end is not None:
                job.on_end(None, False)

    def drop(self, which: Callable[[Job], bool]) -> int:
        """Take jobs that haven't begun out of the line."""
        with self._lock:
            gone = [j for j in self.queue if which(j)]
            self.queue = [j for j in self.queue if j not in gone]
        for job in gone:
            if job.on_end is not None:
                job.on_end(None, False)
        return len(gone)

    def stop_current(self, job: Job) -> None:
        with self._lock:
            if self.current is job and self.control is not None:
                if job.team:
                    job.team.stop()
                self.control.stop()

    def click(self, name: str, auto: bool = False) -> bool:
        """A click on the pill. True if it was for the background task's card."""
        if (team := self._team()) and any(c.click(name, auto) for c in team.children):
            return True
        if self.second and self.second.click(name, auto):
            return True
        ui = self.ui
        if ui is None or ui.card is None or self.session.running:
            return False
        if (job := self.current) and job.lane and not ui.on_screen:
            return False
        ui.click(name, auto)
        return True

    @property
    def asking(self) -> bool:
        """Its question is what the pill shows: what you type or say next is the answer."""
        if (team := self._team()) and any(c.asking for c in team.children):
            return True
        if self.second and self.second.asking:
            return True
        ui = self.ui
        return ui is not None and ui.card is not None and bool(ui.card.get("ask")) and ui.on_screen

    def answer(self, text: str) -> None:
        if team := self._team():
            for child in team.children:
                if child.asking:
                    return child.answer(text)
        if self.second and self.second.asking:
            self.second.answer(text)
        elif self.ui is not None:
            self.ui.answers.put(("answer", text))

    # ---------------------------------------------------------------- the worker thread

    def _persist(self) -> None:
        if self.store is not None:
            self.store.save_queue([(j.text, None) for j in self.queue if not j.external])

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self.queue:
                    self._thread = None
                    return
                job = self.current = self.queue.pop(0)
                control = self.control = AgentControl()
                waiting: list[tuple[str, str | None]] = [(j.text, None) for j in self.queue]
            approved: list[str] = []
            res = None
            self.step = 0
            self.doing = "Starting…"
            self.session.tasks_changed()
            if self.store is not None and not job.external:
                self.store.begin(job.text, None, waiting)
            try:
                if job.isolated and (self.session.cfg.mode != "act" or not self.session.cfg.browser.get("parallel_windows")):
                    raise DeviceLost("Window tasks were turned off. Start the task again if you still want it.")
                if job.team:
                    res = job.team.run(self, job, control)
                    if res.status != "stopped" and job.remote is None:
                        self.last_pages = job.team.pages if res.status in ("done", "failed") else ()
                        self.last_listings = job.team.listings if res.status in ("done", "failed") else None
                        self.last_report = res.summary
                else:
                    res = self._one(job, control, approved)
            except DeviceLost as e:
                res = None if control.stopped else TaskResult("", "error", str(e), False, 0, UsageTracker())
            except Exception as e:  # noqa: BLE001 - told below; the next one still runs
                log.exception("background task crashed")
                res = None if control.stopped else TaskResult("", "error", str(e)[:300], False, 0, UsageTracker())
            finally:
                if self.store is not None and not job.external:
                    self.store.end()
                with self._lock:
                    self.current, self.control, self.ui, self.active_usage = None, None, None, None
                    self.doing = ""
                self.session.tasks_changed()
            if not (job.external or job.phone or self.transient):         # the phone keeps its own
                self.session.keep_history(job.text, res)
            try:
                if job.on_end is not None:
                    job.on_end(res, bool(approved))
                else:
                    self.session.background_ended(job, res)
            except Exception:
                log.exception("after a background task")

    def _tab(self, _job: Job) -> tuple[Any, ToolBox | None]:
        kit = self.session.kit
        assert kit is not None
        if _job.files_only:
            return FilesDevice(), kit.worker_box(files=True)
        dev = BackgroundDevice(kit.browser)
        if _job.lane or _job.browser_only:
            # Independent browser tabs only: no file writes or shared MCP connections.
            from jester_core.tools.browser import own_tab_tools
            return dev, ToolBox(own_tab_tools(dev.ask, self.session.cfg.safety.get("blocked_apps"),
                                              read_hosts=self.sources if self.transient else None, on_read=self.on_read))
        return dev, kit.background_box(dev.ask)

    def _worker(self, job: Job, control: AgentControl) -> tuple[Any, ToolBox | None]:
        """Another screen. Your files are only offered to one on this computer; no browser tab, it has its own."""
        kit = self.session.kit
        if job.window:
            device = native.WindowDevice(job.window, job.where, int(self.session.cfg.observation.get("max_elements", 150)))
            if not device.pid or (job.window_pid and device.pid != job.window_pid):
                raise DeviceLost("The original window closed or changed owner.")
            return device, None if job.isolated or kit is None else kit.worker_box(files=True)
        self.doing = f"Connecting to {job.where}…"
        command = workers.available(self.session.cfg).get(job.where)
        if command is None:
            raise DeviceLost(f"there is no worker called {job.where} any more")
        dev = workers.WorkerDevice(job.where, command, control.stop)
        return dev, None if kit is None else kit.worker_box(files=job.where == workers.VIRTUAL)

    def _wait_for_capacity(self, control: AgentControl, deadline: float) -> None:
        """The second lane yields before reading the next screen, never with a pending approval."""
        first = self.session.background
        if first is self:
            return
        previous = self.doing
        waiting = False
        try:
            while not control.stopped and not control.paused:
                with first._lock:
                    other, ui = first.control, first.ui
                    starting = not first.current and bool(first.queue) and first._thread is not None
                if not starting and (not first.current or not other or other.stopped or other.paused
                                     or (ui and ui.card is not None)):
                    return
                policy = self.session.cfg.browser.get("capacity", "auto")
                reason = self.admission.check(policy, active=True)
                if not reason:
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise DeviceLost("Task time limit reached while waiting for resources.")
                self.doing = "Waiting for resources. " + reason
                waiting = True
                control.stop_event.wait(min(0.25, remaining))
        finally:
            if waiting:
                self.doing = previous

    def _one(self, job: Job, control: AgentControl, approved: list[str], *, research: Router | None = None) -> TaskResult:
        s = self.session
        if job.phone:
            ui = self.ui = BackgroundInteraction(self, control, None)
            ui.place = f"On {job.where}"
            if s.together is None:
                raise DeviceLost("your phone isn't connected any more")
            return s.together.run(job, control, ui)
        device, box = self._worker(job, control) if job.where else self._tab(job)
        if isinstance(device, BackgroundDevice):
            device.cancel = control.stop_event
            if research and not job.crew:
                device.research_only = True
        ui = self.ui = BackgroundInteraction(self, control, device)
        if job.lane:
            ui.place = f"In {job.where}" if job.window else f"In task {job.lane}" if job.crew else f"In browser task {job.lane}"
        ui.remote = job.remote or (s.together.ask_away(job.text) if s.together is not None and not job.external else None)
        cfg = research.cfg if research else s.cfg
        if job.external:        # as on the screen: none of your saved facts or shortcuts, and nothing of it is kept
            cfg = replace(cfg, memory={"enabled": False}, skills={"enabled": False}, log={**cfg.log, "enabled": False, "screenshots": False})
        agent = Agent(cfg, device, ui, research or s.router, control=control,
                      settle_s=float(s.cfg.planner.get("settle_s", 0.35)))
        self.active_usage = agent.usage
        agent.tools, agent.routine, agent.card_s = box, job.routine, CARD_S if job.external else 0.0
        if research:
            agent.before_step = self.before_step
            agent.research_url = job.source
        elif job.lane == 2:
            deadline = time.monotonic() + float(s.cfg.limits.get("max_minutes", 15)) * 60
            agent.before_step = lambda: self._wait_for_capacity(control, deadline)
        agent.given = list(job.results)

        def checkpoint(step: int, text: str, approved_as: str) -> None:
            self.step = step
            if approved_as:
                approved.append(approved_as)
            if self.store is not None:
                self.store.checkpoint(step, text, approved_as)

        agent.on_cursor = ui.moved
        agent.on_checkpoint = checkpoint
        agent.on_intent = self.store.intent if self.store is not None else None
        agent.on_kept = self.store.keep if self.store is not None else None
        try:
            res = agent.run(job.text, mode="act")
            if isinstance(device, BackgroundDevice):
                self._tidy(device, res)
            return res
        finally:
            if box is not None:
                box.release()
            if s.router is None and research is None:
                agent.router.close()
            if not isinstance(device, BackgroundDevice):
                device.close()

    def _tidy(self, dev: BackgroundDevice, res: TaskResult) -> None:
        """A tab that was only read is closed. One where something was filled in or clicked stays for you to see."""
        if dev.tab is None:
            return
        if not dev.acted and (res.success or res.status == "stopped"):
            dev.close()
            return
        keep = max(0, int(self.session.cfg.browser.get("keep_tabs", KEEP_TABS)))
        with self._tabs_lock:
            self._tabs.append(dev)
            old = self._tabs[:max(0, len(self._tabs) - keep)]
            del self._tabs[:len(old)]
        for tab in old:
            tab.close()
