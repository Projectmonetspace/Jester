"""Your computer and your phone as one: tasks, answers, memory, files and news go both ways over the link (peer.py).

- "On my phone, …" runs there, with the phone's own models, limits and safety gate. Here it counts as a background
  task: the pill tells how it goes, and Esc twice stops it.
- A task from the phone takes this screen once it is free, like a scheduled one.
- What a task asks can be answered on either device: whichever you answer first counts. An approval is always a real
  click or tap of yours, is tied to that one question, and runs out like any other.
- "Continue this on my phone" stops the task here and hands over your words with what was already done.
- News (a reminder, a scheduled task that finished or asks something) goes to the phone too, if you aren't here.
"""
from __future__ import annotations

import json
import logging
import math
import os
import queue
import re
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

from jester_core import devices, kept, vault
from jester_core.history import History, days, may_store
from jester_core.loop import AgentControl, TaskResult
from jester_core.memory import Memory
from jester_core.paths import data_dir
from jester_core.tools import Tool, ToolError
from jester_core.tools.files import SECRET_NAMES
from jester_core.usage import UsageTracker

from . import scheduler
from .peer import Peers

if TYPE_CHECKING:
    from .background import BackgroundInteraction, Job
    from .runner import Session

log = logging.getLogger(__name__)
AWAY_S = 90.0             # nothing touched for this long: you may not be at the computer
DOING_S = 0.7             # how often the other device hears what a task is doing
FILE_KEEP_S = 86400.0     # a file waits this long for the phone to come back
MAX_WAITING = 10
CAN_ANSWER = {"approve": {"approve", "cancel"}, "handoff": {"resume", "stop"}, "ask": {"answer", "stop"}}


def outbox() -> Path:
    return data_dir() / "outbox"


def queue_file(path: Path, to: str = "") -> None:
    """Leave a file for the phone. The open app picks it up, also when the command line put it there."""
    d = outbox()
    d.mkdir(parents=True, exist_ok=True)
    name = f"{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    tmp = d / f"{name}.tmp"
    tmp.write_text(json.dumps({"path": str(path), "to": to, "at": time.time()}), encoding="utf-8")
    tmp.replace(d / f"{name}.json")


def received() -> Path:
    env = os.environ.get("JESTER_DOWNLOADS")
    return Path(env) if env else Path.home() / "Downloads" / "Jester"


def safe_name(name: Any) -> str:
    """A plain file name, whatever the other side called it: no folders, nothing hidden, nothing Windows reserves."""
    t = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", str(name or "")).strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", t):
        t = "_" + t
    stem, dot, ext = t.rpartition(".")
    t = f"{stem[:150]}.{ext[:20]}" if dot and stem else t[:150]
    return t or "file"


def free_path(folder: Path, name: str) -> Path:
    p, n = folder / name, 1
    while p.exists():
        n += 1
        p = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
    return p


def find_file(what: str, folders: list[Path]) -> Path | None:
    """The file you mean: a path, the latest download, or the best match by name in your folders."""
    p = Path(what.strip("\"'")).expanduser()
    if p.is_absolute() and p.is_file():
        return p
    m = re.fullmatch(r"(?:the |my )?(?:last|latest|newest|most recent) (download(?:ed file)?|file|screenshot|photo|picture|pdf)", what, re.I)
    want = [] if m else [w for w in re.split(r"[\s_]+", what.lower()) if w not in ("the", "my", "file", "called", "named")]
    kinds = {"screenshot": (".png", ".jpg"), "photo": (".jpg", ".jpeg", ".png", ".heic", ".webp"),
             "picture": (".jpg", ".jpeg", ".png", ".heic", ".webp"), "pdf": (".pdf",)}.get(m[1].lower() if m else "", ())
    if not m and not want:
        return None
    best: tuple[tuple[int, float], Path] | None = None
    seen = 0
    for folder in folders:
        for at, dirs, names in os.walk(folder):
            depth = len(Path(at).relative_to(folder).parts)
            dirs[:] = [] if depth >= 4 or m else [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            for n in names:
                seen += 1
                f = Path(at) / n
                low = n.lower()
                if n.startswith(".") or n.endswith((".part", ".crdownload", ".tmp")) or any(f.match(s) for s in SECRET_NAMES):
                    continue
                if (kinds and f.suffix.lower() not in kinds) or (m and m[1].lower() == "screenshot" and "screen" not in low):
                    continue
                if not all(w in low for w in want):
                    continue
                exact = 2 if low == what.lower() else 1 if Path(low).stem == what.lower() else 0
                try:
                    key = (exact, f.stat().st_mtime)
                except OSError:
                    continue
                if best is None or key > best[0]:
                    best = (key, f)
            if seen > 50_000:
                break
    return best[1] if best else None


# ------------------------------------------------------------------------------ asking you on the phone

class RemoteAsk:
    """What a task on this computer shows and asks, on the phone too. Used by the loop's Interaction."""

    def __init__(self, tog: Together, who: str, task_id: str, title: str, live: bool) -> None:
        self.tog, self.who, self.id, self.title = tog, who, task_id, title
        self.live = live              # the phone sent this task: it hears everything. Else only what you'd miss
        self._put: Callable[[str, str], None] | None = None
        self._q = self._kind = ""
        self._details = ""
        self._said, self._said_at = "", 0.0

    def hud(self, state: dict[str, Any]) -> None:
        self._details = str(state.get("reply") or "")
        text = str(state.get("text") or "")
        if self.live and state.get("state") in ("thinking", "acting") and text and text != self._said \
                and time.monotonic() - self._said_at >= DOING_S:
            self._said, self._said_at = text, time.monotonic()
            self.tog.peers.send(self.who, {"t": "state", "id": self.id, "state": "running", "text": text[:160]})

    def asking(self, kind: str, prompt: str, category: str, limit_s: float | None, put: Callable[[str, str], None]) -> None:
        if not self.live and not self.tog.away():
            return
        if kind == "approve" and not self.tog.setting("approve_from_phone"):
            self.tog.peers.send(self.who, {"t": "note", "title": "Your computer needs you", "text": prompt[:300]}, keep_s=600)
            return
        left = min(limit_s or 600.0, float(devices.rules()["answer_s"]))
        self._q, self._kind, self._put = secrets.token_hex(6), kind, put
        self.tog.asks[self._q] = self
        self.tog.peers.send(self.who, {"t": "ask", "id": self.id, "q": self._q, "kind": kind, "task": self.title[:300],
                                       "prompt": prompt[:600], "category": category, "details": self._details[:1500],
                                       "left_s": int(left)}, keep_s=left)

    def settled(self) -> None:
        q, self._q, self._put = self._q, "", None
        if q:
            self.tog.asks.pop(q, None)
            waited = self.tog.peers.drop_kept(self.who, lambda m: m.get("q") == q)
            # Never sent: never mind. Sent, but the phone's "got it" isn't here yet: it still has to hear that this is over.
            if not waited or self.tog.peers.connected(self.who):
                self.tog.peers.send(self.who, {"t": "asked", "id": self.id, "q": q}, keep_s=600)

    def answer(self, who: str, msg: dict[str, Any]) -> None:
        kind, put = str(msg.get("kind") or ""), self._put
        if who == self.who and put is not None and msg.get("q") == self._q and kind in CAN_ANSWER.get(self._kind, ()):
            put(kind, str(msg.get("text") or "")[:4000])


class _Also:
    """`with also(remote, …):` the phone shows the question while this computer waits for the answer."""

    def __init__(self, remote: RemoteAsk | None, *args: Any) -> None:
        self.remote, self.args = remote, args

    def __enter__(self) -> None:
        if self.remote is not None:
            self.remote.asking(*self.args)

    def __exit__(self, *exc: Any) -> None:
        if self.remote is not None:
            self.remote.settled()


also = _Also


# ------------------------------------------------------------------------------ tasks

@dataclass
class There:
    """A task of ours that runs on a phone."""

    id: str
    who: str
    ui: BackgroundInteraction
    box: queue.Queue[dict[str, Any]] = field(default_factory=queue.Queue)
    external: bool = False
    q: str = ""               # the question that is open now


@dataclass
class Here:
    """A task from a phone that runs on this computer."""

    id: str
    who: str
    text: str
    done: list[Any]
    kept: dict[str, str] = field(default_factory=dict)      # exact values the phone had kept (kept.py)
    since: float = field(default_factory=time.monotonic)
    said: str = ""
    job: Job | None = None


@dataclass
class Incoming:
    path: Path
    name: str
    size: int
    f: BinaryIO
    got: int = 0
    bad: str = ""


class Together:
    def __init__(self, session: Session, peers: Peers) -> None:
        self.session, self.peers = session, peers
        self.asks: dict[str, RemoteAsk] = {}
        self._there: dict[str, There] = {}
        self._waiting: list[Here] = []
        self._active: dict[str, Here] = {}
        self._known: list[str] = []            # task ids seen: a task is taken once
        self._files: dict[tuple[str, str], Incoming] = {}
        self._sending: dict[str, tuple[str, Path, str]] = {}   # file id -> outbox entry, file, phone
        self._shared: dict[str, Any] = {}      # what the phones know of the memory …
        self._sent: dict[str, Any] = {}        # … and what they were told last
        self._mem_at = 0.0
        self._history: dict[str, Any] = {}        # which exchanges and deletions each phone was told last (no words)
        self._history_at: Any = None
        self._takes: dict[str, int] = {}          # the phones that said they want what you asked: in which connection
        self.conversation = None
        self.hands: Callable[[str, dict[str, Any]], None] | None = None
        self._born = time.monotonic()
        self._locked: tuple[float, bool] = (0.0, False)
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.on_change: Callable[[], None] = lambda: None
        peers.on_message = self._message
        peers.on_chunk = self._chunk
        peers.on_connect = self._connected
        peers.on_change = self._changed

    # ---------------------------------------------------------------- life

    def start(self) -> None:
        """Listen for the phones you have paired. With none, nothing is opened."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="jester-together", daemon=True)
            self._thread.start()
        if self.peers.phones:
            self.peers.start()

    def close(self) -> None:
        self.clear_conversation()
        self._stop.set()
        self._wake.set()
        self.peers.stop()

    def setting(self, name: str) -> bool:
        return bool(self.session.cfg.devices.get(name, True))

    def away(self) -> bool:
        """You don't seem to be at the computer."""
        if self.locked():
            return True
        try:
            return self.session.guard.listening and time.monotonic() - max(self._born, self.session.device.injected.user_at) > AWAY_S
        except AttributeError:
            return False

    def locked(self) -> bool:
        at, was = self._locked
        if time.monotonic() - at > 4:
            was = scheduler.screen_locked()
            self._locked = (time.monotonic(), was)
        return was

    def open_conversation(self, who):
        from .conversation import Conversation
        with self._lock:
            if not who or not self.peers.connected(who) or not self.session.free() or self.locked():
                return None
            self.conversation = Conversation(who, self.peers.send)
            self.conversation.begin()
            return self.conversation

    def clear_conversation(self, current=None, *, tell=True):
        with self._lock:
            if self.conversation and (current is None or current is self.conversation):
                self.conversation.close(tell)
                self.conversation = None

    def _changed(self) -> None:
        with self._lock:
            if self.conversation and not self.peers.connected(self.conversation.who):
                self.clear_conversation(tell=False)
            for key in [k for k in self._files if not self.peers.connected(k[0])]:
                self._drop(self._files.pop(key))
            self._sending = {f: v for f, v in self._sending.items() if self.peers.connected(v[2])}
        self._wake.set()
        self.on_change()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.look()
            except Exception:
                log.exception("devices")
            self._wake.wait(0.3 if self._waiting else 2.0 if self.peers.phones else 3600.0)
            self._wake.clear()

    def look(self) -> None:
        self._start_next()
        if self.peers.phones:
            self._share_memory()
            self._share_history()
            self._send_files()

    # ---------------------------------------------------------------- what you say here

    def handle(self, text: str) -> str | None:
        """ "On my phone, …", "continue this on my phone", "send report.pdf to my phone": the reply, or None."""
        names = list(self.peers.phones.values())
        got = devices.parse(text, "phone", names)
        if got is None:
            return None
        who = self.peers.pick(got.where)
        if not who:
            return "No phone is connected yet. Tray menu → Tools → Phone connects one." if got.leading else None
        name = self.peers.phones[who]
        if got.intent == "stop":
            return f"Stopping it on {name}." if self._stop_there(who) else f"Nothing of yours is running on {name}."
        if got.intent == "send":
            return self._send_by_name(got.text, who)
        if got.intent == "continue":
            rec = self.session.hand_over()
            if rec is None:
                return "There is no task here to pass on."
            return self._submit(who, str(rec["text"]), list(rec.get("done") or []), kept.restore(rec.get("kept")))
        return self._submit(who, got.text, [])

    def _submit(self, who: str, text: str, done: list[Any], values: dict[str, str] | None = None) -> str:
        from .background import Job
        name = self.peers.phones[who]
        said = self.session.background.submit(Job(text, where=name, phone=who, done=done, kept=values or {}))
        return said if self.peers.connected(who) else f"{said}\n{name} isn't connected right now. It starts when it is (within an hour)."

    def _stop_there(self, who: str) -> bool:
        bg = self.session.background
        with self._lock:
            mine = [t for t in self._there.values() if t.who == who]
        n = bg.drop(lambda j: j.phone == who)
        if mine and bg.control is not None:
            bg.control.stop()
        return bool(mine) or n > 0

    # ---------------------------------------------------------------- a task of ours on a phone

    def run(self, job: Job, control: AgentControl, ui: BackgroundInteraction) -> TaskResult:
        """Send it, follow it, pass its questions on to you. Called by the background thread."""
        who, bg, wait_s = job.phone, self.session.background, float(devices.rules()["task_wait_s"])
        name = self.peers.phones.get(who, "your phone")
        t = There(secrets.token_hex(8), who, ui, external=job.external)
        with self._lock:
            self._there[t.id] = t

        def end(status: str, text: str, ok: bool = False, steps: int = 0) -> TaskResult:
            return TaskResult(t.id, status, text, ok, steps, UsageTracker())

        try:
            if job.external:
                return self._external(t, job, control)
            sent = self.peers.send(who, {"t": "task", "id": t.id, "text": job.text, "done": job.done, **({"kept": job.kept} if job.kept else {})}, keep_s=wait_s)
            bg.doing = f"Sent to {name}" if sent else f"Waiting for {name} to connect"
            began, heard = False, time.monotonic()
            while True:
                if control.stopped:
                    # A retained request can already be running while its ACK is in flight.
                    # Cancel redelivery and independently stop this task on the other device.
                    self.peers.drop_kept(who, lambda m: m.get("id") == t.id and m["t"] == "task")
                    self.peers.send(who, {"t": "stop", "id": t.id}, keep_s=600)
                    return end("stopped", "Stopped by you")
                try:
                    msg = t.box.get(timeout=0.2)
                except queue.Empty:
                    if self.peers.connected(who):
                        heard = time.monotonic()
                    elif time.monotonic() - heard > wait_s:
                        return end("error", f"I lost touch with {name}, so I don't know how it went. Look on the phone."
                                   if began else f"{name} didn't connect.")
                    continue
                began = True
                if msg["t"] == "ask":
                    self._pass_on(t, msg, name)
                elif msg.get("state") == "ended":
                    ok, status = msg.get("ok") is True, str(msg.get("status") or "")
                    return end(status if status in ("done", "failed", "stopped", "cancelled", "limit", "error") else "failed",
                               str(msg.get("text") or "")[:1000], ok, int(msg.get("steps") or 0))
                else:
                    bg.doing = str(msg.get("text") or "")[:160]
        finally:
            with self._lock:
                self._there.pop(t.id, None)

    def _external(self, t: There, job: Job, control: AgentControl) -> TaskResult:
        """Live-only two-phase phone approval. An old phone ignores these message types."""
        who = t.who
        bg = self.session.background
        finished = False
        start_sent = False
        deadline = time.monotonic() + 8
        stage = "request"

        def end(status):
            # Absence of a phone report does not establish zero cost or a failed action.
            if start_sent:
                job.phone_stage = "unknown"
            return TaskResult(t.id, status, "", False, 0, UsageTracker())

        job.phone_stage = "contacting"
        if control.stopped or not self.peers.send(who, {"t": "external_request", "id": t.id, "text": job.text}):
            return end("unavailable")
        try:
            while not control.stopped:
                if not self.peers.connected(who) or self.session.cfg.mode != "act" or not self.setting("enabled"):
                    return end("unavailable")
                if time.monotonic() > deadline:
                    return end("expired")
                try:
                    msg = t.box.get(timeout=0.2)
                except queue.Empty:
                    continue
                state = msg.get("state")
                if state in ("denied", "expired", "unavailable"):
                    return end(state)
                if state == "pending" and stage == "request":
                    job.phone_stage = "awaiting_phone_approval"
                    stage = "pending"
                    deadline = time.monotonic() + 60
                    bg.doing = "Waiting for approval in Jester on Android"
                elif state == "approved" and stage == "pending" and not control.stopped:
                    if not self.peers.send(who, {"t": "external_start", "id": t.id}):
                        return end("unavailable")
                    start_sent, stage = True, "starting"
                    job.phone_stage = stage
                    deadline = time.monotonic() + 8
                elif state == "running" and stage == "starting":
                    stage = "running"
                    job.phone_stage = stage
                    deadline = time.monotonic() + 3600
                    bg.doing = "Running on Android"
                elif state in ("done", "failed", "cancelled", "stopped", "error", "limit") and start_sent:
                    numbers = [msg.get(k) for k in ("steps", "calls", "unpriced")]
                    cost = msg.get("cost")
                    if (not all(type(n) is int and n >= 0 for n in numbers)
                            or type(cost) not in (float, int) or not 0 <= cost < math.inf):
                        return end("failed")
                    finished = True
                    job.phone_stage = "reported"
                    steps, calls, unpriced = numbers
                    usage = UsageTracker(calls=calls, cost_usd=cost, unknown_cost_calls=unpriced)
                    verified = msg.get("verified")
                    return TaskResult(t.id, state, str(msg.get("text", ""))[:1000],
                                      state == "done" and msg.get("ok") is True, steps, usage,
                                      verified=verified if type(verified) is bool else None)
            return end("stopped")
        finally:
            if not finished:
                self.peers.send(who, {"t": "external_stop", "id": t.id})

    def _pass_on(self, t: There, msg: dict[str, Any], name: str) -> None:
        """The phone's task asks something: show it here. If you answer on the phone first, the card goes away."""
        q, kind = str(msg.get("q")), msg.get("kind")
        prompt = str(msg.get("prompt") or "")[:600]
        with self._lock:
            if msg.get("over"):
                return
            t.q = q
        left = max(5.0, min(600.0, float(msg.get("left_s") or 600)))
        try:
            if kind == "approve":
                t.ui.details = str(msg.get("details") or "")
                ok = t.ui.approve(prompt, str(msg.get("category") or "other"), left, t.ui.control)
                answer = "approve" if ok else "cancel"
                text = ""
            elif kind == "ask":
                text = t.ui.ask(prompt, t.ui.control) or ""
                answer = "answer" if text else "stop"
            else:
                answer, text = "resume" if t.ui.handoff(prompt, t.ui.control) else "stop", ""
        finally:
            with self._lock:
                open_, t.q = t.q == q, ""
        if open_ and not t.ui.control.stopped:
            self.peers.send(t.who, {"t": "answer", "id": t.id, "q": q, "kind": answer, "text": text}, keep_s=60)

    # ---------------------------------------------------------------- a task from a phone, here

    def _web_start(self, who: str, items: Any, *, research: bool = False, automatic: bool = False) -> None:
        """Tab requests from a paired phone. Never route a refusal to the desktop planner."""
        from .background import Job

        if not isinstance(items, list) or len(items) not in ((1,) if research else (1, 2)):
            return
        tasks = []
        for item in items:
            if not isinstance(item, dict):
                return
            tid, text = item.get("id"), item.get("text")
            if not (isinstance(tid, str) and 0 < len(tid) <= 64 and isinstance(text, str) and text.strip() and len(text) <= 4000):
                return
            tasks.append(Here(tid, who, text.strip(), []))
        ids = {h.id for h in tasks}
        with self._lock:
            if len(ids) != len(tasks) or any(tid in self._known or tid in self._active for tid in ids):
                return
            self._known = [*self._known[-200:], *ids]
            self._active.update({h.id: h for h in tasks})

        def job(h: Here) -> Job:
            def ended(res: TaskResult | None, _approved: bool) -> None:
                with self._lock:
                    self._active.pop(h.id, None)
                if res is None:
                    self._ended(h, False, "stopped", "Stopped on the computer")
                else:
                    self._ended(h, res.success, res.status, res.summary, res.steps)
            h.job = Job(h.text, remote=RemoteAsk(self, who, h.id, h.text, live=True), on_end=ended, browser_only=True)
            return h.job

        if not self.session.resident:
            why = "Enable Stay ready after a task on the computer."
        elif research:
            from .background import automatic_research
            from .research_route import admission_problem
            goal = tasks[0].text
            if automatic and not automatic_research(goal):
                why = "This request needs a single task. No browser workers started."
            else:
                why = admission_problem(self.session.cfg, goal) if automatic else ""
                if not why:
                    why = self.session.background.start_team(job(tasks[0]))
        else:
            why = self.session.background.start_web([job(h) for h in tasks])
        if why:
            for h in tasks:
                with self._lock:
                    self._active.pop(h.id, None)
                self._ended(h, False, "failed", why)

    def _take(self, who: str, msg: dict[str, Any]) -> None:
        tid, text = str(msg.get("id") or ""), " ".join(str(msg.get("text") or "").split())[:4000]
        with self._lock:
            if not tid or not text or tid in self._known:
                return
            self._known = [*self._known[-200:], tid]
            done = [{"step": n, "did": str(d.get("did") or "")[:300], "approved": str(d.get("approved") or "")[:40]}
                    for n, d in enumerate(msg.get("done") or [], 1) if isinstance(d, dict)][:60]
            here = Here(tid, who, text, done, kept.restore(msg.get("kept")))
            if len(self._waiting) >= MAX_WAITING:
                self._ended(here, False, "failed", "There is already a lot waiting on the computer.")
                return
            self._waiting.append(here)
        self._wake.set()

    def _tell_state(self, h: Here, text: str) -> None:
        if h.said != text:
            h.said = text
            self.peers.send(h.who, {"t": "state", "id": h.id, "state": "waiting", "text": text})

    def _ended(self, h: Here, ok: bool, status: str, text: str, steps: int = 0) -> None:
        self.peers.send(h.who, {"t": "state", "id": h.id, "state": "ended", "ok": ok, "status": status, "text": text[:1000],
                                "steps": steps}, keep_s=86400)

    def _start_next(self) -> None:
        with self._lock:
            h = self._waiting[0] if self._waiting else None
        if h is None:
            return
        s = self.session

        def off(ok: bool, status: str, text: str) -> None:
            with self._lock:
                if h in self._waiting:
                    self._waiting.remove(h)
            self._ended(h, ok, status, text)

        if time.monotonic() - h.since > devices.rules()["task_wait_s"]:
            return off(False, "failed", "There was no free moment for it on the computer.")
        if not h.done and (reply := s.aside(h.text)) is not None:
            return off(True, "done", reply)
        ask = RemoteAsk(self, h.who, h.id, h.text, live=True)

        def ended(res: TaskResult | None, _approved: bool) -> None:
            with self._lock:
                self._active.pop(h.id, None)
            if res is None or res.status == "stopped":
                self._ended(h, False, "stopped", "Stopped on the computer" if res is None or not res.summary else res.summary)
            else:
                self._ended(h, res.success, res.status, res.summary, res.steps)
            self._wake.set()

        job = s.background.job(h.text) if not h.done else None
        if job is not None:
            why = s.background.refuse(job)
            if why:
                return off(False, "failed", why)
            job.on_end, job.remote, h.job = ended, ask, job
            with self._lock:
                self._waiting.remove(h)
                self._active[h.id] = h
            s.background.submit(job)
            return None
        if self.locked():
            return self._tell_state(h, "The computer is locked. It starts once you unlock it.")
        if not s.free():
            return self._tell_state(h, "The computer is busy. It starts right after.")
        with self._lock:
            self._active[h.id] = h
        if s.start_scheduled(h.text, [], ended, ask, h.done, h.kept):
            with self._lock:
                if h in self._waiting:
                    self._waiting.remove(h)
        else:
            with self._lock:
                self._active.pop(h.id, None)
        return None

    def _stop_here(self, who: str, tid: str) -> None:
        with self._lock:
            h = next((x for x in self._waiting if x.id == tid and x.who == who), None)
            if h is not None:
                self._waiting.remove(h)
            active = self._active.get(tid)
        if h is not None:
            self._ended(h, False, "stopped", "Stopped by you")
        elif active is not None and active.who == who:
            if active.job is None:
                self.session.stop_task(active.text)
            else:
                bg = self.session.background
                if active.job.lane == 2 and bg.second is not None:
                    bg = bg.second
                if not bg.drop(lambda j: j is active.job):
                    bg.stop_current(active.job)

    def drop_waiting(self) -> None:
        """Esc twice: nothing that waits starts any more."""
        with self._lock:
            gone, self._waiting = self._waiting, []
        for h in gone:
            self._ended(h, False, "stopped", "Stopped on the computer")

    # ---------------------------------------------------------------- asking and telling you elsewhere

    def ask_away(self, title: str) -> RemoteAsk | None:
        """For a task that may ask when you aren't looking (scheduled, background)."""
        who = self.peers.pick()
        return RemoteAsk(self, who, secrets.token_hex(8), title, live=False) if who else None

    def news(self, title: str, text: str) -> None:
        """The computer just told you something. If you aren't here, the phone tells you too."""
        if self.setting("notify_phone") and self.peers.phones and self.away():
            self.peers.send(self.peers.pick(), {"t": "note", "title": title[:120], "text": text[:600]}, keep_s=3600)

    # ---------------------------------------------------------------- messages

    def _connected(self, who: str) -> None:
        with self._lock:
            if self.conversation and self.conversation.who == who:
                self.clear_conversation(tell=False)
            self._shared.pop(who, None)
            self._sent.pop(who, None)
            self._history.pop(who, None)
            self._takes.pop(who, None)
        self._wake.set()

    def _message(self, who: str, msg: dict[str, Any]) -> None:
        t = msg["t"]
        if t == "conversation":
            conversation = self.conversation
            if conversation:
                conversation.receive(who, msg)
        elif t == "web_check":
            bg = self.session.background
            why = "" if self.session.resident else "Enable Stay ready after a task on the computer."
            self.peers.send(who, {"t": "web_status", "single": why or bg.web_problem(False),
                                  "pair": why or bg.web_problem(True), "research": why or bg.team_problem()})
        elif t == "research_start":
            self._web_start(who, msg.get("jobs"), research=True, automatic=msg.get("automatic") is True)
        elif t == "research_stop":
            number = msg.get("number")
            with self._lock:
                active = self._active.get(str(msg.get("id")))
                team = active.job.team if active and active.who == who and active.job else None
            if team and type(number) is int and number in (1, 2, 3):
                team.stop(number)
        elif t == "web_start":
            self._web_start(who, msg.get("jobs"))
        elif t == "task":
            self._take(who, msg)
        elif t == "external_state":
            with self._lock:
                there = self._there.get(str(msg.get("id")))
                if there and there.external and there.who == who:
                    there.box.put(msg)
        elif t in ("hands_state", "hands_did"):        # a program sees or uses the phone itself (agent_phone.py)
            if self.hands is not None:
                self.hands(who, msg)
        elif t in ("state", "ask", "asked"):
            with self._lock:
                there = self._there.get(str(msg.get("id")))
                if there is not None and (there.who != who or there.external):
                    return
                if t == "asked" and there is not None:
                    if there.q == msg.get("q"):
                        there.q = ""
                        there.ui.answers.put(("elsewhere", ""))
                    for m in list(there.box.queue):
                        if m.get("q") == msg.get("q"):
                            m["over"] = True
                    return
            if there is not None:
                if msg.get("state") == "ended" and there.q:
                    there.q = ""
                    there.ui.answers.put(("elsewhere", ""))
                there.box.put(msg)
            elif t == "state" and msg.get("state") == "ended" and msg.get("status") != "stopped":
                name = self.peers.phones.get(who, "your phone")
                self.session.tell(f"Done on {name}" if msg.get("ok") is True else f"It didn't finish on {name}", str(msg.get("text") or "")[:600], False)
        elif t == "answer":
            ask = self.asks.get(str(msg.get("q")))
            if ask is not None:
                ask.answer(who, msg)
        elif t == "stop":
            self._stop_here(who, str(msg.get("id")))
        elif t == "note":
            self.session.tell(str(msg.get("title") or "From your phone")[:120], str(msg.get("text") or "")[:600], False)
        elif t == "memory":
            self._merge_memory(who, msg)
        elif t == "history":
            self._merge_history(who, msg)
        elif t == "file":
            self._file(who, msg)
        elif t == "file_end":
            self._file_end(who, msg)
        elif t == "file_got":
            self._file_got(msg)

    # ---------------------------------------------------------------- memory

    def _memory_on(self) -> bool:
        return self.setting("share_memory") and bool(self.session.cfg.memory.get("enabled", True))

    def _share_memory(self) -> None:
        """Tell the phones what changed, whoever changed it (you, a task, the command line)."""
        live = [w for w in self.peers.phones if self.peers.connected(w)]
        if not live or not self._memory_on():
            return
        try:
            at = vault.where(data_dir() / "memory.json").stat().st_mtime
        except OSError:
            at = 0.0
        if at == self._mem_at and all(w in self._shared or w in self._sent for w in live):
            return
        self._mem_at = at
        now = Memory().share()
        for who in live:
            if now not in (self._shared.get(who), self._sent.get(who)):   # said once: never back and forth about a difference
                self._sent[who] = now
                self.peers.send(who, {"t": "memory", **now})

    def _merge_memory(self, who: str, msg: dict[str, Any]) -> None:
        if not self._memory_on():
            return
        mem = Memory()
        mem.merge(msg)
        self._shared[who] = {"facts": msg.get("facts") or [], "gone": msg.get("gone") or {}}
        self._mem_at = -1.0           # compare again: this phone, and any other, may lack something
        self._wake.set()

    # ---------------------------------------------------------------- history

    def _share_history(self) -> None:
        """What you deleted, always: the phone may still have it from before. What you asked, only if you share it here and the phone
        said, in this connection, that it is on there too. So the first message never has any words, and an old phone gets none."""
        live = [w for w in self.peers.phones if self.peers.connected(w)]
        if not live:
            return
        on, keep = self._sharing_history()
        takes = {w: on and self._takes.get(w) == self.peers.times(w) for w in live}
        at = (History.stamp(), keep, on, takes)
        if at == self._history_at and all(w in self._history for w in live):
            return
        self._history_at = at
        h = History(keep)
        for who in live:
            now = h.share(gone_only=not takes[who])
            told = (on, [e["id"] for e in now["entries"]], now["gone"], now["cleared"])
            if self._history.get(who) != told:
                was, self._history[who] = self._history.get(who), told
                if on or was or now["gone"] or now["cleared"]:
                    self.peers.send(who, {"t": "history", "takes": on, **now})

    def _sharing_history(self) -> tuple[bool, int]:
        log = self.session.cfg.log
        return may_store(log) and bool(self.session.cfg.devices.get("share_history", False)), days(log)

    def _merge_history(self, who: str, msg: dict[str, Any]) -> None:
        on, keep = self._sharing_history()
        if msg.get("takes") is True:
            self._takes[who] = self.peers.times(who)
        else:
            self._takes.pop(who, None)
        if History(keep).merge(msg, gone_only=not on):
            self._history_at = None               # another phone may lack it
        self._wake.set()

    # ---------------------------------------------------------------- files, out

    def _folders(self) -> list[Path]:
        home = Path.home()
        own = [Path(str(f)).expanduser() for f in self.session.cfg.files.get("folders") or []]
        return [p for p in dict.fromkeys([*own, home / "Downloads", home / "Desktop", home / "Documents", home / "Pictures"]) if p.is_dir()]

    def _send_by_name(self, what: str, who: str) -> str | None:
        f = find_file(what, self._folders())
        if f is None:
            return None               # "send a message to my phone": for the planner, with phone.send_file at hand
        return self.send_file(f, who)

    def send_file(self, f: Path, who: str = "") -> str:
        who = who or self.peers.pick()
        if not who:
            return "No phone is connected yet. Tray menu → Tools → Phone connects one."
        if f.stat().st_size > devices.rules()["max_file_mb"] * 1_000_000:
            return f"{f.name} is too big to send (over {devices.rules()['max_file_mb'] // 1000} GB)."
        queue_file(f, who)
        self._wake.set()
        name = self.peers.phones[who]
        return f"Sending {f.name} to {name}." if self.peers.connected(who) else f"{f.name} goes to {name} as soon as it connects."

    def tools(self) -> Iterable[Tool]:
        """For the planner: "make a PDF of this and send it to my phone"."""
        who = self.peers.pick()
        files = self.session.kit.files if self.session.kit is not None else None
        if not who or files is None or not files.roots:
            return []

        def send(args: dict[str, Any], cancel: Any = None) -> str:
            p = files._where(args.get("path"))
            if not p.is_file():
                raise ToolError("that is a folder; send one file at a time")
            return self.send_file(p, who)

        return [Tool("phone.send_file", f"Send a file from an allowed folder to the user's own phone ({self.peers.phones[who]}).",
                     {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}, send, writes=True)]

    def _send_files(self) -> None:
        d = outbox()
        if not d.is_dir():
            return
        for e in sorted(d.glob("*.json")):
            with self._lock:
                if any(entry == e.name for entry, _, _ in self._sending.values()):
                    continue
            try:
                doc = json.loads(e.read_text(encoding="utf-8"))
                f, who = Path(doc["path"]), str(doc.get("to") or "") or self.peers.pick()
                old = time.time() - float(doc["at"]) > FILE_KEEP_S
            except (OSError, ValueError, KeyError, TypeError):
                e.unlink(missing_ok=True)
                continue
            if old or not f.is_file() or who not in self.peers.phones:
                e.unlink(missing_ok=True)
                self.session.tell("A file wasn't sent", f"{f.name}: " + ("your phone didn't connect for a day." if old else "it isn't there any more."))
                continue
            if self.peers.connected(who):
                with self._lock:
                    fid = self.peers.send_file(who, f)
                    if fid:
                        self._sending[fid] = (e.name, f, who)

    def _file_got(self, msg: dict[str, Any]) -> None:
        with self._lock:
            entry, f, who = self._sending.pop(str(msg.get("id")), ("", Path(), ""))
        if not entry:
            return
        (outbox() / entry).unlink(missing_ok=True)
        if msg.get("ok") is True:
            self.session.tell("Sent", f"{f.name} is on {self.peers.phones.get(who, 'your phone')}.", False)
        else:
            self.session.tell("A file wasn't sent", f"{f.name}: {str(msg.get('text') or 'the phone could not save it')[:200]}")

    # ---------------------------------------------------------------- files, in

    def _file(self, who: str, msg: dict[str, Any]) -> None:
        fid, name = str(msg.get("id")), safe_name(msg.get("name"))
        size = msg.get("size")
        folder = received()
        try:
            if not isinstance(size, int) or not 0 <= size <= devices.rules()["max_file_mb"] * 1_000_000:
                raise OSError(None, "it is too big")
            folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(folder).free < size + 200_000_000:
                raise OSError(None, "there isn't enough room on the computer")
            part = folder / f".{fid[:16]}.part"
            part.unlink(missing_ok=True)
            with self._lock:
                self._files[who, fid] = Incoming(part, name, size, part.open("xb"))
        except (OSError, ValueError) as e:
            self.peers.send(who, {"t": "file_got", "id": fid, "ok": False, "text": getattr(e, "strerror", None) or str(e)}, keep_s=600)

    def _chunk(self, who: str, fid: str, data: bytes) -> None:
        with self._lock:
            i = self._files.get((who, fid))
            if i is None or i.bad:
                return
            i.got += len(data)
            if i.got > i.size:
                i.bad = "more arrived than was announced"
                return
            try:
                i.f.write(data)
            except OSError as e:
                i.bad = e.strerror or "it couldn't be saved"

    def _file_end(self, who: str, msg: dict[str, Any]) -> None:
        fid = str(msg.get("id"))
        with self._lock:
            i = self._files.pop((who, fid), None)
        if i is None:
            return
        bad = i.bad or ("" if msg.get("ok") is True and i.got == i.size else "it didn't arrive whole")
        where = Path()
        if not bad:
            try:
                i.f.close()
                where = free_path(received(), i.name)
                i.path.replace(where)
            except OSError as e:
                bad = e.strerror or "it couldn't be saved"
        if bad:
            self._drop(i)
        self.peers.send(who, {"t": "file_got", "id": fid, "ok": not bad, "text": bad}, keep_s=600)
        if not bad:
            self.session.tell(f"From {self.peers.phones.get(who, 'your phone')}", f"{where.name} is in {where.parent}", False)

    @staticmethod
    def _drop(i: Incoming) -> None:
        try:
            i.f.close()
            i.path.unlink(missing_ok=True)
        except OSError:
            pass
