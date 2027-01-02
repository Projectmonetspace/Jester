"""The agent loop: observe → plan a batch → (ground) → gate → act → check, until done, stopped or out of budget.

Speed rules:
  * Act straight from the accessibility tree whenever it has the target; a screenshot goes to the planner only
    when the element list is not enough (no tree, a failed step, the user took over, or the planner asks to look).
  * The planner may return several actions per turn. Each one runs as soon as it is parsed from the stream.
    Before each one, the first included, the screen is re-read locally (no model call): a target that moved is
    followed, and if it is gone or something else, nothing is done and the planner looks again. The same after
    every approval, and after waiting for you to stop speaking or to let go of the mouse.
  * A vision grounder is called only for {"describe": ...} targets the tree has no element for.

Platform code supplies a Device (screen + input) and an Interaction (HUD, approvals, questions). The loop
itself has no GUI and no OS code, so it runs the same on desktop, over ADB, and in tests (sim.SimDevice).
"""

from __future__ import annotations

import contextlib
import json
import logging
import queue
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Protocol

from . import apps, chooser, clauses, closing, direct, fastpath, kept, privacy, prompts, search, skills, slots, spec, taskstore, tools, voice
from .config import Config, ModelInfo, limit
from .datatypes import ActionResult, DeviceLost, Element, Observation
from .grounding.batch import TERMINAL, Batch, BatchStreamParser, parse_batch
from .grounding import som
from .grounding.coords import to_pixels
from .grounding.grounder import grounder_prompt, parse_point
from .grounding.parse import ParseError, normalise, parse_action
from .budget import BudgetExceeded
from .log import StepLogger, new_task_id
from .memory import Memory
from .observe import again
from .observe.again import rematch
from .observe.frames import FrameGate, encode, hamming, small_change
from .providers.base import Image, Message, ProviderError, Response
from .providers.router import AllProvidersFailed, Cancelled, Overtaken, Router
from .safety import injection
from .safety.gate import GateDecision, RiskGate, says_nothing, target_element
from .safety.limits import Limits
from .skills import Skills
from .stats import TIMING_KEYS, Moments
from .tools.browser import ask_open, carries_much, check_url
from .usage import UsageTracker

log = logging.getLogger("jester.loop")

Point = tuple[int, int]
PILL_CHARS = 40          # what the pill shows of an approval; a longer one is shown whole on the card under it


# --------------------------------------------------------------------------- interfaces

class Device(Protocol):
    platform: str

    def observe(self) -> Observation:
        """Current screen: size, accessibility elements (ids assigned by the device) and a PIL image."""

    def perform(self, action: dict[str, Any], points: dict[str, Point]) -> ActionResult:
        """Run one normalised action. points holds screen pixels for "target", "from" and "to" when present.

        type with an empty text and submit: press Enter where the keyboard is. action["breaks"] says how line breaks
        in a text must be typed: "shift" (Shift+Enter) or "text" (without any key, or not at all)."""

    # Optional: make_ready(action) -> bool: wait until it may use the mouse and keyboard; True if it had to wait.

    # Optional: app_names() -> the installed apps, and app_name(obs.app) -> what the app in front is called (None: can't tell).
    # With them, "open Play Store and search X" needs no model.

    # Optional: line_breaks(action) -> "enter", "shift" or "text": how the device can type a line break here
    # (see RiskGate.evaluate). Without it, a line break counts as a plain Enter.


class Interaction(Protocol):
    def hud(self, state: dict[str, Any]) -> None: ...

    def approve(self, prompt: str, category: str, timeout_s: float, control: "AgentControl") -> bool:
        """Physical confirmation only (click/tap on the HUD or a key). Default on timeout: False."""

    def handoff(self, prompt: str, control: "AgentControl") -> bool:
        """The user does a step themselves (credentials, takeover). True = resume, False = stop."""

    def ask(self, question: str, control: "AgentControl") -> str | None:
        """Ask the user a question. None = no answer (stop)."""

    def point(self, point: Point, label: str, shape: str, control: "AgentControl") -> bool:
        """Show the user where to act (point mode). Returns when they continue; False = stop."""


class NullInteraction:
    """Headless default: denies approvals, stops on handoffs and questions. Safe for scripts and tests."""

    def __init__(self) -> None:
        self.states: list[dict[str, Any]] = []

    def hud(self, state: dict[str, Any]) -> None:
        self.states.append(state)

    def approve(self, prompt: str, category: str, timeout_s: float, control: "AgentControl") -> bool:
        return False

    def handoff(self, prompt: str, control: "AgentControl") -> bool:
        return False

    def ask(self, question: str, control: "AgentControl") -> str | None:
        return None

    def point(self, point: Point, label: str, shape: str, control: "AgentControl") -> bool:
        return True


class _Disturbed:
    """What a model call looks at to know that its answer is no longer wanted."""

    def __init__(self, control: "AgentControl") -> None:
        self.is_set = lambda: control.disturbed


class AgentControl:
    """Thread-safe controls the UI uses while a task runs: stop, pause/resume, steering notes."""

    def __init__(self) -> None:
        self.stop_event = threading.Event()
        self._paused = threading.Event()
        self.pause_reason = ""
        self._steering: queue.Queue[str] = queue.Queue()
        self._hold_until = 0.0
        self.disturbed_event = _Disturbed(self)
        self.on_pause: Callable[[bool], None] | None = None      # one that stands for several tasks: they pause and go on with it

    def stop(self) -> None:
        self.stop_event.set()
        self._paused.clear()

    def pause(self, reason: str = "Paused") -> None:
        self.pause_reason = reason
        was = self._paused.is_set()
        self._paused.set()
        if self.on_pause is not None and not was:
            self.on_pause(True)

    def user_activity(self) -> None:
        """Called by the device when the user moves the mouse / touches the screen: the agent yields at once."""
        self.pause("You took over")

    def resume(self) -> None:
        was = self._paused.is_set()
        self._paused.clear()
        if self.on_pause is not None and was:
            self.on_pause(False)

    def hold(self, seconds: float) -> None:
        """You started talking: don't take the next action for up to `seconds` (or until release())."""
        self._hold_until = max(self._hold_until, time.monotonic() + seconds)

    def release(self) -> None:
        self._hold_until = 0.0

    @property
    def held(self) -> bool:
        return time.monotonic() < self._hold_until

    def wait_hold(self) -> None:
        """Block while held. Returns at once when not held, on release() or on stop()."""
        while self.held and not self.stop_event.is_set():
            self.stop_event.wait(0.05)

    @property
    def stopped(self) -> bool:
        return self.stop_event.is_set()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def steer(self, note: str) -> None:
        if note.strip():
            self._steering.put(note.strip())

    @property
    def disturbed(self) -> bool:
        """You pressed Stop or said something: what is being waited for is out of date."""
        return self.stopped or not self._steering.empty()

    def take_steering(self) -> list[str]:
        out = []
        while True:
            try:
                out.append(self._steering.get_nowait())
            except queue.Empty:
                return out

    def sleep(self, seconds: float) -> bool:
        """Interruptible sleep. False if stopped."""
        return not self.stop_event.wait(seconds)


def _password_rects(obs: Observation) -> list[tuple[float, float, float, float]]:
    """Password fields in image pixels, to black out of saved screenshots."""
    img = obs.image
    if img is None or not obs.width:
        return []
    k = img.width / obs.width
    return [(x * k, y * k, w * k, h * k) for e in obs.elements if getattr(e, "password", False)
            for x, y, w, h in [e.bounds]]


@dataclass
class TaskResult:
    task_id: str
    status: str  # done | failed | stopped | cancelled | limit | error
    summary: str
    success: bool
    steps: int
    usage: UsageTracker
    log_dir: str = ""
    history: list[prompts.Step] = field(default_factory=list)
    timings: list[dict[str, float]] = field(default_factory=list)  # one per action step, see stats.py
    chooser_steps: int = 0   # steps whose click a decision model picked (the rest were the planner's)
    verified: bool | None = None  # see _Finish.verified: Jester's own check of "done", not the model's word
    evidence: str = ""       # what the screen showed for it, when verified is True
    models: list[str] = field(default_factory=list)   # what really ran: a line per model, from the replies
    moments: Moments = field(default_factory=Moments)  # from your last word to the first action
    took_ms: float = 0.0
    silences: int = 0        # how often a model didn't answer at all
    kept: dict[str, str] = field(default_factory=dict)   # the exact values it kept (kept.py), for a task that needs its result
    plain: bool = False      # the summary has nothing in it but what was asked and what Jester worked out: nothing read from your screen or files
    spans: dict[str, float] = field(default_factory=dict)       # seconds: start (a program until it can be used), input, verify; of work without a model
    cards: list[tuple[str, float]] = field(default_factory=list)        # every question on the way: its category, how many seconds it was open
    places: frozenset[str] = frozenset()        # the programs, window titles and tools it saw or used. Only for deciding what you review; never written down
    seen: Any = None         # the screen as the last step of a program's own work left it. In memory only

    def where_the_time_went(self) -> str:
        """For the log, when somebody says it was slow. No names and no words in it."""
        def total(*keys: str) -> str:
            return f"{sum(t.get(k, 0.0) for t in self.timings for k in keys) / 1000:.1f} s"
        since = ", ".join(f"{k} {v / 1000:.1f}" for k, v in self.moments.ms().items())
        return (f"Task {self.status} after {self.took_ms / 1000:.1f} s: {total('model_ms', 'ground_ms')} waiting for models, "
                f"{total('capture_ms')} reading the screen, {total('action_ms')} acting, {self.steps} step{'' if self.steps == 1 else 's'}"
                + (f", {self.silences}x no answer from a model" if self.silences else "") + (f" (s: {since})" if since else ""))


# --------------------------------------------------------------------------- helpers

class _Letters(dict[int, str]):
    """For str.translate: letters, digits, _ and ' stay, everything else is a space. Worked out once for each character."""

    def __missing__(self, code: int) -> str:
        c = chr(code)
        # combining marks count as letters: without them every Hindi vowel sign is lost
        out = self[code] = "'" if c in "’‘" else c if c.isalnum() or c in "_'" or unicodedata.category(c)[0] == "M" else " "
        return out


_LETTERS = _Letters()


def _fold(text: str) -> str:
    """Lower-case, quotes unified, punctuation and spacing collapsed: for matching evidence against the screen."""
    return " ".join(text.lower().translate(_LETTERS).split())


_LISTED = re.compile(r'^(?:\[\d+\] ?)?([a-z_]+) "(.+)"(?: \([^()"]*\))?(?: at \d+%,\d+%)?$')      # a line of the screen's list (som.py)
_PATH = re.compile(r"""(?:~|\b[A-Za-z]:|(?<![\w.]))[/\\][^"“”*?<>|:]*\.\w{1,5}(?!\w)""")  # a file's, as in a title
_FOLDER = re.compile(r"\b(?:(Documents|Desktop|Downloads|Pictures|Music|Videos)\b|([\w-]+) folder\b)", re.I)


def _wrong_folder(task: str, title: str) -> str:
    """The path in the window title, if the task names its file and a folder that the path isn't in; else ""."""
    m = _PATH.search(title)
    folders = {(a or b).lower() for a, b in _FOLDER.findall(task)} - {"a", "the", "my", "this", "that", "same", "new", "home"}
    if m is None or not folders:
        return ""
    *path, name = re.split(r"[/\\]", m.group(0).lower())
    return m.group(0) if name in task.lower() and not folders & set(path) else ""


def _sig(obs: Observation) -> tuple:
    # selected: picking a row or tab is a real change even when its highlight is too faint for the image hash
    return tuple((e.role, e.label(), e.value, e.focused, e.checked, e.selected, tuple(round(b) for b in e.bounds))
                 for e in obs.elements)


def _changed(before: Observation, after: Observation, threshold: int) -> bool:
    if before.frame_hash and after.frame_hash and hamming(before.frame_hash, after.frame_hash) > threshold:
        return True
    if _sig(before) != _sig(after) or before.app != after.app:
        return True
    # A file moved in a window that doesn't tell what's in it: too small for the hash, but it did happen.
    return before.image is not None and after.image is not None and small_change(before.image, after.image)


ZOOM_MIN_SHRINK = 2.0  # auto zoom when the screenshot was sent at half size or less
CHOOSER_S = 2.5        # a decision model answers in half a second; the planner can do its step too
ZOOM_FACTOR = 2.5      # the crop is this many times smaller than the screen in each direction


def zoom_box(size: tuple[int, int], pt: tuple[float, float], max_edge: int) -> tuple[int, int, int, int] | None:
    """Crop (x0, y0, x1, y1) around pt (fractions), ZOOM_FACTOR times smaller than the screen but at least
    400 px a side and at most max_edge on its long side, kept inside the screen. None if the screen is too
    small for a crop to show more detail."""
    w, h = size
    cw = min(w, max(400, round(w / ZOOM_FACTOR)))
    ch = min(h, max(400, round(h / ZOOM_FACTOR)))
    long_side = max(cw, ch)
    if long_side > max_edge:
        cw, ch = round(cw * max_edge / long_side), round(ch * max_edge / long_side)
    if cw >= w and ch >= h:
        return None
    x0 = min(max(0, round(pt[0] * w - cw / 2)), w - cw)
    y0 = min(max(0, round(pt[1] * h - ch / 2)), h - ch)
    return x0, y0, x0 + cw, y0 + ch


def resolve(target: dict[str, Any], obs: Observation) -> Point:
    if "element" in target:
        el = obs.element(int(target["element"]))
        if el is None:
            raise LookupError(f"there is no element [{target['element']}] on screen")
        if not el.enabled:
            log.debug("element %s is disabled", el.id)
        cx, cy = el.center
        return int(round(cx)), int(round(cy))
    if "describe" in target:
        raise LookupError("a described target must be grounded first")
    return to_pixels(float(target["x"]), float(target["y"]), (obs.width, obs.height))


def _actionable(obs: Observation) -> int:
    return sum(1 for e in obs.elements if e.clickable or e.editable)


def _status_text(action: dict[str, Any]) -> str:
    reason = (action.get("reason") or "").strip()
    if reason:
        return reason[:60]
    if action["action"] == "tool":
        source, _, what = action["name"].partition(".")
        return f"{source.capitalize()}: {what.replace('_', ' ').replace('-', ' ')}"[:60]
    return action["action"].replace("_", " ").capitalize()


@dataclass
class _State:
    """Everything that carries over between turns of one task."""

    logger: StepLogger
    limits: Limits
    mode: str
    history: list[prompts.Step] = field(default_factory=list)
    plan: str = ""
    thoughts: list[str] = field(default_factory=list)  # of the last turns: what it read on screens that are gone
    kept: dict[str, str] = field(default_factory=dict)  # exact values for the rest of the task (kept.py)
    steering: list[str] = field(default_factory=list)
    failures: int = 0
    step: int = 0
    turn: int = 0
    prev_obs: Observation | None = None
    harmless: privacy.Harmless = field(default_factory=privacy.Harmless)
    pending_verify: tuple[int, dict[str, Any], float] | None = None  # (step, action, time acted)
    no_change: tuple[int, prompts.Step, Observation] | None = None  # the last action, if nothing was seen to happen yet
    grounded: set[str] = field(default_factory=set)  # descriptions already grounded in this task
    force_image: bool = False
    saw_image: bool = False                                   # the model's last reply was given with a screenshot
    looked: set[Any] = field(default_factory=set)             # buttons without a name it was told to look at first
    look: bool = False
    last_sent_sig: tuple | None = None
    last_image_size: tuple[int, int] | None = None
    chooser_streak: int = 0                  # clicks the decision model chose in a row
    chooser_last: tuple | None = None        # (role, label) of its last pick
    chooser_steps: int = 0
    results: tools.Results = field(default_factory=tools.Results)  # what tools returned
    verify_retries: int = 0                  # times "done" was sent back because the screen didn't show it
    done_ok: list[tuple[str, str, bool]] = field(default_factory=list)  # approved and done: (category, card, sure it worked)
    ok_step: int = -1        # the step the last of them was
    closed: list[tuple[str, int]] = field(default_factory=list)  # tabs and windows closed so far: ("tab" or "window", step)
    start_text: str | None = None            # the words that were on the screen before anything was done
    before: tuple[str, str] | None = None        # what the screen said before the last step that does something (see _said_there)
    before_weighty: tuple[str, str] | None = None  # the same, before the last one you approved
    low: str = ""                                # what is almost used up: steps, money or time (Limits.nearly)
    low_told: bool = False                       # the planner has been told
    misread: bool = False                    # what was typed isn't what the box shows
    waits: int = 0                           # times in a row no model answered
    moved: int = 0                           # times in a row a step wasn't done because its target had moved or gone
    misplaced: str = ""                      # the file, where it was first saved: not in the folder of the task


@dataclass(frozen=True)
class Begun:
    """An app that was opened while you were still speaking, and what is left of the task (clauses.rest)."""

    app: str
    rest: str
    changed: bool = False     # you thought better of it
    undone: bool = False      # ... and the app is gone again. If not, it stays open, and that is said


@dataclass
class _Finish:
    status: str
    summary: str
    success: bool
    verified: bool | None = None  # True: the screen shows the claimed result; False: it doesn't; None: not checked
    evidence: str = ""
    plain: bool = False           # see TaskResult.plain


SHOWS_S = 0.5        # how long the screen is watched for what a program's last step does
FIELD_S = 1.5        # how long text waits for a field that has the keyboard. Some programs never say that they have one
_DOES = {"click", "tap", "long_press", "double_tap", "type", "hotkey", "drag", "open_app"}      # not: scrolling, going back, waiting


def _said_there(obs: Observation) -> tuple[str, str]:
    """(everything the screen says, what stands in its text boxes), folded. A box is where Jester types: words in it show
    that they were typed, not that they were sent."""
    plain, boxes = [obs.window_title, obs.app], []
    for e in obs.elements:
        plain += [e.name, e.description]
        (boxes if e.editable else plain).append(e.value)
    return tuple(_fold(" \n ".join(t for t in texts if t)) for texts in (plain, boxes))  # type: ignore[return-value]


def _new_since(evidence: str, before: tuple[str, str] | None, now: tuple[str, str]) -> bool:
    """It is said now and wasn't before, or it is there more often (a second "Sent")."""
    e = _fold(evidence)
    if before is None:
        return True
    return f" {now[0]} ".count(e) > f" {before[0]} ".count(e)


DIDNT = ("failed", "blocked", "invalid", "not ")      # how the outcome of a step that didn't happen begins
UNSURE = ". It may still have gone through: look before you try again"
NOTHING = "no visible change"
ONCE = (". It was approved and done, so it may have worked: don't do it again unless the screen shows that it failed. "
        "If you can't tell, finish and say so")
CLOSED = "ok. If that {0} is gone from the list, it is closed, and what is in front now is another one"
KEPT_OPEN = ("kept open: the user's words ask for no more than what was closed already, and this is another {0}. Leave it. If nothing "
             "else is left to do, finish with done")
AGAIN = ". Don't repeat a step that was approved and done, unless the screen shows that it failed"
_END = "end"        # stop the batch, plan again
_NEXT = "next"      # carry on with the batch
_PLAN = "plan"      # the chooser passes: let the planner take this turn
_LOOK = "look"      # the same, and with a screenshot: the last step seems to have failed


@dataclass
class _Question:
    """What the decision model is asked: the role that answers, the state, the questions and the elements behind the keys."""
    role: str
    state: Any
    questions: dict[str, Any]
    options: dict[str, Any]
    prepared: tuple[int, int, Image] | None = None  # JPEG for this sanitized observation only


def _short(lines: list[str]) -> list[str]:
    return [ln if len(ln) <= 200 else ln[:199] + "…" for ln in lines[:8]]


# --------------------------------------------------------------------------- the agent

def warm(cfg: Config) -> None:
    """What the first task would otherwise wait for: the rules read, checked and compiled once for this program. It looks at no
    screen and asks nobody."""
    spec.validate("action", {"action": "wait", "ms": 100})
    gate = RiskGate(cfg.safety.get("extra_risk_words") or None, cfg.safety)
    ok = Element(1, "button", (0, 0, 9, 9), name="OK", clickable=True)
    gate.evaluate({"action": "click", "target": {"element": 1}}, Observation("desktop", 10, 10, [ok]))
    privacy.clean("nothing to hide")


class Agent:
    def __init__(self, cfg: Config, device: Device, interaction: Interaction | None = None,
                 router: Router | None = None, *, control: AgentControl | None = None,
                 clock: Callable[[], float] = time.monotonic, settle_s: float = 0.4) -> None:
        self.cfg = cfg
        self.device = device
        self.ui = interaction or NullInteraction()
        self.usage = router.usage if router else UsageTracker()
        self.router = router or Router(cfg, self.usage)
        self.router.budget.task_limited = True  # this router runs a task: the task's cost cap applies
        self.router.may_leave = self._may_leave
        # Called after every completed action with (step, what it did, approved category or ""), so a
        # TaskStore can checkpoint it; a crash then never repeats a finished step.
        self.before_step: Callable[[], None] | None = None  # optional worker scheduling point before a fresh observation
        self.on_cursor: Callable[[Point, int, int], None] | None = None
        self.on_checkpoint: Callable[[int, str, str], None] | None = None
        self.on_intent: Callable[[int, str, str], None] | None = None      # the same, before something you approved is done
        self.kept: dict[str, str] = {}               # exact values it had kept by then (kept.py)
        self.on_kept: Callable[[dict[str, str]], None] | None = None      # the list changed
        self.earlier: list[dict[str, Any]] = []      # what this task did before it was cut off (TaskStore's "done")
        self.model_waits = (2.0, 5.0, 10.0)          # how long to wait before asking again when no model answers
        self.control = control or AgentControl()
        self.clock = clock
        self.settle_s = settle_s
        self.gate = RiskGate(cfg.safety.get("extra_risk_words") or None, cfg.safety)
        # Facts you asked Jester to remember: information for the planner, never approvals or extra scope.
        self.memory: Memory | None = Memory() if cfg.memory.get("enabled", True) else None
        self._facts: list[str] = []
        self.skills: Skills | None = Skills() if cfg.skills.get("enabled", True) else None
        self._skill: dict[str, Any] | None = None
        self.said = ""   # your words for this task (a skill's name is swapped for the words it was saved with)
        self.tools: tools.ToolBox | None = None   # files, MCP connections, browser: whatever you turned on
        self.research_url = ""  # optional single user-specified source, browser research workers only
        self._tools: dict[str, tools.Tool] = {}   # the ones offered in this task
        self.given: list[tools.Result] = []       # information that came with the task (say, a new file's name)
        obs_cfg = cfg.observation
        self.frames = FrameGate(int(obs_cfg.get("change_threshold", 6)))
        self.platform = device.platform
        self.max_batch = max(1, int(cfg.planner.get("max_batch", 5)))
        self.chooser_conf = float(cfg.planner.get("chooser_confidence", 0.6))
        self.chooser_max_streak = max(1, int(cfg.planner.get("chooser_max_streak", 4)))
        self._hud_steps: list[dict[str, str]] = []
        self._task = ""
        self._model = ""
        self._warning = ""
        self._timing: dict[int, dict[str, float]] = {}
        self.moments: Moments | None = None   # set by the runner for what you said; begins here for what you typed
        self.begun: Begun | None = None       # set by the runner: the first part of the task is done already
        self.wishes = str(cfg.instructions.get("text") or "").strip()     # yours, for every task; the gate never reads them
        self.app_rules = [str(r) for r in cfg.instructions.get("apps") or []]
        self.own_prompts = cfg.prompts
        self.direct: direct.Direct | None = None      # exactly this is to be done (an external agent's request), whatever the words are
        self.agreed: frozenset[str] = frozenset()     # questions of tools that were already answered, word for word, before this began
        self.spans: dict[str, float] = {}             # of work without a model: seconds for starting a program, putting in, checking
        self.cards: list[tuple[str, float]] = []      # the questions you were asked while it ran: category, seconds
        self.places: set[str] = set()                 # where it looked
        self.card_s = 0.0                             # a card stays at least so long: another program asked, and you may be looking there
        self.routine = False                          # you gave a connected program full access: harmless form buttons need no card
        self.ask_closing = False                      # closing a window or tab is asked: nobody looked at this task before it began
        self.ask_act = ""                             # this question belongs to the first act, unless the gate has one of its own for it
        self.local_only = False                       # never ask a model: what can't be done without one has failed
        self.done_hide_ms = 3000   # 0: the "done" pill stays (the resident app moves on to its ready state)

    # ---------------------------------------------------------------- HUD

    def _hud(self, state: str, text: str = "", **extra: Any) -> None:
        doc: dict[str, Any] = {"state": state, "text": text[:200], "task": self.said,
                               "steps": self._hud_steps[-5:], "model": self._model[:80],
                               "tokens": self.usage.tokens, "cost_usd": round(self.usage.cost_usd, 6)}
        cap = limit(self.cfg.limits, "max_cost_usd")
        doc["cost_limit_usd"] = cap
        if self._warning:
            doc["warning"] = self._warning[:80]
        doc.update(extra)
        if "buttons" not in doc:
            doc["buttons"] = ["stop"] if state not in ("done", "error", "hidden") else []
        try:
            self.ui.hud(doc)
        except Exception:  # a broken HUD must never break the task
            log.exception("HUD update failed")

    def _hud_step(self, text: str, status: str) -> None:
        if self._hud_steps and self._hud_steps[-1]["status"] == "running":
            self._hud_steps[-1]["status"] = status if status != "running" else "done"
        if status == "running":
            self._hud_steps.append({"text": text[:60], "status": "running"})
        self._hud_steps = self._hud_steps[-5:]

    def _check_cost(self) -> None:
        warn = float(self.cfg.limits.get("cost_warn_usd") or 0)
        if warn and not self._warning and (spent := self.router.budget.spent(self.usage.cost_usd)) >= warn:
            cap = limit(self.cfg.limits, "max_cost_usd")
            self._warning = f"Cost ${spent:.3f}" + (f" of ${cap:.2f} limit" if cap else "")

    def _time(self, step: int, key: str, ms: float) -> None:
        t = self._timing.setdefault(step, {k: 0.0 for k in TIMING_KEYS})
        t[key] = round(t.get(key, 0.0) + ms, 1)

    # ---------------------------------------------------------------- run

    def run(self, task: str, *, mode: str | None = None, task_id: str | None = None,
            think: str | None = None) -> TaskResult:
        """think: "low" lets the planner reason briefly for this one (hard) task; None keeps the config (off)."""
        self.router.think = think if think in ("off", "low", "high") else None
        try:
            return self._run(task, mode=mode, task_id=task_id)
        finally:
            self.router.think = None

    def _run(self, task: str, *, mode: str | None, task_id: str | None) -> TaskResult:
        mode = mode or self.cfg.mode
        task_id = task_id or new_task_id()
        said, mark, note = task.partition(taskstore.MARK)
        # Resolve a literal local command before matching saved skills. A skill,
        # recovery note or previous task must never supply its target.
        window = getattr(self.device, "window_command", None)
        commands = None
        if window and mode == "act" and not (self.begun or mark or self.earlier or self.given):
            commands = window(task)
        self._skill = None
        if commands is None and self.skills is not None:
            try:
                said, self._skill = self.skills.resolve(said)  # a skill's name stands for the words you saved it with
            except Exception:
                log.warning("couldn't read skills", exc_info=True)
        begun, self.begun = self.begun, None
        task = (said if begun is None or self._skill else begun.rest) + mark + note   # what was done early isn't asked for again
        self.said = said
        self._task = task
        self._warning = ""
        try:
            self._facts = self.memory.recall(said) if self.memory and commands is None else []
        except Exception:  # memory is a help, never a reason to fail a task
            log.warning("couldn't read memory", exc_info=True)
            self._facts = []
        self._tools = {}
        self._timing, self.spans, self.cards, self.places = {}, {}, [], set()
        self._left: Observation | None = None
        moments, self.moments = self.moments or Moments(), None
        moments.mark("text")
        self._moments = moments
        lcfg = self.cfg.log
        logger = StepLogger(task_id, lcfg.get("dir") or None, bool(lcfg.get("screenshots", False)),
                            bool(lcfg.get("enabled", True)), float(lcfg.get("keep_days", 7) or 0))
        st = _State(logger, Limits.from_config(self.cfg.limits, self.clock), mode)
        for r in self.given:
            st.results.add(r)
        st.kept = kept.restore(self.kept)
        self.frames.reset()

        # Your words are the scope of what this task may do (a resumed task: the original words only, not the
        # recovery note, which names send/delete to forbid repeating them).
        # What an external agent named exactly has no words of yours in it: you are asked instead.
        self.gate.set_task(None if self.direct is not None else said)
        began = time.monotonic()
        logger.write(0, "task_start", message=task,
                     action={"mode": mode, "platform": self.platform, "profile": self.cfg.profile})
        self._hud("thinking", "Starting…")

        def finish(f: _Finish) -> TaskResult:
            self._hud_step("", "done" if f.success else "failed")
            for s, t in sorted(self._timing.items()):
                logger.write(s, "verify", timing=t, message="timing")
            rows = slots.ran(self.usage, voice.take_uses())
            slots.keep_last(rows)
            models = slots.ran_lines(rows) or ["No model was needed for this one."]
            res = TaskResult(task_id, f.status, f.summary, f.success, st.step, self.usage, str(logger.dir) if logger.enabled else "", st.history,
                             [{"step": s, **t} for s, t in sorted(self._timing.items())], st.chooser_steps, f.verified, f.evidence, models, moments,
                             (time.monotonic() - began) * 1000, getattr(self.router, "silences", 0), dict(st.kept), f.plain, dict(self.spans), list(self.cards), frozenset(self.places), self._left)
            logger.write(st.step, "task_end", message=f.summary,
                         result={"ok": f.success, "verified": f.verified},
                         action={"status": f.status, "usage": self.usage.summary(), "models": models, "moments": moments.ms(),
                                 "time": res.where_the_time_went()})
            logger.close()
            if f.status == "done" and f.success and f.verified is False:
                f.summary = (f.summary + " " if f.summary else "") + "(Jester couldn't confirm this on the screen.)"
            if f.status == "done" and f.success:
                self._hud("done", f.summary or "Done", auto_hide_ms=self.done_hide_ms, models=_short(models),
                          **({"reply": f.summary[:600]} if f.summary else {}))
            elif f.status == "stopped":
                self._hud("hidden", "Stopped")
            else:
                self._hud("error", f.summary, buttons=["retry"], models=_short(models),
                          **({"reply": f.summary[:600]} if len(f.summary) > 40 else {}))
            res.summary = f.summary
            return res

        if begun is not None:
            st.step = 1
            st.history.append(prompts.Step({"action": "open_app", "name": begun.app}, "ok, done while the user was still speaking" + (
                ", and undone again because they changed their mind" if begun.undone else "")))
            self._hud_step(f"Opening {begun.app}", "running")
            logger.write(1, "action", action={"action": "open_app", "name": begun.app}, result={"ok": True}, message="begun while you were speaking")
            if not task.strip():
                return finish(_Finish("done", "You changed your mind, so I stopped there. " + (
                    f"{begun.app} is closed again" if begun.undone else f"{begun.app} stays open") if begun.changed
                                      else f"Opened {begun.app}", True))

        # A recognized request is terminal, even when a target is missing or already minimized.
        # Never ask a planner to launch an app in order to minimize it.
        if commands:
            self._model = getattr(self.device, "window_label", "Local window command")
            summaries = []
            batch = getattr(self.device, "window_batch", None)
            execute = batch() if batch and len(commands) > 1 else self.device.run_window_command
            for item in commands:
                if stop := self._between_steps(st):
                    return finish(stop)
                t0 = time.monotonic()
                self._moments.mark("act", t0)
                try:
                    result = execute(item, self.gate.blocked_apps, self.control)
                except Exception:
                    log.exception("window command failed")
                    result = ActionResult(False, "Could not complete the window command.")
                st.step += 1
                self._time(st.step, "action_ms", (time.monotonic() - t0) * 1000)
                logger.write(st.step, "action", message="local window command",
                             action={"action": item[0], "name": item[1]},
                             result={"ok": result.ok, "error": result.error, "already": result.data.get("already", False)})
                if self.control.stopped:
                    return finish(_Finish("stopped", "Stopped by you", False))
                summaries.append(result.data.get("summary") or result.error)
                if not result.ok:
                    return finish(_Finish("failed", " ".join(summaries), False, False))
            return finish(_Finish("done", " ".join(summaries), True, True, plain=True))

        # A sum, a web address, a file: whole requests with one meaning, done without a model. None: nothing was done that the model
        # would have to know about, or it is in the history, and it goes on from there.
        if not (mark or self._skill or self.given or self.earlier or self.control.disturbed):
            sure = self.direct or direct.match(task, begun.app if begun is not None and not begun.undone else "")
            if sure is not None and (sure.kind == "sum" or mode == "act"):
                try:
                    result = self._directly(st, sure)
                except DeviceLost as e:
                    result = _Finish("error", str(e)[:1].upper() + str(e)[1:], False)
                except Exception:
                    log.exception("local work failed")
                    result = None
                if result is not None:
                    return finish(result)
            if sure is not None and (self.direct is not None or self.local_only):
                # What failed is only ever said in Jester's own words, so there is nothing of yours in it.
                last = st.history[-1].outcome if st.history else "it can't be done that way here"
                return finish(_Finish("failed", f"Not done: {last.removeprefix('failed: ')}"[:300], False, plain=True))

        if (mode == "act" and self.platform == "desktop"
                and not (begun or mark or self._skill or self.given or self.earlier or self.control.disturbed)
                and (tab := fastpath.tab_name(task))):
            try:
                result = self._select_tab(st, tab)
            except Exception:
                log.exception("tab selection failed")
                result = _Finish("failed", "The active window could not be checked.", False)
            if result is not None:
                return finish(result)

        # Windows can hand an explicit search to the named browser. Avoid the
        # installed app inventory, MCP wait and capture on this path. With any
        # blocked apps, keep the full observation (it can include the site's URL).
        tried_search = False
        if (mode == "act" and self.platform == "desktop" and not self.gate.blocked_apps
                and not (mark or self._skill or self.given or self.earlier or self.control.disturbed)
                and getattr(self.device, "direct_browser_search", False)):
            opened = begun.app if begun is not None and not begun.undone else ""
            quick = search.match(task, opened)
            if quick and not quick.inside and search.is_browser(quick.app or opened):
                if stop := self._between_steps(st):
                    return finish(stop)
                tried_search = True
                if result := self._search_directly(st, quick, opened, Observation("desktop", 0, 0)):
                    return finish(result)

        toolbox = self.tools if mode == "act" and self.platform in spec.actions()["tool"]["platforms"] else None
        source, self.research_url = self.research_url, ""
        queued = fastpath.match(task, self.platform) if mode == "act" else None
        # "New tab": keys that mean this only in a browser, so it is looked first what has the keyboard. A task that was cut off
        # may have pressed them already: the planner, which is told what was done, goes on with it.
        page = fastpath.page_keys(task, self.platform) if mode == "act" and not (mark or self._skill or self.earlier) else None
        local = mode == "act" and self.platform in ("desktop", "android")
        # A browser or a previously opened app can be identified from the
        # command alone. Only ambiguous app names need the OS inventory.
        opened = begun.app if begun is not None and not begun.undone else ""
        web = search.match(task, opened) if local and queued is None else None
        have = self._app_names() if local and queued is None and web is None and page is None else []
        if have:
            web = search.match(task, opened, have)
        first = web.app if web is not None else ""
        if web is None and queued is None and begun is None and have and self._skill is None and not note:
            first = clauses.first(task, have) or ""      # "open Clock and …": the model gets the rest, with Clock already there
        if first:
            queued = [{"action": "open_app", "name": first, "reason": f"Opening {first}"[:60]}]      # then it is looked at again
        tapped: list[str] = []
        unread = not tried_search and web is not None and hasattr(self.device, "search")

        try:
            while True:
                # A complete local command needs no tool catalogue. Discovery may
                # wait for MCP servers. Pick once if a failure or interruption
                # sends us back here for a planner turn, before taking its screen.
                if toolbox is not None and not queued and web is None and page is None and not self.control.stopped and not self.local_only:
                    self._tools = toolbox.pick(said)
                    toolbox = None
                gate = self._between_steps(st)
                if isinstance(gate, _Finish):
                    return finish(gate)
                if page is not None and st.turn == 0 and not self.control.disturbed:
                    if isinstance(out := self._press_in_browser(st, page), _Finish):
                        return finish(out)
                    if out == _END:                     # it was tried: never a second time by itself
                        page = None
                        continue
                st.turn += 1
                notes = self.control.take_steering()
                for n in notes:
                    self.gate.widen(n)  # your remarks are your words: they can ask for more
                    if mode == "act" and fastpath.while_busy(n, self.platform) == "now":      # "go back": no model needed
                        now = [dict(a, reason=f"{a['reason']}, as you said") for a in fastpath.match(n, self.platform) or [] if a["action"] != "done"]
                        if not now:           # on a Mac the keys depend on the program
                            st.steering.append(n)
                        queued = [a for a in queued or [] if a["action"] != "done"] + now
                    else:
                        st.steering.append(n)
                obs, capture_ms = self._observe(st)
                if source and mode == "act" and self.platform == "browser" and not notes and st.turn == 1:
                    # Normal tool validation, approval, stop, step limits and result
                    # redaction still apply. A failed navigation ends the batch.
                    batch = [{"action": "tool", "name": "browser.open", "args": {"url": source}, "reason": "Open requested source"},
                             {"action": "tool", "name": "browser.read", "args": {}, "reason": "Read requested source"}]
                    self._model = "Local page lookup"
                    out = self._run_batch(st, obs, capture_ms, ((a, False) for a in batch), None)
                    if isinstance(out, _Finish):
                        return finish(out)
                    continue
                if unread and web is not None:
                    unread = False
                    if not notes and (out := self._search_directly(st, web, opened, obs)) is not None:
                        return finish(out)
                if page is not None:
                    keys, page = page, None
                    if not notes and not queued and search.is_browser(obs.app):
                        queued = keys
                find = None
                if web is not None and not queued:
                    if notes or st.history and st.history[-1].outcome.startswith(DIDNT):
                        web = None
                    else:
                        target = web._replace(app=opened) if opened and not web.app else web
                        find, obs, capture_ms = self._find_search(st, target, tapped, obs, capture_ms, bool(first or begun))
                        web = web if find and find[-1]["action"] != "done" else None
                if find and find[-1]["action"] != "done":        # a press on the way to the search field
                    tapped.append(next((e.label() for e in obs.elements if e.id == find[0]["target"]["element"]), ""))
                    self._model = "local fast path"
                    logger.write(st.step + 1, "model", message="fast path", action={"actions": find})
                    out = self._run_batch(st, obs, capture_ms, ((a, False) for a in find), None, trusted=True)
                elif find:
                    self._model = "local fast path"
                    logger.write(st.step + 1, "model", message="fast path", action={"actions": find})
                    find[-1]["_local"] = True
                    out = self._run_batch(st, obs, capture_ms, ((a, False) for a in find), None)
                elif queued:
                    batch, queued = queued, None
                    self._model = "local fast path"
                    logger.write(st.step + 1, "model", message="fast path", action={"actions": batch})
                    batch = [dict(a, _local=True) if a.get("action") == "done" else a for a in batch]
                    out = self._run_batch(st, obs, capture_ms, ((a, False) for a in batch), None, trusted=True)
                elif self.local_only:
                    last = st.history[-1].outcome if st.history else "it needs a model"
                    return finish(_Finish("failed", f"Not done: {last.removeprefix('failed: ')}"[:300], False))
                elif toolbox is not None:
                    # The local search fell through. Discover tools, recheck stop
                    # and take a fresh observation before the first planner call.
                    continue
                else:
                    ask = self._chooser_question(st, obs)
                    if ask is not None and self._beside():
                        out = self._planner_turn(st, obs, capture_ms, ask)
                    else:
                        out = self._chooser_turn(st, obs, capture_ms, ask) if ask is not None else _PLAN
                        if out == _PLAN:
                            out = self._planner_turn(st, obs, capture_ms, prepared=ask.prepared if ask else None)
                    ask = None  # never carry a screenshot into the next observation
                if isinstance(out, _Finish):
                    return finish(out)
        except DeviceLost as e:
            return finish(_Finish("error", str(e)[:1].upper() + str(e)[1:], False))
        except Exception as e:
            log.exception("task crashed")
            logger.write(st.step, "error", message=f"{type(e).__name__}: {e}")
            return finish(_Finish("error", f"Internal error: {e}", False))

    def _select_tab(self, st: _State, label: str) -> _Finish | None:
        """Resolve one visible tab. Once a click is attempted never retry through planning."""
        if stop := self._between_steps(st):
            return stop
        obs, ms = self._observe(st)

        def matches(screen):
            return [e for e in screen.elements if e.role == "tab"
                    and " ".join(e.name.split()).casefold() == label]

        hits = matches(obs)
        if not hits:
            return None  # e.g. a canvas. The planner sees the usual fresh observation.
        if (len(hits) != 1 or not obs.app or not hits[0].enabled or hits[0].editable
                or hits[0].password or not hits[0].clickable):
            return _Finish("failed", "I couldn't identify one available tab with that name.", False)
        tab = hits[0]
        click = {"action": "click", "target": {"element": tab.id}, "reason": f"Selecting {tab.name}"[:60]}
        self._model = "local fast path"
        if tab.selected and self.gate.evaluate(click, obs).decision == "allow":
            return _Finish("done", f"{tab.name} is already selected.", True, True)
        if self.control.disturbed or self.control.paused or self.control.stopped:
            return _Finish("stopped", "Stopped before selecting the tab.", False)
        st.step += 1
        self._time(st.step, "capture_ms", ms)
        current = self._still_there(st, click, obs)
        if current is None:
            return _Finish("failed", "The tab moved or disappeared.", False)
        action, fresh = current
        targets = matches(fresh)
        if (fresh.app != obs.app or fresh.window_title != obs.window_title or len(targets) != 1
                or targets[0].id != action["target"]["element"] or not targets[0].clickable
                or not targets[0].enabled or targets[0].editable or targets[0].password):
            return _Finish("failed", "The tab or window changed before I could select it.", False)
        if self.control.disturbed or self.control.paused or self.control.stopped:
            return _Finish("stopped", "Stopped before selecting the tab.", False)
        result = self._execute(st, action, False, fresh)
        if isinstance(result, _Finish):
            return result
        if self.control.stopped:
            return _Finish("stopped", "Stopped by you", False)
        if not st.history or st.history[-1].outcome != "ok":
            return _Finish("failed", "I couldn't select that tab safely.", False)
        after, _ = self._observe(st)
        selected = matches(after)
        if after.app == obs.app and len(selected) == 1 and selected[0].selected:
            return _Finish("done", f"Selected {tab.name}.", True, True)
        return _Finish("failed", "I clicked the tab, but couldn't verify its selection.", False, False)

    def _directly(self, st: _State, d: direct.Direct) -> _Finish | None:
        """One of direct.py's whole requests. None: a model has to look at it."""
        self._model = "local fast path"
        if stop := self._between_steps(st):
            return stop
        st.logger.write(st.step + 1, "model", message="local work", action={"action": d.kind, "name": d.tool or d.app})
        if d.kind == "sum":
            return _Finish("done", direct.answer(d), True, True, plain=True)
        if d.kind == "calculator":
            return self._calculate(st, d) if self.platform == "desktop" else None
        if d.kind == "go_to":
            return self._go_to(st, d)
        if d.kind == "app":
            return self._open(st, d)
        if d.kind == "window":
            return self._window(st, d)
        if d.kind == "control":
            return self._control(st, d)
        if d.kind == "hands":
            return self._hands(st, d)
        return self._file_work(st, d)

    def _own_tool(self, st: _State, name: str, args: dict[str, Any], why: str, tool: tools.Tool | None = None) -> tools.Result | _Finish | None:
        """One of Jester's own tools, by the same rules as when a model asks for it."""
        tool = tool or (self.tools.own(name) if self.tools is not None else None)
        if self.platform not in spec.actions()["tool"]["platforms"]:
            return None
        if tool is None:
            return None
        self._tools = {name: tool}
        st.step += 1
        before = len(st.results.items)
        out = self._tool(st, {"action": "tool", "name": name, "args": args, "reason": why})
        if isinstance(out, _Finish):
            return out
        if self.control.stopped:
            return _Finish("stopped", "Stopped by you", False)
        return st.results.items[-1] if st.results.items and (len(st.results.items) > before or st.history[-1].outcome.startswith("ok")) else None

    def _file_work(self, st: _State, d: direct.Direct) -> _Finish | None:
        if d.folder and self.tools is not None:                      # a folder that isn't there is a question, not a new folder
            look = self.tools.own("files.list")
            try:
                if look is None or look.run({"path": d.folder}, self.control.stop_event) is None:
                    return None
            except tools.ToolError:
                st.history.append(prompts.Step({"action": "tool", "name": d.tool}, f"failed: there is no folder “{d.folder[:60]}” I may use"))
                return None
        got = self._own_tool(st, d.tool, d.args, direct.reason(d))
        if got is None or isinstance(got, _Finish):
            return got
        if not got.ok:
            return _Finish("failed", got.text[:300], False) if d.tool == "files.delete" else None
        reads = d.tool in ("files.list", "files.read", "files.find")
        return _Finish("done", got.text if reads else got.text.split("\n")[0][:300], True, None if d.tool == "files.open" else True, plain=not reads)

    def _go_to(self, st: _State, d: direct.Direct) -> _Finish | None:
        url = d.url if "://" in d.url else f"https://{d.url}"
        if any(b in url.lower() for b in self.gate.blocked_apps):
            return _Finish("failed", "That site is blocked in your settings.", False)
        show = getattr(self.device, "open_url", None)
        linked = self.tools.own("browser.open") if self.tools is not None and (not d.app or self.platform == "browser") else None

        def hand_over(args: dict[str, Any], cancel: Any) -> str:
            result = show(check_url(str(args.get("url") or "")), d.app) if show is not None else None
            if result is None or not result.ok:
                raise tools.ToolError(result.error if result is not None else "no browser to open it with")
            return f"Opened {url}"
        if linked is None and (show is None or self.gate.evaluate(
                {"action": "open_app", "name": d.app or "browser"}, Observation(self.platform, 0, 0, app=d.app or "browser")).decision != "allow"):
            return None
        tool = linked or tools.Tool("browser.open", "", {}, hand_over, ask_open, source="Browser", writes=True)
        if self.direct is None and not self.local_only and not carries_much(url):
            tool = replace(tool, check=lambda args: None)         # the address is in your own words: that was the question
        got = self._own_tool(st, "browser.open", {"url": url}, direct.reason(d), tool)
        if got is None or isinstance(got, _Finish):
            return got
        # Which page a browser without the extension shows can't be told here, only that it was handed the address.
        return _Finish("done", f"Opened {d.url}", True, True if linked else None, plain=True) if got.ok else None

    def _step(self, st: _State, action: dict[str, Any], obs: Observation) -> _Finish | bool:
        """One action by the usual rules: True when it was done."""
        st.step += 1
        before = len(st.history)
        st.logger.write(st.step, "action", action=action)
        out = self._type_then_enter(st, action, obs) if action.get("submit") and action.get("text") else self._act(st, action, obs, settle_s=0.05)
        if isinstance(out, _Finish):
            return out
        if self.control.stopped:
            return _Finish("stopped", "Stopped by you", False)
        return len(st.history) > before and st.history[-1].outcome.startswith("ok")

    def _wait_for(self, st: _State, there: Callable[[Observation], bool], limit: float, every: float = 0.05) -> tuple[Observation, bool]:
        end = time.monotonic() + limit
        while True:
            st.pending_verify = None                 # what counts here is what is looked for, not whether anything moved
            obs, ms = self._observe(st)
            self._time(st.step, "capture_ms", ms)
            if there(obs):
                return obs, True
            if time.monotonic() > end or not self.control.sleep(every) or self.control.paused or self.control.disturbed:
                return obs, False

    def _calculate(self, st: _State, d: direct.Direct) -> _Finish | None:
        """Type the sum into the calculator program, and read there what it says. Done only when its display shows what Jester worked
        out by itself. Nothing is typed before the program has something to show it on: a window that just opened is empty at first,
        and what is typed then is lost."""
        press, value = direct.keys(d.sum), d.value

        def fail(why: str) -> None:
            st.history.append(prompts.Step({"action": "look"}, f"failed: {why}"))
        if not press or value is None:
            return fail("a simple calculator would work this sum out in another order")  # type: ignore[func-returns-value]
        front = direct.calculator_in_front
        obs, _ = self._observe(st)
        began, name = time.monotonic(), d.app
        if not front(obs):
            have = self._app_names()
            name = d.app if not have or clauses.whole(apps.words(d.app), have) is not None else next(
                (h for h in have if direct.is_calculator(h)), "")
            if not name:
                return fail("there is no calculator program here")  # type: ignore[func-returns-value]
            if (ok := self._step(st, {"action": "open_app", "name": name, "reason": f"Opening {name}"}, obs)) is not True:
                return ok or None
            obs, there = self._wait_for(st, front, direct.DISPLAY_START_S, 0.15)
            if not there:
                return fail("the calculator didn't come to the front")  # type: ignore[func-returns-value]
        known = direct.has_display(obs)
        standard = {"action": "hotkey", "keys": ["alt", "1"], "reason": "Standard calculator"}
        if known and direct.display(obs) is None:
            # Still starting, or in a mode without a display (dates, graphs, units): there it has other controls.
            other = time.monotonic() + 1.5
            obs, there = self._wait_for(st, lambda o: front(o) and (direct.display(o) is not None or len(o.elements) > 8 and time.monotonic() > other),
                                        direct.DISPLAY_START_S, 0.15)
            if there and direct.display(obs) is None:
                if (ok := self._step(st, standard, obs)) is not True:
                    return ok or None
                obs, there = self._wait_for(st, lambda o: front(o) and direct.display(o) is not None, 3.0)
            if not there:
                return fail("the calculator's display didn't appear")  # type: ignore[func-returns-value]
        self._span("start", began)
        typed = press.replace(".", str(getattr(self.device, "decimal_point", ".") or "."))      # the key this computer's calculators expect
        last = direct.value("0+" + re.split(r"[-+*/]", press)[-1])

        def says(o: Observation, v: Any) -> bool:
            return v is not None and direct.shows(direct.display(o) or "", v)

        def found(o: Observation) -> int:
            """Of a program whose display has no name Jester knows: how often the result stands there. The line that was typed has it too on some."""
            return sum(direct.shows(t, value) for e in o.elements for t in (e.name, e.value, e.description) if t and t.strip() not in (press, typed))

        why = "the calculator doesn't show the result"
        for again in range(3):
            if again and not known:
                break
            began = time.monotonic()
            clear: list[dict[str, Any]] = [{"action": "hotkey", "keys": ["escape"], "reason": "Clearing the calculator"}]
            if again:
                # Another mode, or nothing in the window has the keyboard (after the graphs): then its own C key gives it back.
                if (stop := self._key_in(st, standard, obs, front)) is not None:
                    return stop or None
                self.control.sleep(0.3)
                obs, _ = self._wait_for(st, lambda o: front(o) and direct.display(o) is not None, 2.0)
                if c := direct.clear_key(obs):
                    clear = [{"action": "click", "target": {"element": c.id}, "reason": "Clearing the calculator"}]
            for action in clear:
                if (stop := self._key_in(st, action, obs, front)) is not None:
                    return stop or None
            # Cleared: an old result that is the same number can't be taken for the new one.
            obs, there = self._wait_for(st, lambda o: front(o) and not (says(o, value) if known and value else False), 1.0)
            if self.control.stopped:
                return _Finish("stopped", "Stopped by you", False)
            if not front(obs) or self.control.disturbed or self.control.paused:
                return fail("something else came to the front")  # type: ignore[func-returns-value]
            if not there:
                why = "the calculator didn't take the keys"
                continue
            before = 0 if known else found(obs)
            # After its graphs the Calculator of Windows takes no numbers from the keyboard until it is closed. Its own keys still work.
            own = direct.number_keys(obs, press) if again else None        # as they are numbered now, after clearing
            enter: list[dict[str, Any]] = [{"action": "type", "text": typed, "reason": direct.reason(d)}] if own is None else [
                {"action": "click", "target": {"element": e.id}, "reason": direct.reason(d)} for e in own[:-1]]
            for action in enter:
                if (stop := self._key_in(st, action, obs, front)) is not None:
                    return stop or None
            if known:
                obs, there = self._wait_for(st, lambda o: front(o) and says(o, last), 1.5)
                if not there:
                    why = "what was typed didn't arrive in the calculator"
                    if not front(obs) or self.control.disturbed or self.control.paused:
                        return fail("something else came to the front")  # type: ignore[func-returns-value]
                    continue
            equals: dict[str, Any] = {"action": "hotkey", "keys": ["enter"], "reason": "Equals"}
            if own is not None:
                c = next((e for e in obs.elements if e.native_id == own[-1].native_id), own[-1])
                equals = {"action": "click", "target": {"element": c.id}, "reason": "Equals"}
            if (stop := self._key_in(st, equals, obs, front)) is not None:
                return stop or None
            self._span("input", began)
            began = time.monotonic()
            obs, there = self._wait_for(st, lambda o: front(o) and (says(o, value) if known else found(o) > before), direct.DISPLAY_WAIT_S)
            self._span("verify", began)
            if there:
                st.failures, st.pending_verify = 0, None
                return _Finish("done", f"{direct.answer(d)}. {name} shows it.", True, True, plain=True)
            why = "the calculator doesn't show the result"
            if not front(obs) or self.control.disturbed or self.control.paused:
                break
        return fail(why)  # type: ignore[func-returns-value]

    def _key_in(self, st: _State, action: dict[str, Any], obs: Observation, front: Callable[[Observation], bool]) -> _Finish | bool | None:
        """One key or text for the program in front. None: done, go on. Anything else ends it; False with the reason in the history."""
        if stop := self._between_steps(st):
            return stop
        now = self.device.with_keyboard() if hasattr(self.device, "with_keyboard") else None
        if now is not None and not front(now):
            st.history.append(prompts.Step({"action": "look"}, "failed: another program came to the front"))
            return False
        if (ok := self._step(st, action, obs)) is not True:
            return ok
        return False if self.control.disturbed else None

    def _span(self, name: str, since: float) -> None:
        self.spans[name] = self.spans.get(name, 0.0) + time.monotonic() - since

    def _open(self, st: _State, d: direct.Direct) -> _Finish | None:
        obs, _ = self._observe(st)
        keys = self.device.with_keyboard if hasattr(self.device, "with_keyboard") else lambda: None
        was = keys()
        began = time.monotonic()
        if (ok := self._step(st, {"action": "open_app", "name": d.app, "reason": f"Opening {d.app}"[:60]}, obs)) is not True:
            return ok or None
        self._span("start", began)
        began = time.monotonic()
        _, there = self._wait_for(st, lambda o: direct.is_front(o, d.app), 1.5)
        self._span("verify", began)
        said = f"Opened {d.app}"
        if not there and was is not None and was.app and (now := keys()) is not None and (now.app, now.window_title) == (was.app, was.window_title) \
                and not direct.is_front(now, d.app):
            said += f". Still in front: {was.app}"
        return _Finish("done", said, True, True if there else None, plain=True)      # some are called otherwise than their window

    def _window(self, st: _State, d: direct.Direct) -> _Finish | None:
        work = getattr(self.device, "window", None)
        if work is None:
            return None
        op, t0 = str(d.args.get("op") or ""), time.monotonic()
        self._hud("acting", f"{op.replace('_', ' ').capitalize()} {d.app}".strip()[:60])
        result = work(op, d.app, self.gate.blocked_apps, self.control)
        st.step += 1
        self._time(st.step, "action_ms", (time.monotonic() - t0) * 1000)
        st.logger.write(st.step, "action", message="local window command", action={"action": op, "name": d.app},
                        result={"ok": result.ok, "error": result.error})
        if self.control.stopped:
            return _Finish("stopped", "Stopped by you", False)
        said = str(result.data.get("summary") or result.error)
        st.history.append(prompts.Step({"action": op, "name": d.app}, "ok" if result.ok else f"failed: {said}"))
        return _Finish("done", said, True, True, plain=True) if result.ok else None

    def _control(self, st: _State, d: direct.Direct) -> _Finish | None:
        """Press, type or click what an external agent named, in the one program it named, and nowhere else."""
        def front(o: Observation) -> bool:
            return direct.is_front(o, d.app)
        mine = getattr(self.device, "own_window_in_front", lambda: False)

        def fail(why: str) -> None:
            st.history.append(prompts.Step({"action": "look"}, f"failed: {why}"))
        for raw in d.steps:
            if stop := self._between_steps(st):
                return stop
            obs, there = self._wait_for(st, front, 1.0)
            if not there or mine():                 # a question of Jester's own is never answered by a program
                return fail(f"{d.app} isn't the program in front")  # type: ignore[func-returns-value]
            action = dict(raw)
            if action["action"] == "type" and not action.get("control"):        # a window that just opened may not have the keyboard in its text yet
                obs, _ = self._wait_for(st, lambda o: front(o) and (f := o.focused()) is not None and f.editable, FIELD_S)
                if not front(obs) or mine():
                    return fail(f"{d.app} isn't the program in front")  # type: ignore[func-returns-value]
            if want := " ".join(str(action.pop("control", "")).split()).casefold():
                typing = action["action"] == "type"
                hits = [e for e in obs.elements if e.enabled and (e.editable if typing else e.clickable or e.editable)
                        and want in (" ".join(t.split()).casefold() for t in (e.name, e.label()) if t)]
                if len(hits) != 1:
                    return fail(f"{len(hits) or 'no'} control{'' if len(hits) == 1 else 's'} here called “{want[:60]}”")  # type: ignore[func-returns-value]
                action["target"] = {"element": hits[0].id}
            try:
                action = normalise(action, platform=self.platform)
            except ParseError as e:
                return fail(str(e)[:200])  # type: ignore[func-returns-value]
            if (ok := self._step(st, action, obs)) is not True:
                return ok or None
        self._left = self._after(st, obs)
        return _Finish("done", "Done", True, None, plain=True)

    def _after(self, st: _State, before: Observation) -> Observation:
        """The screen once the last step shows on it and nothing moves any more, or after a short while if nothing does. Where the device can
        give the picture alone, that is what is watched: the controls are then read once, at the end."""
        watch = getattr(self.device, "watch", None)
        if watch is not None and before.image is not None:
            with getattr(self.device, "watching", contextlib.nullcontext)():
                moved, began, seen, looked = watch(before.image), time.monotonic(), 0.0, 0.0
                while time.monotonic() - began < (SHOWS_S if seen else 0.2) and self.control.sleep(max(0.03, 0.1 - looked)) and not self.control.stopped:
                    t0 = time.monotonic()
                    if moved():
                        seen = time.monotonic()
                    elif seen:
                        return self._wait_for(st, lambda o: True, 0)[0]
                    looked = time.monotonic() - t0
        obs, moved = self._wait_for(st, lambda o: _changed(before, o, self.frames.threshold), SHOWS_S, 0.06)
        end = time.monotonic() + SHOWS_S
        while moved and time.monotonic() < end and not self.control.stopped:
            last_seen = obs
            obs, _ = self._wait_for(st, lambda o: True, 0)
            moved = _changed(last_seen, obs, self.frames.threshold)
        return obs

    def _hands(self, st: _State, d: direct.Direct) -> _Finish | None:
        """Steps an external agent planned on a look at the screen. Each is done only where that look still holds: the same program in
        front, the same control, the same spot. The first that isn't ends it, and how many were done is said."""
        seen, app, done, began = d.args.get("seen"), d.app, 0, False
        mine = getattr(self.device, "own_window_in_front", lambda: False)
        before: Observation | None = None

        def end(why: str) -> _Finish:
            left = f"{done} of {len(d.steps)} steps done. " if len(d.steps) > 1 else ""
            return _Finish("failed", f"{left}Not done: {why}"[:400], False, plain=True)
        for raw in d.steps:
            if stop := self._between_steps(st):
                return stop
            action = dict(raw)
            if action["action"] == "wait":
                if not self.control.sleep(action["ms"] / 1000):
                    continue
                done += 1
                continue
            if action["action"] == "open_app":
                obs, _ = self._observe(st)
                if (ok := self._step(st, {**action, "reason": f"Opening {action['name']}"[:60]}, obs)) is not True:
                    return ok or end(self._why(st))
                app, seen = action["name"], None                        # what was seen before says nothing about this program
                obs, _ = self._wait_for(st, lambda o, app=app: direct.is_front(o, app), 3.0, 0.1)  # type: ignore[misc]
                before, done = None, done + 1
                self._left = obs
                continue
            if seen is not None and not began and not done and (same := getattr(self.device, "unchanged", None)) is not None and same(seen):
                obs, there = seen, True                         # dot for dot what the program saw: nothing to read again
            else:
                obs, there = self._wait_for(st, lambda o, app=app, seen=seen: o.app == seen.app if seen is not None else direct.is_front(o, app), 0.6)  # type: ignore[misc]
            self._left = obs
            if mine():
                return end("Jester's own window is in front, and that is only for the user")
            if not there:
                return end(f"{app} isn't the program in front any more, {obs.app or 'another one'} is. Look again")
            before = before or obs
            # Where the keyboard is after a step of its own is where that step put it. Escape only closes what is open.
            free = action["action"] in again.KEYS and "target" not in action and (began or action.get("keys") in (["escape"], ["esc"]))
            if seen is not None and not free:
                found, why = again.find(action, seen, obs)
                if found is None:
                    return end(again.WHY.get(why, "the screen changed") + ". Look again")
                action = found
            if action["action"] == "type" and "target" not in action:
                obs, _ = self._wait_for(st, lambda o: (f := o.focused()) is not None and f.editable, 0.5)
            if (ok := self._step(st, action, obs)) is not True:
                return ok or end(self._why(st))
            done, began = done + 1, True
        self._left = self._after(st, before) if before is not None else self._left
        return _Finish("done", f"{done} step{'' if done == 1 else 's'} done", True, None, plain=True)

    @staticmethod
    def _why(st: _State) -> str:
        said = st.history[-1].outcome if st.history else ""
        return said.removeprefix("failed: ") or "it didn't work"

    def _app_names(self) -> list[str]:
        try:
            return list(self.device.app_names()) if hasattr(self.device, "app_names") else []
        except Exception:  # noqa: BLE001 - then the model opens it
            log.warning("couldn't list the apps", exc_info=True)
            return []

    def _search_directly(self, st: _State, web: search.Search, opened: str, obs: Observation) -> _Finish | None:
        """Hand the words to the app itself, where the device can: the results open at once, whatever is in front of its search field.
        None: nothing was done, and the search field on the screen is used. The safety rules are those for opening the app and for
        typing the words into it; what they don't simply allow is left to that way too, which asks you or refuses."""
        app = web.app or web.inside or opened or (obs.app if search.is_browser(obs.app) else "browser")      # "browser": the one you use
        if self.gate.orders or privacy.mark() in web.query or (app == "browser" and self.gate.blocked_apps):
            return None
        opening = {"action": "open_app", "name": app, "search": web.query, "reason": f"Searching {web.inside or 'the web'}"[:60]}
        there = Observation(self.platform, 0, 0, app=app)
        if any(self.gate.evaluate(a, o).decision != "allow" for a, o in (
                (opening, obs), (opening, there), ({"action": "type", "text": web.query, "submit": True}, there))):
            return None
        text = opening["reason"]
        self._hud_step(text, "running")
        self._hud("acting", text)
        self.control.wait_hold()
        if self.control.stopped or self.control.paused or self.control.disturbed:
            return None
        self._about_to(st.step + 1, text, "")
        t0 = time.monotonic()
        try:
            result = self.device.search(app, web.query, web.inside)
        except Exception as e:  # noqa: BLE001 - the screen is still there
            log.warning("searching directly failed", exc_info=True)
            result = ActionResult(False, str(e)[:200])
        if result is None or not result.ok:
            log.info("no direct search in %s: %s", app, result.error if result is not None else "not possible here")
            return None
        st.step += 1
        self._model = "local fast path"
        self._moments.mark("act", t0)
        if result.data.get("window"):
            self._moments.mark("window")
        ms = round((time.monotonic() - t0) * 1000, 1)
        self._time(st.step, "action_ms", ms)
        st.logger.write(st.step, "action", action=opening, result={"ok": True, "error": ""}, message="fast path", duration_ms=ms)
        st.history.append(prompts.Step(opening, "ok"))
        if self.on_checkpoint is not None:
            try:
                self.on_checkpoint(st.step, text, "")
            except Exception:  # a full disk must not stop the task
                log.debug("checkpoint failed", exc_info=True)
        return _Finish("done", search.summary(web), True, plain=True)

    def _press_in_browser(self, st: _State, keys: list[dict[str, Any]]) -> Any:
        """"New tab": one key press, where the device can say that a browser has the keyboard without a picture of the screen.
        None: nothing was done, and the screen is read first. With blocked apps it always is: they can be named by a page's address."""
        press, done = keys
        look = getattr(self.device, "with_keyboard", None)
        if look is None or self.gate.blocked_apps or self.gate.orders:
            return None

        def browser() -> bool:
            now = look()
            return now is not None and search.is_browser(now.app) and self.gate.evaluate(press, now).decision == "allow"
        try:
            if not browser():
                return None
            text = press["reason"]
            self._hud_step(text, "running")
            self._hud("acting", text)
            waited = self.control.held
            self.control.wait_hold()
            ready = getattr(self.device, "make_ready", None)
            waited = bool(ready is not None and ready(press)) or waited
            if self.control.stopped or self.control.paused or self.control.disturbed or waited and not browser():
                self._hud_step(text, "failed")
                return None
        except Exception:  # noqa: BLE001 - the screen is still there
            log.warning("couldn't tell what has the keyboard", exc_info=True)
            return None
        st.step += 1
        self._model = "local fast path"
        self._about_to(st.step, text, "")
        t0 = time.monotonic()
        self._moments.mark("act", t0)
        try:
            result = self.device.perform(press, {})
        except Exception as e:
            log.exception("perform failed")
            result = ActionResult(False, str(e)[:200])
        ms = round((time.monotonic() - t0) * 1000, 1)
        self._time(st.step, "action_ms", ms)
        st.logger.write(st.step, "action", action=press, result={"ok": result.ok, "error": result.error}, message="fast path", duration_ms=ms)
        if not result.ok:
            st.failures += 1
            self._hud_step(text, "failed")
            st.history.append(prompts.Step(press, f"failed: {result.error}"))
            return _END
        st.history.append(prompts.Step(press, "ok"))
        if self.on_checkpoint is not None:
            try:
                self.on_checkpoint(st.step, text, "")
            except Exception:  # a full disk must not stop the task
                log.debug("checkpoint failed", exc_info=True)
        return _Finish("done", done["summary"], True, plain=True)

    def _find_search(self, st: _State, web: search.Search, tapped: list[str], obs: Observation, capture_ms: float, opened: bool
                     ) -> tuple[list[dict[str, Any]] | None, Observation, float]:
        """The next step to the search field. An app that was just opened gets a moment to load; then the model takes over."""
        name = getattr(self.device, "app_name", lambda app: None)
        began = since = time.monotonic()
        there = False
        while True:
            front = search.in_front(web, obs, name(obs.app))
            now = time.monotonic()
            if front and not there:
                there, since = True, now
            if front and (find := search.look(web, obs, tapped)):
                return find, obs, capture_ms
            if not opened or now - since > (search.FIELD_WAIT_S if front else search.APP_WAIT_S) or now - began > search.APP_WAIT_S * 2:
                return None, obs, capture_ms
            if self.control.paused or self.control.disturbed or not self.control.sleep(0.1):
                return None, obs, capture_ms
            obs, capture_ms = self._observe(st)

    # ---------------------------------------------------------------- checking the result

    def _verify_done(self, st: _State, action: dict[str, Any]) -> bool | str | None:
        """The model says it's done: check the screen. Deterministic, no model involved, no extra model call when
        things went well.

        - you told it to send, delete or buy, and no step did: the model gets one more turn to finish the job
          ("retry"); after that the task ends as done but not verified (False).
        - evidence given (text the model says is now on screen): looked for in the accessibility tree and the window
          title. Not there: one more turn, as above. Found, and new since the last step that does something (the last one
          you approved, if there was one): verified. Older than that, it shows nothing: one more turn if something was
          sent or bought, else not checked (None).
        - no evidence: not checked (None), so a model that leaves it out costs nothing extra. Only a skill that says how to
          check that it worked gets one more turn for it.
        Tasks that only answered a question, and screens with no readable text, are not checked (None)."""
        acts = [s for s in st.history if spec.actions().get(s.action.get("action", ""), {}).get("kind") == "act"
                and not s.outcome.startswith((*DIDNT, "screenshot"))]
        evidence = " ".join(str(action.get("evidence") or "").split())
        last = next((s for s in reversed(st.history) if spec.actions().get(s.action.get("action", ""), {}).get("kind") == "act"), None)
        if not evidence and last is not None and last.outcome.startswith((*DIDNT, "typed, but")):
            st.logger.write(st.step, "verify", result={"ok": False, "changed": False}, message="done check: the last step didn't work")
            return self._send_back(st, action, f"not finished: your last step didn't work ({last.outcome[:120]})") if st.verify_retries < 1 else False
        if not acts:
            return None
        missing = set() if st.done_ok or any(d.get("approved") for d in self.earlier) or \
            any("did this step themselves" in s.outcome for s in st.history) else self.gate.told_to()
        if missing:
            what = " and ".join({"send": "send it", "delete": "delete it", "purchase": "buy it"}[c] for c in sorted(missing))
            st.logger.write(st.step, "verify", result={"ok": False, "changed": False}, message=f"done check: no step did this: {what}")
            return self._send_back(st, action, f"not finished: you were told to {what}, and no step has done that") if st.verify_retries < 1 else False
        weighty = bool(st.done_ok) and any(s.action.get("action") != "tool" for s in acts)      # sent, bought, deleted …: worth a look
        if not evidence:
            if self._skill and self._skill.get("check") and st.verify_retries < 1 and any(s.action.get("action") != "tool" for s in acts):
                return self._send_back(st, action, skills.rules()["check_missing"])
            if not weighty:
                return None  # unconfirmed; the step-by-step screen-change check already ran on every action
            if last is not None and last.outcome.startswith(NOTHING) and st.verify_retries < 1 and self._still_nothing(st):
                return self._send_back(st, action, "not finished: nothing on the screen changed after your last step")
            return False         # it is said that nobody could confirm it
        if all(s.action.get("action") == "tool" for s in acts):
            return None  # tool-only answers need no additional screen capture
        # A read in our own tab includes text below the fold. A quote from the last
        # successful read can answer a lookup, but cannot prove an approved action.
        if (self.platform == "browser" and not st.done_ok and not self._skill and st.results.items
                and all(s.action.get("action") in {"click", "scroll", "tool"} for s in acts)
                and st.history[-1].action.get("action") == "tool" and st.history[-1].action.get("name") == "browser.read"):
            read = st.results.items[-1]
            if read.ok and read.name == "browser.read":
                body = read.text.partition("\n\n")[2]
                if evidence.casefold() in " ".join(body.split()).casefold():
                    return None
        try:
            obs = self.device.observe()
        except Exception:
            log.debug("couldn't look again to verify", exc_info=True)
            return None
        if self.cfg.observation.get("hide_sensitive", True):
            obs = privacy.clean_screen(obs)      # as the model saw it: its evidence may quote “[hidden code]”
        if not obs.elements and not obs.window_title:
            return None  # nothing readable to check against (a canvas, a game)
        texts = [obs.window_title, obs.app] + [t for e in obs.elements for t in (e.name, e.value, e.description)]
        said = _fold(" ".join(t for t in texts if t))
        found = _fold(evidence) in said
        if not found and (m := _LISTED.match(evidence)) and any(e.role == m[1] for e in obs.elements):
            evidence, found = m[2], _fold(m[2]) in said       # it copied the line as it got it: tab "Mail" (selected)
        st.logger.write(st.step, "verify", result={"ok": found, "changed": found},
                        message=f"done check: {'found' if found else 'not found'} {evidence[:80]!r}")
        elsewhere = _wrong_folder(self._task, obs.window_title)
        if elsewhere:
            st.misplaced = elsewhere
            st.logger.write(st.step, "verify", result={"ok": False, "changed": False}, message=f"done check: it is in {elsewhere[:200]}")
            if st.verify_retries < 1:
                return self._send_back(st, action, f"not finished: the file is in the wrong folder, {elsewhere[:200]}. Save it "
                                                   "again under the right one: type folder and name together, like ~/Documents/notes.txt")
            return False
        if found and st.start_text and _fold(evidence) in st.start_text:
            # It was there before anything was done, so it shows nothing. Only worth another turn if something was sent or bought.
            st.logger.write(st.step, "verify", result={"ok": False, "changed": False}, message="done check: it was there from the start")
            if not weighty:
                return None
            return self._send_back(st, action, f"not finished: “{evidence[:60]}” was already on the screen before you began, so it "
                                               "doesn't show that it worked") if st.verify_retries < 1 else False
        if found:
            now, before = _said_there(obs), st.before_weighty if weighty else st.before
            if _new_since(evidence, before, now):
                return True
            typed = any(s.action.get("action") == "type" and _fold(evidence) in _fold(str(s.action.get("text") or "")) for s in acts)
            if not weighty:                      # what you asked to have filled in stands in its box
                return True if typed and _fold(evidence) in now[1] else None
            st.logger.write(st.step, "verify", result={"ok": False, "changed": False}, message="done check: it was there before the last step")
            return self._send_back(st, action, f"not finished: “{evidence[:60]}” was already there before your last step, so it doesn't "
                                               "show that it worked") if st.verify_retries < 1 else False
        if st.verify_retries < 1:
            return self._send_back(st, action, f"not finished: “{evidence[:60]}” is not on the screen now")
        return False

    @staticmethod
    def _has_the_keyboard(action: dict[str, Any], before: Observation, now: Observation) -> bool:
        """A click into a field that had the keyboard already changes nothing you can see, and has worked all the same."""
        if action.get("action") not in ("click", "tap"):
            return False
        el = target_element(before, action.get("target"))
        there = now.element(rematch(el.id, before, now) or -1) if el is not None and el.editable else None
        return there is not None and there.focused

    def _still_nothing(self, st: _State) -> bool:
        """Slow apps show it only now: look once more before asking the model."""
        try:
            return st.no_change is None or not _changed(st.no_change[2], self.device.observe(), self.frames.threshold)
        except Exception:
            return True

    def _send_back(self, st: _State, action: dict[str, Any], why: str) -> str:
        st.verify_retries += 1
        st.history.append(prompts.Step(action, why + ". Check what is missing and do it, or finish again with "
                                               "evidence that is visible" + (AGAIN if st.done_ok else "")))
        st.force_image = True
        return "retry"

    # ---------------------------------------------------------------- per-turn pieces

    def _between_steps(self, st: _State) -> _Finish | None:
        """Stop, pause and limit checks. Returns a finish, or None to carry on."""
        if self.before_step and not self.control.stopped:
            self.before_step()
        if self.control.stopped:
            return _Finish("stopped", "Stopped by you", False)
        if self.control.paused:
            self._hud("paused", self.control.pause_reason, buttons=["resume", "stop"])
            st.logger.write(st.step, "user", message=f"paused: {self.control.pause_reason}")
            while self.control.paused and not self.control.stopped:
                self.control.sleep(0.1)
            if self.control.stopped:
                return _Finish("stopped", "Stopped by you", False)
            st.force_image, st.no_change = True, None
            st.history.append(prompts.Step({"action": "wait", "reason": "user took over"},
                                           "the user used the device; re-check the screen"))
        spent = self.router.budget.spent(self.usage.cost_usd)
        why = st.limits.exceeded(st.step, self.usage, st.failures, spent)
        if why:
            return _Finish("limit", f"Stopped: {why}", False)
        st.low = st.limits.nearly(st.step, self.usage, st.turn, spent)
        return None

    def _observe(self, st: _State) -> tuple[Observation, float]:
        """Read the screen, settle the previous action's check, log the frame."""
        t0 = time.monotonic()
        obs = self.device.observe()
        capture_ms = (time.monotonic() - t0) * 1000
        if obs.image is not None:
            changed, h = self.frames.check(obs.image)
            # Small changes (a dialog's text, a new list) can slip under the image hash; the tree catches them.
            if not changed and st.last_sent_sig is not None:
                changed = st.last_sent_sig != (obs.app, _sig(obs))
            obs.frame_hash, obs.changed = h, changed
        obs = privacy.clean_screen(obs, words=bool(self.cfg.observation.get("hide_sensitive", True)),    # before any model sees it
                                   last=st.harmless)
        if st.start_text is None:
            st.start_text = _fold(" ".join([obs.window_title, *(t for e in obs.elements for t in (e.name, e.value, e.description) if t)]))
        st.misread = False
        if st.pending_verify and st.prev_obs is not None:
            vstep, _vaction, acted_at = st.pending_verify
            t1 = time.monotonic()
            moved = _changed(st.prev_obs, obs, self.frames.threshold) or self._has_the_keyboard(_vaction, st.prev_obs, obs)
            st.no_change = None
            if moved:
                st.failures = 0  # a step that visibly worked ends the failure streak
            else:
                st.no_change = (vstep, st.history[-1], st.prev_obs)
                st.history[-1].outcome = NOTHING + (ONCE if vstep == st.ok_step else "")
                st.failures += 1
                # Let the planner see the screen, unless it already has exactly this frame.
                st.force_image = st.force_image or obs.changed or st.last_sent_sig is None
            # verify = settle time after acting + comparison (capture is counted separately)
            self._time(vstep, "verify_ms", (t0 - acted_at) * 1000 + (time.monotonic() - t1) * 1000)
            st.logger.write(vstep, "verify", result={"ok": moved, "changed": moved})
            st.pending_verify = None
            if moved and (shown := self._misread(_vaction, st.prev_obs, obs)):
                self._note_misread(st, st.history[-1], shown)
        elif st.no_change and _changed(st.no_change[2], obs, self.frames.threshold):
            # Slow apps show it only now. Left at "no visible change", the model would do it again or undo it.
            vstep, past, _before = st.no_change
            past.outcome = "worked, a moment later"
            st.failures, st.no_change = 0, None
            st.logger.write(vstep, "verify", result={"ok": True, "changed": True}, message="late")
        if len(self.places) < 200:
            self.places.add(f"{obs.app} {obs.window_title}"[:200])
        for el, marker in injection.scan(obs):
            st.logger.write(st.step, "observe", message=f"possible injection in [{el.id}]: {marker!r}")
            self.gate.orders = self.gate.orders or marker
        shot = st.logger.screenshot(st.step + 1, obs.image, hide=_password_rects(obs))
        st.logger.write(st.step + 1, "observe", screenshot=shot,
                        message=f"{len(obs.elements)} elements, app={obs.app or '?'}")
        st.prev_obs = obs
        return obs, capture_ms

    def _want_image(self, st: _State, obs: Observation, info: ModelInfo) -> bool:
        if not info.vision or obs.image is None:
            return False
        mode = self.cfg.observation.get("send_image", "auto")
        if mode == "never":
            return False
        if mode == "always":
            return True
        if mode == "on_change":
            return st.force_image or obs.changed or not obs.elements
        sparse = not obs.a11y_available or _actionable(obs) < 2
        return st.force_image or st.look or sparse

    # ---------------------------------------------------------------- chooser (decision model)

    def _chooser_ready(self, st: _State, obs: Observation) -> bool:
        """Only plain "what to click next" steps go to the decision model; anything unusual goes to the planner."""
        return (st.mode == "act" and self.router.first_available("chooser") is not None and not self.router.resting("chooser")
                and bool(st.history)                  # the planner reads the task and makes the plan first
                and st.history[-1].action.get("action") != "tool"  # it can't read what a tool returned
                and st.failures == 0 and not st.look and not st.steering and (st.low_told or not st.low)
                and st.chooser_streak < self.chooser_max_streak
                and obs.a11y_available and _actionable(obs) >= 2)

    def _chooser_image(self, st: _State, obs: Observation) -> bool:
        if obs.image is None:
            return False
        mode = self.cfg.observation.get("send_image", "auto")
        if mode == "never":
            return False
        if mode == "always":
            return True
        if mode == "on_change":
            return bool(obs.changed)
        return st.force_image or _actionable(obs) < 4

    def _chooser_question(self, st: _State, obs: Observation) -> _Question | None:
        """What the decision model is asked about this screen. None: the planner takes this turn."""
        if not self._chooser_ready(st, obs):
            return None
        opts = chooser.options(obs)
        if len(opts) < 2:
            return None
        state: Any = chooser.state_text(self._task, self.platform, obs, st.history, st.plan,
                                        int(self.cfg.observation.get("max_elements", 150)),
                                        "\n".join(filter(None, [self.wishes, prompts.app_rule(self.app_rules, obs)])))
        role = "chooser"
        prepared = None
        if self._chooser_image(st, obs):
            if self.router.first_available("chooser_vision") is not None:
                role = "chooser_vision"
            edge = min(1280, int(self.cfg.observation.get("max_edge", 1280)))
            quality = int(self.cfg.observation.get("quality", 70))
            frame = encode(obs.image, edge, "jpeg", quality)
            image = Image(frame.b64, frame.mime, frame.width, frame.height)
            prepared = (edge, quality, image)
            state = [state, {"type": "image_url", "image_url": {"url": f"data:{image.mime};base64,{image.data_b64}"}}]
        return _Question(role, state, chooser.questions(opts, obs, bool(st.history)), opts, prepared)

    def _beside(self) -> bool:
        """Ask the planner at the same moment? Most answers of the decision model are "not a click", and then the planner's is already
        on its way. Not with a planner on your own computer or a free one, whose requests are counted."""
        info, quick = self.router.first_available("planner"), self.router.first_available("chooser")
        plan = self.cfg.planner
        return (bool(plan.get("side_by_side", True)) and bool(plan.get("stream", True)) and info is not None and quick is not None
                and info.prompt_style == "json" and self.router.costs(info)
                and not self.cfg.providers.get(quick.provider, {}).get("local"))

    def _chooser_turn(self, st: _State, obs: Observation, capture_ms: float, ask: _Question) -> Any:
        """Ask the decision model which element to click. Returns _PLAN to hand the turn to the planner."""
        self._hud("thinking", "Looking…")
        t_req = time.monotonic()
        try:
            routed = self.router.decide(ask.role, ask.state, ask.questions, cancel=self.control.disturbed_event, timeout_s=CHOOSER_S)
        except Cancelled:
            return None
        except Exception as e:  # a failed chooser is never a failed task: the planner takes over
            st.logger.write(st.step, "error", message=f"chooser: {type(e).__name__}: {e}"[:300])
            return _PLAN
        pick = self._chooser_pick(st, obs, ask, routed)
        return self._take_pick(st, obs, capture_ms, pick, t_req) if isinstance(pick, dict) else _PLAN

    def _chooser_pick(self, st: _State, obs: Observation, ask: _Question, routed: Any) -> Any:
        """The click it is sure of; _PLAN: the planner decides; _LOOK: the last step seems to have failed, so the planner has to look."""
        d = routed.decision
        self._model = routed.info.ref
        self._log_model(st, "chooser", Response(text=json.dumps(d.answers)[:2000], provider=d.provider,
                                                model=d.model, usage=d.usage, latency_ms=d.latency_ms,
                                                served_by=d.served_by), routed.cost_usd, None)
        v = chooser.read(d, ask.options)
        thr = self.chooser_conf
        if v.worked is not None and v.worked < 0.4 and v.worked_conf >= thr:
            if st.history[-1].outcome in ("", "ok"):
                st.history[-1].outcome = "the screen suggests this did not work"
            st.force_image = True
            return _LOOK
        if v.done is not None and v.done >= 0.6 and v.done_conf >= thr:
            return _PLAN  # only the planner finishes a task (and writes the summary)
        if v.element is None or v.confidence < thr:
            return _PLAN
        el = next(e for e in ask.options.values() if e.id == v.element)
        if (el.role, el.label()) == st.chooser_last:
            return _PLAN  # the same pick twice in a row: let the planner look
        label = som._q(el.label() or el.role, 40)
        verb = "tap" if self.platform == "android" else "click"
        action = {"action": verb, "target": {"element": el.id}, "reason": f"{verb.capitalize()} {label}"}
        # The rule-based gate stays in charge: a pick it would stop, hand over or ask about goes to the planner,
        # so a decision model never proposes, let alone approves, a risky step.
        if self.gate.evaluate(action, obs).decision != "allow":
            st.logger.write(st.step, "gate", message="chooser pick needs a check; planner decides")
            return _PLAN
        return action

    def _take_pick(self, st: _State, obs: Observation, capture_ms: float, action: dict[str, Any], t_req: float) -> Any:
        el = next(e for e in obs.elements if e.id == action["target"]["element"])
        st.chooser_streak += 1
        st.chooser_steps += 1
        st.chooser_last = (el.role, el.label())
        return self._run_batch(st, obs, capture_ms, iter([(action, False)]), {"t_req": t_req, "ttft": None})

    def _planner_turn(self, st: _State, obs: Observation, capture_ms: float, ask: _Question | None = None,
                      *, prepared: tuple[int, int, Image] | None = None) -> _Finish | None:
        """ask: put this to the decision model at the same moment. A click it is sure of before the planner begins is taken."""
        before = (st.chooser_streak, st.chooser_last, st.force_image, st.saw_image, st.last_sent_sig, st.last_image_size, self.frames.last_hash)
        st.chooser_streak = 0
        if ask is None:                            # else its last click is still needed: the same one twice in a row isn't taken
            st.chooser_last = None
        info = self.router.first_available("planner")
        if info is None:
            return _Finish("error", "No model available. Run `jester doctor`.", False)
        send_image = self._want_image(st, obs, info)
        ctx = prompts.PromptContext(self._task, self.platform, obs, st.history,
                                    st.plan, st.steering, st.mode, send_image,
                                    int(self.cfg.observation.get("max_elements", 150)), max_batch=self.max_batch,
                                    memory=self._facts, skill=self._skill, tools=self._tools, results=st.results,
                                    thoughts=st.thoughts, kept=st.kept, wishes=self.wishes, app_rules=self.app_rules,
                                    own_prompts=self.own_prompts, low=st.low)
        images: list[Image] = []
        if ask is not None:
            prepared = ask.prepared
        if send_image:
            edge = int(info.max_image_edge or self.cfg.observation.get("max_edge", 1280))
            fmt = self.cfg.observation.get("format", "jpeg")
            quality = int(self.cfg.observation.get("quality", 70))
            if prepared and prepared[:2] == (edge, quality) and fmt == "jpeg":
                images = [prepared[2]]
            else:
                frame = encode(obs.image, edge, fmt, quality)
                images = [Image(frame.b64, frame.mime, frame.width, frame.height)]
            st.last_image_size = (images[0].width, images[0].height)
            self.frames.mark_sent(obs.frame_hash)
            st.last_sent_sig = (obs.app, _sig(obs))
        st.force_image = st.look = False
        st.saw_image = send_image
        messages = self._messages(info.prompt_style, ctx, images)
        self._model = info.ref
        self._hud("thinking", "Thinking…")
        t_req = time.monotonic()
        room = 3000 if self._tools else 900  # a tool may need a whole file's text as an argument
        stream = bool(self.cfg.planner.get("stream", True)) and info.prompt_style == "json"
        quick = None
        if ask is not None:
            asked = self.router.decide_beside(ask.role, ask.state, ask.questions, timeout_s=CHOOSER_S)

            def quick() -> Any:
                """The decision model's answer, once: a click, _LOOK, or None (it has none, or passes)."""
                got = asked.take()
                if isinstance(got, Exception):
                    st.logger.write(st.step, "error", message=f"chooser: {type(got).__name__}: {got}"[:300])
                pick = self._chooser_pick(st, obs, ask, got) if got is not None and not isinstance(got, Exception) else _PLAN
                return None if pick == _PLAN else pick
        try:
            if stream:
                rs = self.router.stream("planner", messages, max_tokens=room, json_mode=True,
                                        cancel=self.control.disturbed_event, quick=quick)
                info = rs.info
            else:
                routed = self.router.complete("planner", messages, max_tokens=room,
                                              json_mode=info.prompt_style == "json", cancel=self.control.disturbed_event)
                info = routed.info
        except Cancelled:
            return None
        except Overtaken as e:                     # as if the planner hadn't been asked: its answer is not read
            st.chooser_streak, st.chooser_last, force, st.saw_image, st.last_sent_sig, st.last_image_size, self.frames.last_hash = before
            if isinstance(e.by, dict):
                st.force_image = force
                return self._take_pick(st, obs, capture_ms, e.by, t_req)
            return self._planner_turn(st, obs, capture_ms, prepared=prepared)
        except BudgetExceeded as e:
            st.logger.write(st.step, "error", message=str(e))
            return _Finish("limit", "Stopped at the spending limit: " + str(e)[:200], False)
        except AllProvidersFailed as e:
            st.logger.write(st.step, "error", message=str(e))
            if e.wait_s is None or e.wait_s > 35 or st.waits >= len(self.model_waits):
                return _Finish("error", "All models failed: " + str(e)[:150], False)
            wait = max(e.wait_s, self.model_waits[st.waits])      # a busy model or a dropped connection: nothing was done yet
            st.waits, st.force_image = st.waits + 1, st.saw_image
            self._hud("thinking", f"The model doesn't answer. Trying again in {wait:.0f} s")
            self.control.sleep(wait)
            return None
        st.waits = 0
        st.chooser_last = None
        self._model = info.ref
        size = st.last_image_size or (obs.width, obs.height)
        st.low_told = bool(st.low)
        if st.steering:
            st.steering = []  # steering notes stay in the prompt until the model has seen them once

        if not stream:
            resp = routed.response
            self._log_model(st, "planner", resp, routed.cost_usd, None)
            items = self._parse_complete(st, obs, resp.text, info, size)
            if items is None:
                return None
            return self._run_batch(st, obs, capture_ms, iter(items), {"t_req": t_req, "ttft": resp.latency_ms})

        parser = BatchStreamParser()
        timing = {"t_req": t_req, "ttft": rs.ttft_ms}
        logged = False
        noted: Batch | None = Batch()              # what was remembered of this reply so far; None: all of it

        def actions() -> Any:
            nonlocal logged, noted
            try:
                for delta in rs:
                    for raw in parser.feed(delta):
                        if parser.emitted and parser.head is not None:  # now: the batch may end before the reply does
                            self._remember(st, obs, parser.head)
                            noted, parser.head = parser.head, None
                        yield raw, False
            except Cancelled:
                return
            except ProviderError as e:
                st.logger.write(st.step, "error", message=f"stream: {e}")
                if parser.emitted == 0:
                    st.failures += 1
                    st.history.append(prompts.Step({"action": "invalid"}, "the model connection failed"))
                    return
            if rs.response is not None:
                self._log_model(st, "planner", rs.response, rs.cost_usd, rs.ttft_ms)
                logged = True
            try:
                rest = parser.finish()
            except ParseError as e:
                if parser.emitted == 0:
                    st.failures += 1
                    st.history.append(prompts.Step({"action": "invalid"}, f"your reply was invalid: {e}"[:300]))
                    st.logger.write(st.step, "error", message=f"parse: {e}")
                return
            self._remember(st, obs, rest, noted)
            noted = None
            for raw in rest.actions:
                yield raw, False

        try:
            return self._run_batch(st, obs, capture_ms, actions(), timing)
        finally:
            rs.close(abort=self.control.stopped)
            if not logged and rs.response is not None:  # batch ended before the reply did
                self._log_model(st, "planner", rs.response, rs.cost_usd, rs.ttft_ms)
            if noted is not None and rs.response is not None and rs.response.text:   # its last words, after the actions
                try:
                    self._remember(st, obs, parse_batch(rs.response.text), noted)
                except ParseError:
                    pass

    def _remember(self, st: _State, obs: Observation, b: Batch, noted: Batch | None = None) -> None:
        """noted: what is remembered of this reply already."""
        if noted is not None:
            b = Batch([], *(new if not old else type(new)() for new, old in
                            ((b.plan, noted.plan), (b.thought, noted.thought), (b.facts, noted.facts))))
        if b.plan:
            st.plan = b.plan[:600]
        if b.thought:
            st.thoughts = [*st.thoughts, " ".join(b.thought.split())[:240]][-prompts.THOUGHTS:]
        if b.facts:
            said = [obs.window_title, *(t for e in obs.elements for t in (e.name, e.value, e.description)), self._task,
                    *(s.outcome for s in st.history), *(r.text for r in st.results.items)]
            now = kept.add(st.kept, b.facts, said)
            if now != st.kept:
                st.kept = now
                if self.on_kept is not None:
                    try:
                        self.on_kept(dict(now))
                    except Exception:  # a full disk must not stop the task
                        log.warning("couldn't save what was kept", exc_info=True)

    def _parse_complete(self, st: _State, obs: Observation, text: str, info: ModelInfo, size: tuple[int, int]
                        ) -> list[tuple[dict[str, Any], bool]] | None:
        try:
            if info.prompt_style == "json":
                b = parse_batch(text)
                self._remember(st, obs, b)
                return [(a, False) for a in b.actions]
            act = parse_action(text, platform=self.platform, prompt_style=info.prompt_style,
                               convention=info.coords, image_size=size)
            return [(act, True)]
        except ParseError as e:
            st.failures += 1
            st.history.append(prompts.Step({"action": "invalid"}, f"your reply was invalid: {e}"[:300]))
            st.logger.write(st.step, "error", message=f"parse: {e}")
            return None

    def _log_model(self, st: _State, role: str, resp: Any, cost: float | None, ttft: float | None) -> None:
        if resp.served_by:
            self._model = f"{resp.provider}:{resp.model} via {resp.served_by}"
        st.logger.write(st.step + 1, "model", model={
            "provider": resp.provider, "model": resp.model, "role": role, "served_by": resp.served_by,
            "tokens_in": resp.usage.tokens_in, "tokens_out": resp.usage.tokens_out, "cost_usd": cost,
            "latency_ms": round(resp.latency_ms, 1), "ttft_ms": round(ttft, 1) if ttft is not None else None},
            message=resp.text[:2000])
        self._check_cost()

    # ---------------------------------------------------------------- batches

    @staticmethod
    def _research_batch(items: Any):
        """Append a read only if a research plan ends with open. Never buffer a streamed action."""
        last = None
        for action, normalised in items:
            last = action
            yield action, normalised
        if last and (last.get("action") == "browser.open" or
                     (last.get("action") == "tool" and last.get("name") == "browser.open")):
            # The caller stops iterating after any failed or approval-gated tool.
            yield {"action": "tool", "name": "browser.read", "args": {}, "reason": "Read research page"}, False

    def _run_batch(self, st: _State, obs: Observation, capture_ms: float,
                   items: Any, timing: dict[str, Any] | None, trusted: bool = False) -> _Finish | None:
        """Run actions in order until the batch ends, something unexpected happens, or the task finishes.

        trusted: the local fast path's own sequence (e.g. scroll then done); a step with no visible effect
        does not abort it."""
        if timing is not None and self.platform == "browser" and getattr(self.device, "research_only", False):
            items = self._research_batch(items)
        batch_obs = cur = obs
        t_prev_end = timing["t_req"] if timing else time.monotonic()
        first = True
        count = 0
        for raw, normalised in items:
            t_ready = time.monotonic()
            if self.control.disturbed and not self.control.stopped:
                break       # you said something meanwhile: that comes first
            if timing is not None and count >= self.max_batch:
                st.logger.write(st.step, "error", message=f"batch longer than {self.max_batch}; rest dropped")
                break
            if not first:
                stop = self._between_steps(st)
                if isinstance(stop, _Finish):
                    return stop
                if self.control.paused:
                    break
                # Re-read the screen locally (no model call) and make sure the plan still fits it.
                prev_failures = st.failures
                cur, capture_ms = self._observe(st)
                if (st.failures > prev_failures or st.misread) and not trusted:
                    break  # the previous action had no visible effect: re-plan
                control = str(raw.get("action", "")).lower() in TERMINAL | {"wait", "tool"}
                if (cur.app != batch_obs.app and not trusted and not control
                        and not any(k in raw for k in ("target", "from", "to", "element"))):
                    # e.g. typing after a click that opened another app: where would the text go? Look again.
                    st.history.append(prompts.Step({"action": "look"}, "the app changed; looking again"))
                    break
                remapped = self._remap(raw, normalised, batch_obs, cur)
                if remapped is None:
                    st.history.append(prompts.Step({"action": "wait"},
                                                   "the screen changed; the rest of the plan was skipped"))
                    break
                raw = remapped
            st.step += 1
            count += 1
            if timing is not None:
                self._time(st.step, "model_ms", max(0.0, (t_ready - t_prev_end) * 1000))
                if first and timing.get("ttft") is not None:
                    self._time(st.step, "ttft_ms", float(timing["ttft"]))
            self._time(st.step, "capture_ms", capture_ms)
            # The first one was chosen on a screen that is as old as the model's answer: seconds.
            out = self._execute(st, raw, normalised, cur, stale=first and timing is not None)
            first = False
            t_prev_end = time.monotonic()
            if isinstance(out, _Finish) or out == _END:
                return out if isinstance(out, _Finish) else None
        return None

    def _remap(self, raw: dict[str, Any], normalised: bool, old: Observation, new: Observation
               ) -> dict[str, Any] | None:
        """Point element targets planned on `old` at the same elements on `new`. None if one is gone."""
        out = dict(raw)
        for k in ("target", "from", "to", "element", "element_id"):
            v = out.get(k)
            eid = None
            if isinstance(v, dict) and "element" in v:
                eid = v["element"]
            elif k in ("element", "element_id") and v is not None:
                eid = v
            elif k == "target" and isinstance(v, (int, str)) and str(v).strip("[#]").isdigit():
                eid = v
            if eid is None:
                continue
            try:
                new_id = rematch(int(str(eid).strip("[#]")), old, new)
            except ValueError:
                continue
            if new_id is None:
                return None
            out[k] = {"element": new_id} if isinstance(v, dict) or k == "target" else new_id
        return out

    # ---------------------------------------------------------------- one action

    def _still_there(self, st: _State, action: dict[str, Any], obs: Observation, approved: bool = False
                     ) -> tuple[dict[str, Any], Observation] | None:
        """Read the screen again and point the action at the same thing on it. None: it must not be done; the model looks again."""
        fresh, ms = self._observe(st)
        self._time(st.step, "capture_ms", ms)
        found, why = again.find(action, obs, fresh, approved)
        if found is None and why == "picture" and st.moved >= 2 and not approved:
            found = action             # a video, a game: it never stands still
        if found is None:
            self._not_there(st, action, again.WHY[why])
            return None
        return found, fresh

    def _not_there(self, st: _State, action: dict[str, Any], why: str) -> None:
        st.moved += 1
        if st.moved > 2:
            st.failures += 1
        st.force_image = True
        st.history.append(prompts.Step(action, f"not done: {why}. Look at the screen as it is now"))
        st.logger.write(st.step, "verify", result={"ok": False, "changed": True}, message=f"the screen changed before acting: {why}")

    def _execute(self, st: _State, raw: dict[str, Any], normalised: bool, obs: Observation, stale: bool = False) -> Any:
        logger, step = st.logger, st.step
        if normalised:
            action = raw
        else:
            called = str(raw.get("action", ""))
            if called in self._tools:  # {"action": "files.read", "path": …}: some models name the tool directly
                inner = raw["args"] if isinstance(raw.get("args"), dict) else \
                    {k: v for k, v in raw.items() if k not in ("action", "reason", "risk", "thought")}
                raw = {"action": "tool", "name": called, "args": inner,
                       **{k: raw[k] for k in ("reason", "risk") if k in raw}}
            try:
                action = normalise(raw, platform=self.platform)
            except ParseError as e:
                st.failures += 1
                st.history.append(prompts.Step({"action": str(raw.get("action", "invalid"))[:20]},
                                               f"invalid: {e}"[:300]))
                logger.write(step, "error", message=f"parse: {e}")
                return _END
        name = action["action"]
        kind = spec.actions()[name]["kind"]
        logger.write(step, "action", action=action)

        # ---- point mode never acts
        if st.mode == "point" and kind == "act":
            st.failures += 1
            st.history.append(prompts.Step(action, "not allowed in point mode: use point"))
            return _END

        # ---- control actions
        if name == "done":
            success = bool(action.get("success", True))
            # Jester's own fast path finishes with a known result (it opened the app it named): nothing to check
            check = success and st.mode == "act" and not raw.get("_local")
            verified = self._verify_done(st, action) if check else None
            if verified == "retry":
                return _END
            summary = action.get("summary", "")
            if st.misplaced:                      # never deleted by itself, so you must know it is there
                summary = f"{summary} (My first try saved it in the wrong folder; that file is still at {st.misplaced}.)".strip()
            return _Finish("done" if success else "failed", summary, success,
                           verified if isinstance(verified, bool) else None,
                           " ".join(str(action.get("evidence") or "").split()) if verified is True else "", plain=bool(raw.get("_local")))
        if name == "look":
            st.look = True
            st.history.append(prompts.Step(action, "screenshot attached next turn"))
            return _END
        if name == "ask_user":
            res = self._ask_user(action, logger, step)
            if res is None:
                return _Finish("stopped", "Stopped: waiting for you", False)
            st.history.append(prompts.Step(action, res))
            st.force_image = True
            return _END
        if name == "wait":
            self._hud_step(_status_text(action), "running")
            self._hud("acting", _status_text(action))
            self.control.sleep(action.get("ms", 1000) / 1000)
            st.history.append(prompts.Step(action, "waited"))
            return _NEXT

        if name == "tool":
            return self._tool(st, action)

        if stale and name != "note":
            now = self._still_there(st, action, obs)
            if now is None:
                return _END
            action, obs = now

        # ---- ground described targets (vision model), before the gate sees the action
        described = any("describe" in action[k] for k in ("target", "from", "to") if k in action)
        for k in ("target", "from", "to"):
            if k in action and "describe" in action[k]:
                t0 = time.monotonic()
                try:
                    action["described"], action[k] = action[k]["describe"], self._ground(st, action[k]["describe"], obs)
                except LookupError as e:
                    self._time(step, "ground_ms", (time.monotonic() - t0) * 1000)
                    st.failures += 1
                    st.force_image = True
                    st.history.append(prompts.Step(action, f"failed: {e}"))
                    return _END
                self._time(step, "ground_ms", (time.monotonic() - t0) * 1000)
        if any(k in action for k in ("target", "from", "to")):
            logger.write(step, "action", action=action, message="grounded")
        if described and name != "note":       # finding it took a model's answer too
            now = self._still_there(st, action, obs)
            if now is None:
                return _END
            action, obs = now

        # ---- a note on the screen: harmless, never gated, never waits
        if name == "note":
            return self._note(st, action, obs)

        if name == "type" and privacy.mark() in str(action.get("text") or ""):
            st.failures += 1
            st.history.append(prompts.Step(action, "not typed: “[hidden …]” stands for something Jester keeps from you. Change only the "
                                                   "part around it, or ask the user to do this step"))
            return _END
        if name == "type" and action.get("submit") and action.get("text"):
            return self._type_then_enter(st, action, obs)
        return self._act(st, action, obs)

    def _type_then_enter(self, st: _State, action: dict[str, Any], obs: Observation) -> Any:
        """Type, look again, then check Enter on its own: many apps show their Send button only once there is text,
        and the keyboard may be somewhere else by then."""
        risk = action.get("risk", "none") or "none"
        typing = {k: v for k, v in action.items() if k != "submit" and (k != "risk" or risk == "credential")}
        done = len(st.history)
        # In a terminal you are asked about the whole command first: without your OK, nothing is even typed.
        command = self.gate.is_terminal(obs)
        before = self.gate.terminal_line(obs) if command else None
        out = self._act(st, typing, obs, settle_s=min(self.settle_s, 0.25), judged=action if command else None)
        if isinstance(out, _Finish) or len(st.history) == done or st.history[-1].outcome != "ok":
            return out
        st.pending_verify = None  # what counts is what Enter does
        fresh, _ = self._observe(st)
        if fresh.app != obs.app:
            st.history[-1].outcome = "ok, but another app came to the front, so Enter was not pressed"
            st.force_image = True
            return _END
        field = target_element(obs, action.get("target"))
        if field is not None:
            again = rematch(field.id, obs, fresh)
            field = fresh.element(again) if again is not None else None
        if not command and self._misread(action, obs, fresh, strict=True):
            self.control.sleep(0.4)                  # a slow box may still be filling
            fresh, _ = self._observe(st)
            if shown := self._misread(action, obs, fresh, strict=True):
                self._note_misread(st, st.history[-1], shown, ", so Enter was not pressed")
                return _END
            again = rematch(target_element(obs, action["target"]).id, obs, fresh) if field is not None else None  # type: ignore[union-attr]
            field = fresh.element(again) if again is not None else None
        press = {"action": "type", "text": "", "submit": True, "reason": "Press Enter", **({"risk": risk} if risk != "none" else {})}
        approved = command and self._is_what_you_approved(action, before, self.gate.terminal_line(fresh))
        typed = st.history[-1]
        done = len(st.history)
        enter = self._act(st, press, fresh, typed_in=field, approved=approved)
        out = enter if out == _NEXT else _END if enter == _NEXT else enter  # you were asked about the text: look again
        if len(st.history) > done and st.history[-1].outcome == "ok":
            st.history.pop()       # for the model it was one step
            typed.action = action
        elif len(st.history) == done:
            typed.outcome = "ok, Enter not pressed"
        return out

    def _misread(self, action: dict[str, Any], before: Observation, now: Observation, strict: bool = False) -> str:
        """What the box shows, if it changed and hasn't got what was typed into it; else "". Read from the screen, not asked of
        the model. Only letters and digits count, so a box may format a number. `strict`: a beginning of it isn't enough."""
        if action.get("action") != "type" or not action.get("text") or before.app != now.app or self.gate.is_terminal(now):
            return ""
        old = target_element(before, action.get("target")) or before.focused()
        new = now.element(rematch(old.id, before, now) or -1) if old is not None else now.focused()
        if new is None or not new.editable or new.password or (old is not None and new.value == old.value):
            return ""
        typed = str(action["text"])
        want, got = (re.sub(r"[\W_]+", "", t.casefold()) for t in
                     (privacy.clean(typed) if self.cfg.observation.get("hide_sensitive", True) else typed, new.value))
        if action.get("clear") and old is not None and want in got:
            was, rest = re.sub(r"[\W_]+", "", old.value.casefold()), got.replace(want, "", 1)
            if len(rest) >= 3 and rest in was:                # it wasn't cleared: the old text is still there beside the new
                return new.value
        if len(want) < 2 or not got or want in got or (len(new.value) >= 200 and (want[:40] in got or want[-40:] in got)) \
                or (not strict and want.startswith(got)):
            return ""
        return new.value

    @staticmethod
    def _note_misread(st: _State, step: prompts.Step, shown: str, more: str = "") -> None:
        step.outcome = f"typed, but the box now shows “{' '.join(shown.split())[:80]}”, not your text{more}. Look, and correct it"
        st.force_image = st.misread = True
        st.logger.write(st.step, "verify", result={"ok": False, "changed": True}, message="the box doesn't show what was typed")

    def _repeat(self, st: _State, decision: GateDecision) -> str:
        """A warning for the card if this was already done, in this task or before it was cut off. "" if not."""
        for category, card, sure in reversed(st.done_ok):
            if (category, card) == (decision.category, decision.prompt):
                return "You already approved this once in this task" + (", and it was done" if sure else "; it may have worked") + \
                    ". Approve only if it should happen again."
        for d in reversed(self.earlier):
            if d.get("approved") == decision.category:
                return f"Before Jester was cut off, you approved “{str(d.get('did') or '')[:80]}”" + \
                    (", and it may have happened" if d.get("unsure") else ", and it was done") + ". Approve only if this is something else."
        return ""

    def _about_to(self, step: int, text: str, category: str) -> None:
        if category and self.on_intent is not None:
            try:
                self.on_intent(step, text, category)
            except Exception:  # a full disk must not stop the task
                log.debug("couldn't write the intent", exc_info=True)

    @staticmethod
    def _is_what_you_approved(action: dict[str, Any], before: tuple[str, bool] | None, now: tuple[str, bool] | None) -> bool:
        """Is the command at the prompt the one on the card? The screen may lag behind, so its start is enough; where
        the terminal can't be read, there is nothing to compare. Anything else, and you are asked again."""
        if now is None or not now[1]:
            return True
        there = before[0] if before is not None and before[1] and not action.get("clear") else ""
        return re.sub(r"\s", "", there + str(action["text"])).startswith(re.sub(r"\s", "", now[0]))

    def _act(self, st: _State, action: dict[str, Any], obs: Observation, *, typed_in: Element | None = None,
             settle_s: float | None = None, judged: dict[str, Any] | None = None, approved: bool = False) -> Any:
        """One action on the screen: the gate, your approval, then the device. `judged`: the whole of which this action
        is the first part, for the gate and the card. `approved`: you have already said yes to exactly this."""
        logger, step, name = st.logger, st.step, action["action"]
        # ---- gate
        last = self._last_act(st)
        how = getattr(self.device, "line_breaks", None)
        ways = {"typed_in": typed_in, "breaks": how(action) if how is not None and name == "type" else "enter"}
        whole = judged or action
        decision = GateDecision("allow") if approved else self.gate.evaluate(whole, obs, *last, **ways)
        if decision.decision == "allow" and not approved:
            # What you had to approve once is asked about again, even if the model now calls it harmless.
            for category in dict.fromkeys(c for c, _, _ in st.done_ok):
                as_before = self.gate.evaluate({**whole, "risk": category}, obs, *last, **ways)
                if as_before.decision == "approve" and any(d[:2] == (category, as_before.prompt) for d in st.done_ok):
                    decision = as_before
                    break
        risky = decision.decision != "allow" or action.get("risk", "none") not in ("none", None)
        details = decision.prompt if len(decision.prompt) > PILL_CHARS else ""  # the pill is short, its card isn't
        if decision.decision == "approve" and self.gate.orders:
            details = (f"{decision.prompt}\n\nCareful: text on the screen has tried to give Jester orders "
                       f"(“{self.gate.orders[:60]}”). Approve only what you asked for.")
        if decision.decision == "approve" and (twice := self._repeat(st, decision)):
            details = f"{details or decision.prompt}\n\n{twice}"
        closes = closing.what(action, obs)
        nameless = None
        if decision.decision == "allow" and not approved:
            nameless = self._one_more(st, action, closes) if closes and st.closed else self._nameless(st, action, obs)
            if nameless is None and closes and self.ask_closing:
                nameless = GateDecision("approve", "other", "another program's task closes something", f"Close this {closes}? Work that isn't saved may be lost.")
            if nameless is None and self.ask_act and name in _DOES:
                nameless = GateDecision("approve", "other", "another program asks for it", self.ask_act)
        self.ask_act = "" if name in _DOES else self.ask_act
        if nameless == _END:
            return _END
        stop = self._gated(st, action, nameless or decision, details)
        if stop is not None:
            return stop
        approved_as = decision.category if decision.decision == "approve" else ""

        # ---- act / point
        try:
            points = {k: resolve(action[k], obs) for k in ("target", "from", "to") if k in action}
        except LookupError as e:
            st.failures += 1
            st.history.append(prompts.Step(action, f"failed: {e}"))
            return _END
        text = _status_text(action)
        if name == "point":
            p = points["target"]
            self._hud("pointing", action.get("label", text),
                      point={"x": p[0], "y": p[1], "label": action.get("label", ""),
                             "shape": action.get("shape", "circle")})
            if not self.ui.point(p, action.get("label", ""), action.get("shape", "circle"), self.control):
                return _Finish("stopped", "Stopped", False)
            st.history.append(prompts.Step(action, "shown to the user"))
            st.force_image = True
            return _END

        self._hud_step(text, "running")
        cursor = {"x": points["target"][0], "y": points["target"][1], "click": True} if "target" in points else None
        self._hud("acting", text, **({"cursor": cursor} if cursor else {}))
        waited = self.control.held
        self.control.wait_hold()  # you are speaking: hear you out before the next click
        ready = getattr(self.device, "make_ready", None)
        waited = bool(ready is not None and ready(action)) or waited      # you had the mouse: the screen is as you left it
        if self.control.stopped or self.control.paused:
            return _END  # never act after a stop/takeover that arrived while we were deciding
        asked = decision.decision == "approve" or nameless is not None
        if asked or waited:
            # Even a quick yes takes a second. What you approved must still be what is there.
            now = self._still_there(st, action, obs, approved=asked)
            if now is None:
                self._hud_step(text, "failed")
                return _END
            action, obs = now
            verdict = self.gate.evaluate({**(judged or {}), **action, **({"submit": True} if judged else {})}, obs, *last, **ways)
            if not approved and (verdict.decision, verdict.prompt) != (decision.decision, decision.prompt):
                self._not_there(st, action, "the screen changed, and it would do something else now")
                self._hud_step(text, "failed")
                return _END
            try:
                points = {k: resolve(action[k], obs) for k in points}
            except LookupError as e:
                st.failures += 1
                st.history.append(prompts.Step(action, f"failed: {e}"))
                return _END
            if self.control.stopped or self.control.paused:
                return _END
        st.moved = 0
        if name in _DOES:
            st.before = _said_there(obs)
            if approved_as:
                st.before_weighty = st.before
        self._about_to(step, text, approved_as)
        t0 = time.monotonic()
        if name != "wait":
            self._moments.mark("act", t0)
        try:
            result = self.device.perform({**action, "breaks": decision.breaks} if decision.breaks else action, points)
        except Exception as e:  # device errors become failed steps, not crashes
            log.exception("perform failed")
            result = ActionResult(False, str(e)[:200])
        action_ms = (time.monotonic() - t0) * 1000
        if result.ok and result.data.get("window"):
            self._moments.mark("window")
        self._time(step, "action_ms", action_ms)
        logger.write(step, "action", action=action, result={"ok": result.ok, "error": result.error},
                     duration_ms=round(action_ms, 1))
        if not result.ok:
            st.failures += 1
            self._hud_step(text, "failed")
            st.history.append(prompts.Step(action, f"failed: {result.error}" + (UNSURE if approved_as else "")))
            if approved_as:
                st.done_ok.append((approved_as, decision.prompt, False))
            st.force_image = True
            return _END
        if self.on_cursor is not None and (point := points.get("target") or points.get("to")) is not None:
            # Only after the device accepted the action, with revalidated coordinates.
            try:
                self.on_cursor(point, obs.width, obs.height)
            except Exception:
                log.debug("cursor display unavailable", exc_info=True)
        if approved_as:
            st.done_ok.append((approved_as, decision.prompt, True))
            st.ok_step = step
        el = target_element(obs, action.get("target")) if name != "drag" else None
        st.history.append(prompts.Step(action, CLOSED.format(closes) if closes else "ok", el.label()[:60] if el is not None and not el.password else ""))
        if closes:
            st.closed.append((closes, step))
        if self.on_checkpoint is not None:
            try:
                self.on_checkpoint(step, text, approved_as)
            except Exception:  # a full disk must not stop the task
                log.debug("checkpoint failed", exc_info=True)
        acted_at = time.monotonic()
        # Background tabs have no screenshot. Scrolling can move text behind the
        # same fixed controls. The extension measures the actual scroll offsets.
        scrolled = name == "scroll" and self.platform == "browser" and result.data.get("scrolled") is True
        if spec.actions()[name].get("expects_change") and not scrolled:
            st.pending_verify = (step, action, acted_at)
        else:
            st.failures = 0
        self.control.sleep(self.settle_s if settle_s is None else settle_s)
        return _END if risky else _NEXT

    @staticmethod
    def _last_act(st: _State) -> tuple[dict[str, Any] | None, str]:
        """The last action that touched the screen, and what its target was called."""
        for past in reversed(st.history):
            if past.action.get("action") not in ("look", "note", "wait", "tool") and not past.outcome.startswith("blocked"):
                return past.action, past.label
        return None, ""

    def _nameless(self, st: _State, action: dict[str, Any], obs: Observation) -> Any:
        """A button without any words (an icon font, an unnamed picture): the model must see it before it presses it, once
        per button. When no screenshot can go to it, you are asked instead: _END, a decision to ask you, or None."""
        el = target_element(obs, action.get("target")) if "target" in action and "x" not in action["target"] else None
        if action["action"] not in ("click", "tap", "long_press") or el is None or st.saw_image or \
                el.role not in ("button", "image_button", "image") or not says_nothing(el.label()):
            return None
        sig = (obs.app, el.role, el.bounds)
        if sig in st.looked:
            return None
        st.looked.add(sig)
        info = self.router.first_available("planner")
        if obs.image is not None and self.cfg.observation.get("send_image", "auto") != "never" and info is not None and info.vision:
            st.force_image = True
            st.history.append(prompts.Step(action, "not pressed yet: this button has no name. Look at it in the screenshot; if it "
                                                   "is the right one, press it and say in the reason what it shows"))
            return _END
        return GateDecision("approve", "other", "a button without a name", "This button has no name. Press it?", el)

    def _one_more(self, st: _State, action: dict[str, Any], kind: str) -> Any:
        """Another tab or window is about to be closed: None if your words ask for it, _END when they ask for fewer, else a
        decision to ask you. The next tab looks just like the one that was to go, and a model can take it for that."""
        want = closing.asked(self.gate.scope or "")
        if want == closing.MANY or len(st.closed) < want:
            return None
        before, at = st.closed[-1]
        unsure = st.no_change is not None and st.no_change[0] == at       # nothing was seen to happen: it may still be there
        if want and before == kind and not unsure:
            st.failures += 1
            st.history.append(prompts.Step(action, KEPT_OPEN.format(kind)))
            st.logger.write(st.step, "gate", gate={"decision": "block", "category": "other", "reason": f"another {kind} than the user asked for"})
            return _END
        return GateDecision("approve", "other", f"closes another {kind}", f"Close another {kind}? " + (
            "The one before may be closed already." if unsure else "Jester has closed one already."))

    def _gated(self, st: _State, action: dict[str, Any], decision: GateDecision, details: str = "") -> Any:
        """Carry out the gate's decision: None to go ahead, else what ends the batch (or the task)."""
        logger, step = st.logger, st.step
        if decision.decision == "block":
            st.failures += 1
            st.history.append(prompts.Step(action, f"blocked: {decision.reason}"))
            logger.write(step, "gate", gate={"decision": "block", "category": decision.category,
                                             "reason": decision.reason})
            return _END
        if decision.decision == "handoff":
            self._hud("paused", decision.prompt, buttons=["resume", "stop"])
            t0 = time.monotonic()
            ok = self.ui.handoff(decision.prompt, self.control)
            self.cards.append((decision.category, time.monotonic() - t0))
            logger.write(step, "gate", gate={"decision": "handoff", "category": decision.category,
                                             "reason": decision.reason, "approved": ok})
            if not ok:
                return _Finish("stopped", "Stopped: this step needs you", False)
            st.history.append(prompts.Step(action, prompts.DONE_BY_USER))
            st.force_image = True
            return _END
        if decision.decision == "approve" and self.routine and self.gate.routine(decision):
            logger.write(step, "gate", gate={"decision": "allow", "category": decision.category, "reason": "routine, under full access"})
            return None
        if decision.decision == "approve":
            timeout = float(self.cfg.safety.get("approval_timeout_s", 5))
            timeout = max(timeout, self.card_s)
            if details:  # more to read than the pill can show: the card has it all, with time to read it
                timeout = max(timeout, 20.0)
            self._hud("approval", decision.prompt, buttons=["approve", "cancel"], **({"reply": details} if details else {}),
                      approval={"prompt": decision.prompt, "category": decision.category,
                                "timeout_ms": max(1000, int(timeout * 1000))})
            t0 = time.monotonic()
            approved = bool(self.ui.approve(decision.prompt, decision.category, timeout, self.control))
            self.cards.append((decision.category, time.monotonic() - t0))
            logger.write(step, "gate", gate={"decision": "approve", "category": decision.category,
                                             "reason": decision.reason, "approved": approved})
            if details:
                self._hud("thinking", "", reply="")
            if not approved and self.control.stopped:
                return _Finish("stopped", "Stopped by you", False)
            if not approved:
                return _Finish("cancelled", f"Cancelled: you did not approve “{decision.prompt}”", False)
        return None

    def _tool(self, st: _State, action: dict[str, Any]) -> Any:
        """Use a tool (a file, an MCP connection, the browser). Its answer is on the planner's next turn."""
        logger, step = st.logger, st.step
        name, args = action["name"], action["args"]
        tool = self._tools.get(name)
        wrong = tools.missing(tool, args) if tool is not None else \
            f"there is no tool {name!r}" + (f"; use one of: {', '.join(self._tools)}" if self._tools else "")
        if wrong or tool is None:
            st.failures += 1
            st.history.append(prompts.Step(action, f"failed: {wrong}"[:400]))
            return _END
        ask = tool.check(args)
        decision = self.gate.evaluate_tool(action, ask)
        if ask is not None and decision.decision == "approve" and decision.prompt in self.agreed:
            decision = replace(decision, decision="allow")
        weighty = decision.category if decision.decision == "approve" else ""
        twice = self._repeat(st, decision) if weighty else ""
        stop = self._gated(st, action, decision, decision.prompt + tools.details(args) + (f"\n\n{twice}" if twice else ""))
        if stop is not None:
            return stop
        text = _status_text(action)
        self._hud_step(text, "running")
        self._hud("acting", text)
        self.control.wait_hold()
        if self.control.stopped or self.control.paused:
            return _END
        self._about_to(step, text, weighty)
        self.places.add(f"tool:{name}")
        t0 = time.monotonic()
        try:
            got, ok = str(tool.run(args, self.control.stop_event)), True
        except tools.ToolError as e:
            got, ok = str(e), False
        except Exception as e:  # a broken tool is a failed step, not a crash
            log.exception("tool failed")
            got, ok = f"{type(e).__name__}: {e}"[:300], False
        ms = (time.monotonic() - t0) * 1000
        self._time(step, "action_ms", ms)
        logger.write(step, "action", action=action, duration_ms=round(ms, 1),
                     result={"ok": ok, "error": None if ok else got[:300]}, message=f"{name}: {len(got)} characters")
        if self.control.stopped:
            return _END
        if self.cfg.observation.get("hide_sensitive", True):
            got = privacy.clean(got)
        st.results.add(tools.Result(name, tools.brief(args), got, ok))
        if weighty:
            st.done_ok.append((weighty, decision.prompt, ok))
        if not ok:
            st.failures += 1
            self._hud_step(text, "failed")
            st.history.append(prompts.Step(action, f"failed: {got[:200]}" + (UNSURE if weighty else "")))
            return _END
        st.failures = 0
        st.history.append(prompts.Step(action, "ok, see Tool results"))
        if self.on_checkpoint is not None:
            try:
                self.on_checkpoint(step, text, decision.category if decision.decision == "approve" else "")
            except Exception:
                log.debug("checkpoint failed", exc_info=True)
        return _NEXT if tool.writes and decision.decision == "allow" else _END

    def _note(self, st: _State, action: dict[str, Any], obs: Observation) -> str:
        note: dict[str, Any] = {"text": str(action.get("text", ""))[:300]}
        if "target" in action:
            try:
                x, y = resolve(action["target"], obs)
            except LookupError:
                pass  # the words still help without the mark
            else:
                note.update(x=x, y=y, shape=action.get("shape", "circle"))
        extra: dict[str, Any] = {"note": note}
        if action.get("clear"):
            extra["clear_notes"] = True
        self._hud("acting", _status_text(action) if action.get("reason") else "Showing you", **extra)
        st.logger.write(st.step, "action", action=action, result={"ok": True})
        st.history.append(prompts.Step(action, "shown on the screen"))
        return _NEXT

    def _ground(self, st: _State, description: str, obs: Observation) -> dict[str, float]:
        """Ask the grounder chain where a described element is. Returns {"x", "y"} fractions."""
        if obs.image is None:
            raise LookupError("no screenshot to find it on")
        chain = self.cfg.chain("grounder")
        if not chain:  # fall back to planner models that can point
            chain = [(p, m) for p, m in self.cfg.chain("planner")
                     if (i := self.cfg.model_info(p, m)).vision and i.coords != "none"]
        if not chain:
            raise LookupError("no grounder model is configured (roles.grounder)")
        self._hud("thinking", "Looking for it…")
        errors = []
        for pid, model in chain:
            info = self.cfg.model_info(pid, model)
            if not info.vision:
                continue
            try:
                if not self.router.allowed(chain, info.ref, self.control.stop_event):
                    errors.append(f"{info.ref}: another company, and you didn't allow that")
                    continue
            except Cancelled:
                raise LookupError("stopped") from None
            edge = int(info.max_image_edge or self.cfg.observation.get("max_edge", 1280))
            frame = encode(obs.image, edge, self.cfg.observation.get("format", "jpeg"),
                           int(self.cfg.observation.get("quality", 70)))
            size = (frame.width, frame.height)
            prompt = grounder_prompt(description, info, self.platform, size)
            msgs = [Message("user", prompt, [Image(frame.b64, frame.mime, frame.width, frame.height)])]
            try:
                routed = self.router.complete("grounder", msgs, max_tokens=200,
                                              json_mode=info.prompt_style == "json",
                                              cancel=self.control.stop_event, chain=[(pid, model)])
            except AllProvidersFailed as e:
                errors.append(str(e)[:120])
                continue
            except Cancelled:
                raise LookupError("stopped") from None
            self._log_model(st, "grounder", routed.response, routed.cost_usd, None)
            try:
                pt = parse_point(routed.response.text, routed.info.coords, size)
            except (ParseError, ValueError) as e:
                errors.append(f"{info.ref}: {e}")
                continue
            if pt is None:
                raise LookupError(f"could not find “{description[:60]}” on screen")
            key = " ".join(description.lower().split())
            again = key in st.grounded
            st.grounded.add(key)
            if self._should_zoom(obs.image.size, size, again):
                pt = self._zoom(st, description, obs, pt, (pid, model), edge) or pt
            return {"x": round(pt[0], 4), "y": round(pt[1], 4)}
        raise LookupError("grounding failed: " + "; ".join(errors)[:200] if errors else "no vision grounder available")

    def _may_leave(self, home: str, to: str) -> bool:
        """The company you chose can't do it. May the rest of this task go to the next one in your list? Only your click says yes."""
        from .catalogue import provider_name
        a, b = (provider_name(p, self.cfg.providers.get(p)) for p in (home, to))
        gets = "what you asked and what is on the screen" + ("" if self.cfg.observation.get("send_image") == "never" else ", also as a picture")
        prompt = f"{a} can't do this right now. Send the rest of this task to {b}? It then gets {gets}."
        timeout = max(20.0, float(self.cfg.safety.get("approval_timeout_s", 5)))
        self._hud("approval", prompt, buttons=["approve", "cancel"],
                  approval={"prompt": prompt, "category": "other_company", "timeout_ms": int(timeout * 1000)})
        t0 = time.monotonic()
        ok = bool(self.ui.approve(prompt, "other_company", timeout, self.control))
        self.cards.append(("other_company", time.monotonic() - t0))
        self._hud("thinking", "")
        return ok

    def _should_zoom(self, source: tuple[int, int], sent: tuple[int, int], again: bool) -> bool:
        """A second, zoomed look costs one more grounder call: take it when the screenshot was shrunk to half
        size or less (small targets on 1440p/4K screens), or when the planner asks for the same target again
        (the first try probably missed)."""
        mode = self.cfg.observation.get("zoom", "auto")
        if mode == "off":
            return False
        if mode == "always":
            return True
        return max(source) / max(1, max(sent)) >= ZOOM_MIN_SHRINK or again

    def _zoom(self, st: _State, description: str, obs: Observation, pt: tuple[float, float],
              ref: tuple[str, str], edge: int) -> tuple[float, float] | None:
        """Ask the same grounder again on a crop around its first answer, sent at (near) full resolution.
        Returns the refined point in fractions of the whole screen, or None to keep the first one."""
        img = obs.image
        assert img is not None
        box = zoom_box(img.size, pt, edge)
        if box is None:
            return None
        x0, y0, x1, y1 = box
        crop = encode(img.crop(box), edge, self.cfg.observation.get("format", "jpeg"),
                      int(self.cfg.observation.get("quality", 70)))
        info = self.cfg.model_info(*ref)
        size = (crop.width, crop.height)
        msgs = [Message("user", grounder_prompt(description, info, self.platform, size),
                        [Image(crop.b64, crop.mime, crop.width, crop.height)])]
        try:
            routed = self.router.complete("grounder", msgs, max_tokens=200, json_mode=info.prompt_style == "json",
                                          cancel=self.control.stop_event, chain=[ref])
            self._log_model(st, "grounder", routed.response, routed.cost_usd, None)
            zp = parse_point(routed.response.text, routed.info.coords, size)
        except (AllProvidersFailed, Cancelled, ParseError, ValueError) as e:
            log.debug("zoom skipped: %s", e)
            return None
        if zp is None:  # not in the crop: the first answer was far off; keep it rather than guess
            return None
        w, h = img.size
        return ((x0 + zp[0] * (x1 - x0)) / w, (y0 + zp[1] * (y1 - y0)) / h)

    # ---------------------------------------------------------------- pieces

    def _messages(self, style: str, ctx: prompts.PromptContext, images: list[Image]) -> list[Message]:
        if style == "uitars":
            return [Message("system", prompts.uitars_prompt(ctx)),
                    Message("user", "Current screenshot:" if images else "(screen unchanged)", images)]
        if style == "autoglm":
            return [Message("user", prompts.autoglm_prompt(ctx), images)]
        return [Message("system", prompts.system_prompt(ctx), cache=True),
                Message("user", prompts.actor_prompt(ctx), images)]

    def _ask_user(self, action: dict[str, Any], logger: StepLogger, step: int) -> str | None:
        kind = action.get("kind", "question")
        q = action.get("question", "")
        if kind in ("credential", "takeover"):
            prompt = q or "Please do this step yourself, then press Resume."
            self._hud("paused", prompt, buttons=["resume", "stop"])
            t0 = time.monotonic()
            ok = self.ui.handoff(prompt, self.control)
            self.cards.append((kind, time.monotonic() - t0))
            logger.write(step, "user", message=f"handoff ({kind}): {'resumed' if ok else 'stopped'}")
            return prompts.DONE_BY_USER if ok else None
        self._hud("paused", q, buttons=["stop"])
        t0 = time.monotonic()
        answer = self.ui.ask(q, self.control)
        self.cards.append(("question", time.monotonic() - t0))
        logger.write(step, "user", message=f"asked: {q}")
        if answer is None:
            return None
        self.gate.widen(answer)
        return f"the user answered: {answer}"
