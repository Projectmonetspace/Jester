"""The running desktop's side of the programs you connected: who they are, what each may do and until when, and their requests.

Two things are kept apart. A program is *registered* for good: its configuration starts Jester's bridge (agent_bridge.py), and it has a key of
its own (agent_home.py). What it *may do* is given here, for a time, by you, to each program alone, and ends with that time, when you
disconnect it, when you stop everything, and when Jester quits. Without it a program can connect and read the list of tools, and nothing else.
"""
from __future__ import annotations

import base64
import contextlib
import hmac
import json
import logging
import re
import secrets
import sys
import threading
import time
import weakref
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QMimeData, QObject, QTimer, Signal, Qt
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication, QMessageBox

from jester_core.direct import Direct
from jester_core.secrets import hide_secrets

from . import agent_home, agent_report, agent_tools, agent_work, measure
from .agent_bridge import CHECK, MAX_LINE, proof
from .agent_work import Grant, Work
from .mcp_stdio import Session

SESSION_S = 60 * 60
HOURS = (1, 4, 8)       # how long you may give access at once
PROVE_MS = 5000
ACTIVE = ("queued", "pending", "running", "review")
MAX_OPEN = 8            # requests of one connection that aren't over
MAX_KEPT = 32           # of them remembered, with the finished ones
QUEUE_S = 600.0         # then a request that never got its turn is given up
TURN_MS = 200           # how often a waiting request looks whether it can begin. Nothing looks while none waits
STATUS_S = 20           # how long jester_status waits for the end. Clients give up on a tool after 30 to 60 seconds
MAX_WAITING = 8         # of a connection's questions; one more is answered at once
MAX_CLIENTS = 12        # connections that proved they hold a key. Codex opens several for one window
MAX_UNPROVEN = 4        # still to prove it: these never take a client's place
KNOCK_S = 45            # how long a call waits for you to give access
QUIET_S = 300           # after your No, that program's calls are refused without asking you again
MAX_LOOKS = 3           # at once, of all programs together
MAX_OUT = 8_000_000     # waiting to be read by a program that doesn't read

OFF = ("The user hasn't given this program access to Jester now: it ended, or was never given. Nothing was done. Ask the user to open Tools → External agents in "
       "Jester and press Renew access, then call this again. This program needs no restart and no new configuration.")
ENDED = ("The user's permission for this program ended, and what it had running was stopped. That may be done, in part or not at all: look before you ask for it "
         "again. The user can press Renew access in Jester, Tools → External agents.")
NO = "The user said no to giving this program access now. Nothing was done. Don't ask again unless the user wants it."
NO_TASKS = ("Direct Control is on for this program: you plan, and Jester's own models are not used. Do it with the other tools. The user can "
            "choose Hybrid or Jester Agent in Tools → External agents.")


def private_text(text):
    """For the clipboard: a key. Windows' clipboard history and cloud clipboard don't keep what is marked so, nor does KDE's
    Klipper. A Mac has a mark too, but Qt can't write it under the name other programs look for."""
    data = QMimeData()
    data.setText(text)
    if sys.platform == "win32":
        for name, value in (("ExcludeClipboardContentFromMonitorProcessing", b"1"),
                            ("CanIncludeInClipboardHistory", bytes(4)), ("CanUploadToCloudClipboard", bytes(4))):
            data.setData(f'application/x-qt-windows-mime;value="{name}"', value)
    elif sys.platform != "darwin":
        data.setData("x-kde-passwordManagerHint", b"secret")
    return data


@dataclass(eq=False)
class Ticket:
    """One request of one client: its own number, state, result and cost."""
    session: Any
    kind: str                       # work | android | see | phone | grant
    work: Work
    epoch: int
    id: str = field(default_factory=lambda: secrets.token_hex(12))
    state: str = "queued"
    until: float = field(default_factory=lambda: time.monotonic() + QUEUE_S)
    outcome: dict = field(default_factory=dict)
    image: tuple[str, bytes] | None = None      # its kind and the picture, until the program has it
    control: Any = None
    cancel: threading.Event = field(default_factory=threading.Event)
    approved: bool = False          # you said yes to exactly this
    free: bool = False              # it was covered by what you allowed before
    checked: bool = False           # whether its file operation needs a question is known
    asks: Counter = field(default_factory=Counter)      # the questions it cost you, by who asked: request, share, action (a card), other_company
    made: float = field(default_factory=time.monotonic)
    took: Counter = field(default_factory=Counter)      # seconds: approval, share, action_approval, start, input, verify, model
    since: float = 0.0
    spent: float = 0.0              # working, without waiting for its turn or for you
    why: str = ""                   # why it is asked about
    model: str = ""                 # why a model is needed for it. "": none is
    grant: Grant | None = None      # what a yes to it allows
    ask: dict = field(default_factory=dict)     # how the screen is to be shown, for what looks at it
    seen: Any = None                # what the last step left on the screen, as Jester read it
    measures: dict | None = None    # measured(), once it is over

    @property
    def over(self):
        return self.state not in ACTIVE

    def pending(self):
        return not self.session.closed and self.state == "pending"

    def measured(self):
        """Where its time went and who asked you, in numbers only."""
        total = time.monotonic() - self.made
        waited = sum(self.took[k] for k in ("approval", "share", "action_approval"))
        return {"by": "model" if self.model else "local", **({"why_model": self.model} if self.model else {}),
                "questions": {k: self.asks[k] for k in ("request", "share", "action", "other_company") if self.asks[k]},
                "seconds": {"total": round(total, 2), "queued": round(max(0.0, total - waited - self.spent), 2), "working": round(self.spent, 2),
                            **{k: round(v, 2) for k, v in self.took.items() if v >= 0.005}}}

@dataclass(eq=False)
class Program:
    """One program you connected: what you chose for it, what it may do now, and what is known of its connection."""
    id: str
    name: str
    run: str = "direct"                 # agent_tools.RUNS
    share: str = "off"                  # agent_tools.SHARES
    whole: bool = False                 # the whole screen too, not only the window in front
    look_first: bool = False            # you look at every picture before it is handed over
    console: bool = False               # what the page's console reports, too
    phone: str = ""                     # the paired phone it may use
    hours: int = 1                      # for how long Renew access gives it
    mode: str = "ask"                   # agent_work.MODES
    trust: Grant | None = None          # full access
    epoch: int = 0                      # Stop ends what was allowed
    until: float = 0.0                  # time.monotonic()
    wall: float = 0.0                   # the same by the clock on the wall: the other one stands still while the computer sleeps
    given: float = 0.0                  # for how long it was given
    quiet: float = 0.0                  # you said No: until then you aren't asked again
    last: dict = field(default_factory=dict)    # the last real connection: name, version, pid, program, connected, listed, called, tool (times)
    unlike: str = ""                    # what connected under this name but calls itself something else

    KEPT = ("run", "share", "whole", "look_first", "console", "mode", "phone", "hours")

    def on(self) -> bool:
        """Does its access still hold? Also not when the clock was put back, by more than the minute a computer may correct it."""
        return bool(self.until) and time.monotonic() < self.until and 0 <= self.wall - time.time() <= self.given + 60

    @property
    def left_s(self) -> int:
        return max(0, int(min(self.until - time.monotonic(), self.wall - time.time()))) if self.on() else 0


NAMES = {"claude-code": "Claude Code", "codex": "Codex", "cursor": "Cursor", "opencode": "OpenCode", "openclaw": "OpenClaw", "custom": "Custom MCP client"}
SAYS = {"claude-code": r"claude", "codex": r"codex", "cursor": r"cursor", "opencode": r"opencode", "openclaw": r"openclaw"}     # what they call themselves


class DesktopSession(Session):
    """One connection of a program."""

    def __init__(self, host, program):
        super().__init__()
        self.host, self.program = host, program
        self.tickets = {}
        self.grant = None           # of the one task you agreed to
        self.latest = None
        self.by = {}                # what the bridge says about the program that started it
        self.client = {}            # what the program says about itself
        self.views = {}             # the last looks it got, by number: what its element numbers and places mean
        self.phone_views = {}
        self.count = 0
        self.watching = False       # it follows the live view
        self.reads = {}             # its readings of the live view that aren't answered yet, by request
        host.sessions.add(self)

    @property
    def state(self):
        return self.latest.state if self.latest else "idle"

    @state.setter
    def state(self, value):
        pass

    @property
    def real(self):
        """A program of yours, and not Jester's own test of the bridge."""
        return bool(self.client) and self.client.get("name") != CHECK

    def tools(self):
        p = self.program
        return agent_tools.offered(p.run, self.host.shares(p), p.mode == "ask", bool(p.phone))

    def _open(self, args):
        """The request this question is about, if it isn't over."""
        t = self.tickets.get(args.get("task_id")) if set(args) == {"task_id"} and isinstance(args["task_id"], str) else None
        return t if t is not None and not t.over else None

    def waits(self, msg):
        """Is this a question about a request that isn't over yet?"""
        if not (self.ready and isinstance(msg, dict) and msg.get("method") == "tools/call" and type(msg.get("id")) in (int, str)):
            return False
        params = msg.get("params")
        return (isinstance(params, dict) and params.get("name") == "jester_status" and isinstance(params.get("arguments"), dict)
                and self._open(params["arguments"]) is not None)

    def rpc(self, msg):
        method, params = (msg.get("method"), msg.get("params")) if isinstance(msg, dict) else (None, None)
        if method == "bridge/hello":
            if isinstance(params, dict) and not self.initialized:
                self.by = {k: params[k] for k in ("program", "program_pid", "pid", "version") if isinstance(params.get(k), (str, int))}
            return None
        if method == "initialize" and isinstance(params, dict) and isinstance(params.get("clientInfo"), dict):
            self.client = {k: str(params["clientInfo"].get(k) or "")[:60] for k in ("name", "version")}
            self.host.heard(self, "connected")
        if isinstance(method, str) and method.startswith("resources/") and self.ready and type(msg.get("id")) in (int, str):
            return self.host.resource(self, msg, method, params if isinstance(params, dict) else {})
        reply = super().rpc(msg)
        if reply and method == "initialize" and "result" in reply:
            reply["result"] |= {"capabilities": {"tools": {"listChanged": True}, "resources": {"subscribe": True, "listChanged": True}},
                                "instructions": agent_tools.HOW}
        if reply and method == "tools/list" and "result" in reply:
            self.host.heard(self, "listed")
        if reply and method == "tools/call" and "result" in reply:
            result = reply["result"]
            if not result.get("isError"):
                got = result["structuredContent"] = json.loads(result["content"][0]["text"])
                self.host.heard(self, "called", str(params.get("name")))
                t = self.tickets.get(got.get("task_id"))
                if params.get("name") == "jester_status" and t and t.image and t.over and self.host.shares(self.program) != "off":
                    kind, data = t.image
                    result["content"].append({"type": "image", "mimeType": kind, "data": base64.b64encode(data).decode("ascii")})
                    t.image = None
                    del result["structuredContent"]         # the text says the same. Codex shows its model only this where both are there: no picture
            elif self.why:
                result["content"][0]["text"] = self.why
        return reply

    why = ""            # what was wrong with the last call, in words the program can use

    def call(self, name, args):
        self.why = ""
        if self.closed:
            raise ValueError
        try:
            return self._call(name, args)
        except ValueError as e:
            self.why = str(e)
            raise

    def _call(self, name, args):
        p = self.program
        if name == "jester_info" and args == {"guide": True}:
            return {"guide": agent_report.guide(), "online": agent_report.GUIDE}
        if name == "jester_info" and args in ({}, {"guide": False}):
            on = self.host.on(p)
            return {"access": "on" if on else "off", "access_seconds_left": p.left_s, "works_as": agent_tools.RUNS[p.run],
                    "screen_access": agent_tools.SHARES[self.host.shares(p)], "whole_screen": p.whole, "confirmation": agent_work.MODES[p.mode],
                    "tasks": p.run != "direct", "android": self.host.phone_ready(p), "most_open_requests": MAX_OPEN,
                    "result": "status, usage and answer; the user looks first at what may be private",
                    "how": agent_tools.now(p.run, self.host.shares(p), p.whole) if on else OFF,
                    "stuck": f"jester_info with guide true, or read {agent_report.GUIDE}. Does Jester itself fail? jester_report."}
        if not self.host.on(p):
            raise ValueError(ENDED if name in ("jester_status", "jester_cancel", "jester_tasks") and self.tickets else NO if p.quiet > time.monotonic() else OFF)
        if name == "jester_report":
            if set(args) != set(agent_report.MOST) or not all(isinstance(args[k], str) and args[k].strip() and len(args[k]) <= n for k, n in agent_report.MOST.items()):
                raise ValueError("A report needs tried (up to 600 characters) and happened (up to 1500).")
            return self.host.report_bug(p, args["tried"], args["happened"])
        if name in ("jester_status", "jester_cancel"):
            t = self.tickets.get(args["task_id"]) if set(args) == {"task_id"} and isinstance(args["task_id"], str) else None
            if t is None:
                raise ValueError("This connection has no request with that number.")
            if name == "jester_cancel":
                self.host.cancel(t)
            return self.report(t)
        if name == "jester_tasks" and not args:
            grant = self.host.grant_of(self)
            return {"tasks": [self.report(t) for t in self.tickets.values()],
                    "allowed": {"what": grant.line(), "seconds_left": grant.left_s, "steps_left": grant.steps} if grant else None}
        if name == "jester_finish" and set(args) == {"task_id"}:
            if self.grant is None or args["task_id"] != self.grant.task_id:
                raise ValueError("Nothing was allowed under that number.")
            steps, self.grant = self.grant.used, None
            self.host.changed.emit()
            return {"task_id": args["task_id"], "state": "done", "steps": steps}
        t = self._request(name, args)
        if isinstance(t, dict):
            return t
        if sum(not x.over for x in self.tickets.values()) >= MAX_OPEN:
            return {"state": "unavailable", "reason": f"{MAX_OPEN} requests are open. Wait until one is over."}
        for old in [k for k, x in self.tickets.items() if x.over][: max(0, len(self.tickets) - MAX_KEPT + 1)]:
            del self.tickets[old]
        self.tickets[t.id] = self.latest = t
        self.host.add(t)
        return self.report(t)

    def view(self, name, phone=False, spots=False):
        """The look its numbers and places are about: the one it names, or the last."""
        views = self.phone_views if phone else self.views
        if name is None:
            last = next(reversed(views.values()), None)
            if spots and last is not None and last.size is None:        # places in a picture: the last picture of this same window
                last = next((v for v in reversed(views.values()) if v.size is not None and v.seen.app == last.seen.app and v.area == last.area), last)
            return last
        if name not in views:
            raise ValueError("That view is too old. Look again.")
        return views[name]

    def _request(self, name, args):
        """The request in this call, or what to answer when there can't be one. ValueError: it makes no sense."""
        host, p = self.host, self.program
        epoch = host.runner._cancel_epoch
        if name not in {t["name"] for t in self.tools()}:
            if name in ("jester_task", "jester_android_task") and p.run == "direct":
                return {"state": "unavailable", "reason": NO_TASKS}
            if name in agent_tools.EYES or name in agent_tools.PHONE or name == "jester_act":
                return {"state": "unavailable", "reason": "The user doesn't share the screen with this program. They can choose that in Tools → External agents."
                        if p.run != "agent" else "Jester Agent is on for this program: hand over the goal with jester_task."}
            if p.run == "agent" and name in agent_work.TOOLS:
                return {"state": "unavailable", "reason": "Jester Agent is on for this program: hand over the goal with jester_task."}
            if name == "jester_start":
                return {"state": "unavailable", "reason": "Not needed now: call the tools directly."}
            raise ValueError("There is no such tool.")
        if name in agent_tools.EYES or name in agent_tools.PHONE or name == "jester_act":
            from . import agent_eyes
            t = agent_eyes.request(self, name, args, epoch, Ticket)
            if isinstance(t, dict):
                return t
        elif name in ("jester_task", "jester_android_task"):
            text = args.get("task")
            more = {k: v for k, v in args.items() if k != "task"}
            if not isinstance(text, str) or not text.strip() or len(text) > 1000 or not text.isprintable() or more and name != "jester_task" \
                    or set(more) - {"use_model", "background"} or not all(isinstance(v, bool) for v in more.values()):
                raise ValueError("That isn't a task in plain words of up to 1000 characters.")
            if name == "jester_android_task":
                if not host.phone_ready(p):
                    return {"state": "unavailable", "reason": "The selected phone must be connected."}
                t = Ticket(self, "android", Work(text), epoch, model="it runs on the phone")
            else:
                exact = None if more.get("use_model") else agent_work.from_words(text)
                t = Ticket(self, "work", exact or Work(text), epoch, model="" if exact else "the program asked for a model" if more.get("use_model")
                           else "these words are not exactly one step Jester knows")
                if exact is None and more.get("background"):
                    if why := host.runner.background.why_external():
                        return {"state": "unavailable", "reason": why}
                    t.work.lane = "tab"
        elif name == "jester_start":
            goal, caps, where = args.get("goal"), args.get("capabilities"), args.get("apps")
            if set(args) != {"goal", "capabilities", "apps"} or not isinstance(caps, list) or not isinstance(where, list) or not caps \
                    or not all(isinstance(c, str) and c in agent_work.SINGLE for c in caps) or len(where) > agent_work.MAX_APPS \
                    or any(agent_work.own(str(a)) for a in where):
                raise ValueError
            if not where and set(caps) & set(agent_work.NEEDS_APPS):
                return {"state": "unavailable", "reason": "Name the programs these capabilities are for in apps."}
            goal = agent_work._name(goal, 300)
            t = Ticket(self, "grant", Work(goal), epoch)
            t.grant = Grant.make(caps, where, agent_work.TASK_S, epoch, goal=goal, steps=agent_work.TASK_STEPS, owner=self, task_id=t.id)
        else:
            try:
                t = Ticket(self, "work", agent_work.read(name, args), epoch)
            except (KeyError, TypeError):
                raise ValueError from None
            if t.work.lane == "screen" and host.shares(p) in ("after", "live"):
                t.ask = {"detail": "auto", "area": "window"}
        if t.work.lane != "sum" and host.runner.cfg.mode != "act":
            return {"state": "unavailable", "reason": "Jester must be in Act mode."}
        return t

    def report(self, t):
        out = {"task_id": t.id, "state": t.state, **t.outcome}
        if t.kind == "see":                     # a look is only what it shows
            out.pop("asked", None)
            out.pop("worked_s", None)
        elif t.over and t.measures is not None:
            out["measured"] = t.measures
        if t.state == "queued":
            out["position"] = self.host.line.index(t) + 1 if t in self.host.line else 1
        elif t.state == "running" and t.kind == "android" and t.control is not None:
            out |= {"device": "android", "stage": t.control.phone_stage or "contacting"}
        elif t.state == "running" and t is self.host.on_screen and (n := getattr(self.host.runner, "step", 0)):
            out["steps"] = n
        if t.kind == "grant" and t.state == "done" and self.grant is not None and self.grant.task_id == t.id:
            out |= {"allowed": self.grant.line(), "seconds_left": self.grant.left_s, "steps_left": self.grant.steps}
        return out

    def rest(self):
        """Its access is over: what it asked for ends, and what it saw is worth nothing any more. The connection stays."""
        self.grant, self.watching = None, False
        self.views, self.phone_views = {}, {}
        for t in self.tickets.values():
            self.host.cancel(t)
            t.outcome, t.image = {}, None

    def close(self):
        self.closed = True
        self.rest()
        self.host.left(self)


log = logging.getLogger(__name__)


class AgentLink(QObject):
    changed = Signal()                      # anything about a program that you can see: who is here, what it may do, what it called
    completed = Signal(object, object)      # a request, how it ended
    captured = Signal(object, object)
    unlocked = Signal(object)               # the programs' keys
    moved = Signal(object)                  # whose live view shows something else now

    def __init__(self, runner, parent=None):
        super().__init__(parent)
        self.runner = runner
        self.programs = {}
        self.keys = {}
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.setMaxPendingConnections(8)
        self.server.newConnection.connect(self._accept)
        self.captured.connect(self._seen, Qt.ConnectionType.QueuedConnection)
        self.completed.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self.unlocked.connect(self._listen, Qt.ConnectionType.QueuedConnection)
        self.moved.connect(self._moved, Qt.ConnectionType.QueuedConnection)
        self.live = QTimer(self)
        self.live.timeout.connect(self._live)
        self.peers = {}
        self.pending = {}
        self.waiting = []       # (connection, its question, until when, the request it made)
        self.waiter = QTimer(self)
        self.waiter.setInterval(20)
        self.waiter.timeout.connect(self._answer)
        self.knocks = []        # (connection, its call) that came while the program had no access: answered when you have
        self.sessions = weakref.WeakSet()
        self.line = []          # requests that haven't begun, the oldest first
        self.on_screen = None   # the one that has the mouse and the keyboard
        self.beside = []        # what needs neither: file work, looking, a browser tab, the phone
        self.turn = QTimer(self)
        self.turn.setInterval(TURN_MS)
        self.turn.timeout.connect(self.pump)
        self.asked = Counter()  # questions by kind, for you and for measurements
        self.box = None
        self.address = ""
        self.eyes = None        # agent_eyes.Eyes, once a program has looked
        self.phones = None      # agent_phone.Phones, once a program has asked for your phone
        self.tidy = QTimer(self)                    # some seconds after the last request, once
        self.tidy.setSingleShot(True)
        self.tidy.setInterval(5000)
        self.tidy.timeout.connect(measure.give_back)
        self.bug, self.bug_after = None, 0.0        # a report of a fault that you look at now, and when the next may come
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self._ended)
        for client, kept in agent_home.programs().items():
            self.programs[client] = Program(client, str(kept.get("name") or NAMES.get(client, client)), **{
                k: v for k, v in kept.items() if k in Program.KEPT and self._fits(k, v)}, last=dict(kept["last"]) if isinstance(kept.get("last"), dict) else {})
        if app := QCoreApplication.instance():
            app.aboutToQuit.connect(self.close)

    @staticmethod
    def _fits(key, value):
        return value in {"run": agent_tools.RUNS, "share": agent_tools.SHARES, "mode": ("ask", "auto")}[key] if key in ("run", "share", "mode") \
            else isinstance(value, str) if key == "phone" else value in HOURS and not isinstance(value, bool) if key == "hours" else isinstance(value, bool)

    # ------------------------------------------------------------ which programs there are

    def start(self):
        """Be there for the programs you connected. Nothing is opened while there is none."""
        if self.address or not self.programs:
            return
        names = list(self.programs)
        threading.Thread(target=lambda: self.unlocked.emit({c: agent_home.key_of(c) for c in names}), name="jester-agent-keys", daemon=True).start()

    def _listen(self, keys):
        self.keys |= {c: k for c, k in keys.items() if c in self.programs and not self.keys.get(c)}
        if not self.address and self.programs:
            address = "jester-" + secrets.token_hex(16)
            if not self.server.listen(address):
                log.warning("couldn't open the local pipe for connected programs")
                return
            self.address = address
            try:
                agent_home.here(self.server.fullServerName())
            except OSError:
                log.warning("couldn't write where Jester can be reached", exc_info=True)
        self.changed.emit()

    def connect_program(self, client, name=""):
        """You connected this program: it gets a key of its own. Without your yes to Renew access it may do nothing yet."""
        p = self.programs.get(client)
        if p is None:
            p = self.programs[client] = Program(client, name or NAMES.get(client, client))
        if not agent_home.key_of(client):
            agent_home.make_key(client)
            self.keys.pop(client, None)
        agent_home.remember(client, name=p.name)
        self._listen({client: agent_home.key_of(client)})
        return p

    def forget_seen(self, p):
        """It is registered anew: what was verified before says nothing about that."""
        p.last, p.unlike = {}, ""
        agent_home.remember(p.id, last={})
        self.changed.emit()

    def new_key(self, client):
        """Repair: the old key is worth nothing from now on."""
        p = self.programs[client]
        self._hang_up(p)
        agent_home.make_key(client)
        self.keys[client] = agent_home.key_of(client)
        self._listen({})

    def remove_program(self, client):
        p = self.programs.pop(client, None)
        if p is not None:
            self.take(p)
            self._hang_up(p)
        self.keys.pop(client, None)
        agent_home.forget(client)
        if not self.programs:
            self.close()
        self.changed.emit()

    def choose(self, p, **what):
        """What you set for this program. Only ever called by your click in Tools."""
        for k, v in what.items():
            if k not in Program.KEPT or not self._fits(k, v):
                raise ValueError(k)
            setattr(p, k, v)
        agent_home.remember(p.id, **{k: v for k, v in what.items()})
        if "phone" in what and self.phones is not None:
            self.phones.end(p.id)
        if what.get("share") == "off" or what.get("whole") is False:
            for s in self._sessions(p):
                s.views, s.watching = {}, False
                for t in list(s.tickets.values()):
                    t.image = None
                    if t.kind in ("see", "phone"):
                        self.cancel(t)
        self._tools_changed(p)

    def _tools_changed(self, p):
        for pipe, s in self.peers.items():
            if s.ready and (p is None or s.program is p):
                pipe.write(b'{"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}\n')
        self.changed.emit()

    def heard(self, session, what, tool=""):
        """A real program got this far. Jester's own test never counts."""
        p = session.program
        if not session.real:
            return
        now, first = time.time(), what not in p.last or p.last.get("version") != session.client["version"]
        says = SAYS.get(p.id)
        p.unlike = session.client["name"] if says and not re.search(says, f"{session.client['name']} {session.by.get('program', '')}", re.I) else ""
        if p.unlike:
            return self.changed.emit()
        if p.last.get("version") != session.client["version"] or p.last.get("name") != session.client["name"]:
            p.last = {}
        p.last |= {**session.client, what: now, **({"tool": tool} if tool else {})}
        if first:                       # not at every call: a program may make hundreds
            try:
                agent_home.remember(p.id, last=p.last)
            except OSError:
                log.debug("couldn't keep when a program was here", exc_info=True)
        self.changed.emit()

    def here(self, p):
        """Its open connections: of the program itself, not of a test."""
        return [s for s in self._sessions(p) if s.real]

    def phone_ready(self, p):
        t = getattr(self.runner, "together", None)
        return bool(p.phone and t and p.phone in t.peers.phones and t.peers.connected(p.phone) and self.runner.cfg.devices.get("enabled", True))

    def shares(self, p):
        return p.share

    def resource(self, session, msg, method, params):
        from . import agent_eyes
        return agent_eyes.resource(self, session, msg, method, params)

    # ------------------------------------------------------------ access, for a time

    def give(self, p, hours=None):
        """Renew access: your click, and only that. Full access isn't renewed with it: that is a choice of its own."""
        seconds = min(max(HOURS), max(0.01, hours or p.hours)) * 3600
        if p.mode == "full":
            p.mode, p.trust = "ask", None
        p.epoch = getattr(self.runner, "_cancel_epoch", 0)
        p.given, p.until, p.wall, p.quiet = seconds, time.monotonic() + seconds, time.time() + seconds, 0.0
        self._time()
        self._knocked(p)
        self._tools_changed(p)

    def take(self, p):
        """Disconnect: its access ends now, and with it all it has running or waiting."""
        had, p.until = bool(p.until), 0.0
        if p.mode == "full":
            p.mode = "ask"
        p.trust = None
        for s in self._sessions(p):
            s.rest()
        if self.phones is not None:
            self.phones.end(p.id)
        self._time()
        self._knocked(p)
        self._eyes_rest()
        if had:
            self._tools_changed(p)

    def on(self, p):
        """Has it access now? Its time may be up though the timer doesn't know it yet, after the computer slept."""
        if p.until and not p.on():
            self.take(p)
        return bool(p.until)

    def _time(self):
        left = [p.left_s for p in self.programs.values() if p.until]
        if left:
            self.expiry.start((min(left) + 1) * 1000)
        else:
            self.expiry.stop()

    def _ended(self):
        for p in list(self.programs.values()):
            self.on(p)
        self._time()

    def _knock(self, pipe, msg):
        """A call while it has no access. You are asked once; the call waits for that. True: it waits."""
        session = self.peers[pipe]
        p, params = session.program, msg.get("params")
        if not (session.ready and session.real and msg.get("method") == "tools/call" and type(msg.get("id")) in (int, str) and isinstance(params, dict)
                and params.get("name") in {t["name"] for t in session.tools()} and params["name"] not in ("jester_info", "jester_status", "jester_cancel", "jester_tasks")):
            return False
        if p.quiet > time.monotonic() or self.on(p) or len([k for k in self.knocks if k[0] is pipe]) >= MAX_WAITING:
            return False
        knock = (pipe, msg)
        self.knocks.append(knock)
        QTimer.singleShot(KNOCK_S * 1000, self, lambda: self._unanswered(knock))
        self._open_door()
        return True

    def _unanswered(self, knock):
        if any(k is knock for k in self.knocks):
            self.knocks = [k for k in self.knocks if k is not knock]
            if knock[0] in self.peers:
                self._reply(*knock)

    def _knocked(self, p):
        """You have decided: the calls that waited for it go on, or are refused."""
        ours = [k for k in self.knocks if k[0] in self.peers and self.peers[k[0]].program is p]
        self.knocks = [k for k in self.knocks if not any(k is o for o in ours)]
        for pipe, msg in ours:
            if pipe in self.peers:
                self._reply(pipe, msg)

    def _open_door(self):
        if self.box is not None or not self.knocks:
            return
        p = self.peers[self.knocks[0][0]].program
        self.asked["access"] += 1

        def decide(allow):
            if p.id not in self.programs:
                return
            if allow:
                self.give(p)
            else:
                p.quiet = time.monotonic() + QUIET_S
                self._knocked(p)

        self.confirm(f"Jester · {p.name}", f"{p.name} wants to use Jester. Allow it for {p.hours} hour{'s' if p.hours > 1 else ''}?", self.terms(p), decide)

    def terms(self, p):
        """What access means for this program as you have set it, in words."""
        mode = "ask" if p.mode == "full" else p.mode
        sees = {"off": "It doesn't see your screen.", "demand": "It may look at " + ("your whole screen" if p.whole else "the window in front") + " when it asks.",
                "after": "It sees " + ("your whole screen" if p.whole else "the window in front") + " after every action.",
                "live": "It may follow " + ("your whole screen" if p.whole else "the window in front") + " live."}[p.share]
        return f"{agent_tools.RUNS[p.run]}. {agent_work.MODES[mode]}: {agent_work.ABOUT[mode]}\n{sees}\nYou can end it at any time in Tools → External agents."

    def close(self):
        """Jester ends, or no program is left. The programs' own bridges stay, and find the next Jester by themselves."""
        if self.address:
            try:
                agent_home.gone(self.server.fullServerName())
            except OSError:
                log.debug("couldn't take the address away", exc_info=True)
        self.address = ""
        if self.bug is not None:
            self.bug.close()
        for p in self.programs.values():
            p.until, p.trust = 0.0, None
        self.expiry.stop()
        self.live.stop()
        self.server.close()
        for pipe in (*self.pending, *self.peers):
            self._drop(pipe)
        for session in self._sessions():
            session.close()
        self.dismiss()
        self.changed.emit()

    def _hang_up(self, p):
        for pipe in [x for x, s in self.peers.items() if s.program is p]:
            self._drop(pipe)

    def _drop(self, pipe):
        if pipe in self.pending:
            del self.pending[pipe]
            pipe.abort()
            pipe.deleteLater()
            return
        session = self.peers.pop(pipe, None)
        if session is None:
            return
        self.waiting = [w for w in self.waiting if w[0] is not pipe]
        self.knocks = [k for k in self.knocks if k[0] is not pipe]
        session.close()
        with contextlib.suppress(RuntimeError):     # Qt is going, and took it along
            pipe.abort()
            pipe.deleteLater()
        self.changed.emit()

    def _accept(self):
        while self.server.hasPendingConnections():
            pipe = self.server.nextPendingConnection()
            pipe.setParent(None)        # ours: the server going away before a dropped one is deleted would delete it twice
            if len(self.pending) >= MAX_UNPROVEN:
                pipe.abort()
                pipe.deleteLater()
                continue
            challenge = secrets.token_hex(32).encode()
            self.pending[pipe] = challenge
            pipe.setReadBufferSize(200)
            pipe.disconnected.connect(lambda p=pipe: self._drop(p))
            pipe.readyRead.connect(lambda p=pipe: self._read(p))
            QTimer.singleShot(PROVE_MS, pipe, lambda p=pipe: self._expire_pending(p))
            pipe.write(challenge + b"\n")
            self._read(pipe)

    def _expire_pending(self, pipe):
        if pipe in self.pending:
            self._drop(pipe)

    def _prove(self, pipe):
        """Is this a bridge of a program you connected? It shows that it holds that program's key, and so does Jester."""
        said = re.fullmatch(rb"2 ([a-z][a-z0-9-]{1,30}) ([a-f0-9]{64})([a-f0-9]{64})\n", bytes(pipe.readLine()))
        client = said[1].decode() if said else ""
        key, both = self.keys.get(client), self.pending[pipe] + (said[2] if said else b"")
        if not key or client not in self.programs or not hmac.compare_digest(said[3], proof(key, b"bridge", client, both)):
            self._drop(pipe)
            return False
        if len(self.peers) >= MAX_CLIENTS:
            del self.pending[pipe]
            pipe.write(b"full\n")
            pipe.disconnectFromServer()
            QTimer.singleShot(1000, pipe, pipe.deleteLater)
            return False
        del self.pending[pipe]
        self.peers[pipe] = DesktopSession(self, self.programs[client])
        pipe.setReadBufferSize(MAX_LINE + 1)
        pipe.write(proof(key, b"desktop", client, both) + b"\n")
        self.changed.emit()
        return True

    def _read(self, pipe):
        if pipe in self.pending:
            if not pipe.canReadLine():
                if pipe.bytesAvailable() >= 199:
                    self._drop(pipe)
                return
            if not self._prove(pipe):
                return
        for _ in range(16):
            if pipe not in self.peers:
                return
            if not pipe.canReadLine():
                if pipe.bytesAvailable() > MAX_LINE:
                    self._drop(pipe)
                return
            line = bytes(pipe.readLine())
            try:
                if len(line) > MAX_LINE or pipe.bytesToWrite() > MAX_OUT:
                    raise ValueError
                msg = json.loads(line)
                if self.peers[pipe].waits(msg) and sum(w[0] is pipe for w in self.waiting) < MAX_WAITING:
                    self.waiting.append((pipe, msg, time.monotonic() + STATUS_S, None))
                    self.waiter.start()
                    continue
                if isinstance(msg, dict) and msg.get("method") == "notifications/cancelled" and isinstance(msg.get("params"), dict):
                    number = msg["params"].get("requestId")
                    gone = [w for w in self.waiting if w[0] is pipe and w[1]["id"] == number]
                    self.waiting = [w for w in self.waiting if w not in gone]
                    self.knocks = [k for k in self.knocks if k[0] is not pipe or k[1]["id"] != number]
                    for w in gone:
                        if w[3] is not None:        # the call that made the request is taken back, and the request with it
                            self.cancel(w[3])
                if isinstance(msg, dict) and self._knock(pipe, msg):
                    continue
                self._reply(pipe, msg)
            except (ValueError, RecursionError, TypeError):
                log.debug("a connected program sent something else than MCP", exc_info=True)
                self._drop(pipe)
                return
        QTimer.singleShot(0, self, lambda: self._read(pipe))

    def _reply(self, pipe, msg):
        session = self.peers[pipe]
        reply = session.rpc(msg)
        t = None
        if reply and isinstance(msg, dict) and msg.get("method") == "tools/call" and "structuredContent" in reply.get("result", {}):
            t = session.tickets.get(reply["result"]["structuredContent"].get("task_id"))
        if (t is not None and not t.over and (t.work.what is not None or t.kind in ("see", "phone")) and msg["params"]["name"] not in ("jester_status", "jester_cancel", "jester_tasks")
                and sum(w[0] is pipe for w in self.waiting) < MAX_WAITING):
            # A single step is soon over: its own call answers with the result, and the client needn't ask again.
            about = {**msg, "params": {"name": "jester_status", "arguments": {"task_id": t.id}}}
            self.waiting.append((pipe, about, time.monotonic() + STATUS_S, t))
            self.waiter.start()
            return
        if reply and pipe in self.peers:
            pipe.write(json.dumps(reply).encode() + b"\n")

    def _answer(self):
        """The questions whose request is over, or that have waited long enough. Only runs while there are any."""
        now = time.monotonic()
        ready = [w for w in self.waiting if now >= w[2] or not self.peers[w[0]].waits(w[1])]
        self.waiting = [w for w in self.waiting if w not in ready]
        for pipe, msg, *_ in ready:
            if pipe in self.peers:
                self._reply(pipe, msg)
        if not self.waiting:
            self.waiter.stop()

    # ------------------------------------------------------------ what you allowed

    def set_policy(self, p, mode, minutes=30, capabilities=(), apps=()):
        """When you are asked about this program. Only ever called by your click in Tools; no tool of a program leads here."""
        if mode not in agent_work.MODES:
            raise ValueError(mode)
        trust = None
        if mode == "full":
            trust = Grant.make(capabilities, apps, min(60, max(1, minutes)) * 60, self.runner._cancel_epoch, anywhere=not apps)
            if not trust.capabilities:
                mode, trust = "ask", None
        for s in self._sessions(p):
            s.grant = None
        before, p.mode, p.trust, p.epoch = p.mode, mode, trust, getattr(self.runner, "_cancel_epoch", 0)
        if mode != "full":
            agent_home.remember(p.id, mode=mode)
        self._told(p, before)

    def _told(self, p, before):
        """The mode is another one now: you see it, and the program hears that its tools are others."""
        if before != p.mode and "ask" in (before, p.mode):
            self._tools_changed(p)
        else:
            self.changed.emit()
        if self.line:
            QTimer.singleShot(0, self, self.pump)

    def revoke(self, p=None):
        """Nothing more without asking. What runs now goes on; the emergency stop ends that."""
        for one in [p] if p is not None else list(self.programs.values()):
            self.set_policy(one, "ask")

    def stop_all(self):
        """The emergency stop: everything Jester does ends now, every request is taken back, and no program has access any more."""
        for p in self.programs.values():
            self.set_policy(p, "ask")
            self.take(p)
        self.runner.stop()

    def _sessions(self, p=None):
        return [s for s in self.sessions if not s.closed and (p is None or s.program is p)]

    def left(self, session):
        """This connection is gone, and what was allowed to it alone."""
        self.changed.emit()

    def current(self, p):
        """The mode that holds now for this program: what you allowed ends with its time and with Stop."""
        over = not self.on(p) or p.trust is not None and p.trust.over(self.runner._cancel_epoch)
        if p.mode == "full" and over or p.mode != "ask" and p.until and p.epoch != self.runner._cancel_epoch:
            before, p.mode, p.trust = p.mode, "ask", None
            self._told(p, before)
        return p.mode if p.until else "ask"

    def grant_of(self, session):
        """What this connection may do now without a question, as far as it is a list."""
        mode = self.current(session.program)
        if session.grant is not None and (mode != "ask" or not session.program.until or session.grant.over(self.runner._cancel_epoch)):
            session.grant = None
            self.changed.emit()
        return session.program.trust if mode == "full" else session.grant

    def grants(self, p):
        """(what, seconds left, what it was used for) of what this program may do now without a question, for you to see."""
        if self.current(p) == "auto":
            return [("low-risk work", p.left_s, [])]
        found = [p.trust] if p.trust is not None else [g for s in self._sessions(p) if (g := self.grant_of(s))]
        return [(g.line(), g.left_s, list(g.last)) for g in dict.fromkeys(found)]

    # ------------------------------------------------------------ whose turn it is

    def available(self):
        """Nobody needs the screen: you aren't talking to Jester, and no task of yours runs or waits."""
        r = self.runner
        mine = [t.control for t in self.beside if t.control is not None]
        return (r.cfg.mode == "act" and r.free() and not r.background.asking
                and not any((b.running and getattr(b, "current", None) not in mine) or any(j not in mine for j in b.queue) for b in r.background._lanes()))

    def add(self, t):
        if t.work.lane == "sum":                    # touches nothing and tells nothing but what was asked
            t.outcome = {"summary": agent_work.direct.answer(t.work.what), "steps": 0, "calls": 0, "cost_usd": 0.0, "verified": True, "asked": 0}
            t.state, t.measures = "done", t.measured()
            return
        self.line.append(t)
        self.pump()

    def pump(self):
        """Begin what can begin. File work goes beside the screen, as much at once as this computer takes; everything else one after the other."""
        for t in list(self.line):
            if not self.on(t.session.program):
                continue                # taking its access away has ended it
            if t.epoch != self.runner._cancel_epoch:
                self._end(t, "cancelled", reason="Stopped on the computer")
            elif time.monotonic() > t.until:
                self._end(t, "expired", reason="It never got its turn")
        idle = self.box is None and self.on_screen is None and self.available()
        for t in list(self.line):
            allowed = self._allowed(t)
            if allowed and t.work.lane == "files":
                if len([x for x in self.beside if x.work.lane == "files"]) < self._slots():
                    self._begin(t)
            elif allowed and t.work.lane == "eyes":
                if sum(x.work.lane == "eyes" for x in self.beside) < MAX_LOOKS:
                    self._begin(t)
            elif allowed and t.work.lane == "tab":
                if self.runner.background.lane_external() is not None:
                    self._begin(t)
            elif idle:
                idle = False
                if allowed:
                    self._begin(t)
                else:
                    self._ask(t)
                    if self.box is None and self.on_screen is None:
                        idle = self.available()
        if self.line and not self.turn.isActive():
            self.turn.start()
        elif not self.line:
            self.turn.stop()

    def _slots(self):
        admission = getattr(self.runner.background, "admission", None)
        return admission.light_slots(self.runner.cfg.browser.get("capacity", "auto")) if admission is not None else 1

    def _allowed(self, t):
        """May it begin without a question? The one place where that is decided, for words and for single steps."""
        if t.approved or t.kind in ("android", "see", "phone"):
            return True             # the phone asks you itself; whether it may look is a choice you made for this program
        if t.kind != "work":
            return False
        w = t.work
        if w.lane == "files" and not t.checked:
            t.checked = True
            w.always = w.always or agent_work.question(self._box(), self.runner.cfg, w)
        t.free, t.why = False, w.always or ("It is a program for passwords or money." if agent_work.vault(w.app) else "")
        if t.why:
            return False
        mode, grant = self.current(t.session.program), self.grant_of(t.session)
        t.free = grant is not None and grant.covers(w)
        if t.free or w.reads or w.card:
            return True             # what it reads is shown to you, and what a card is for is asked when it is done: that is the question
        if mode == "auto":
            t.why = agent_work.sensitive(w)
            return not t.why
        t.why = w.out or ("This isn't part of what you allowed." if mode == "full" else "")
        return False

    def _box(self):
        kit = getattr(self.runner, "kit", None)
        return kit.worker_box(True) if kit is not None else None

    def _ask(self, t):
        self.line.remove(t)
        t.state, opened = "pending", time.monotonic()
        t.asks["request"] += 1
        who = t.session.program.name
        self.asked["task"] += 1
        more = agent_work.follows(t.work) if self.current(t.session.program) == "ask" and t.kind == "work" else ""
        if t.kind == "grant":
            title, text = f"Jester · Allow this task of {who}?", f"{t.grant.goal}\n\nWithout asking again:\n" + "\n".join(
                f"· {agent_work.CAPABILITIES[c]}" for c in agent_work.CAPABILITIES if c in t.grant.capabilities) + (
                f"\n\nOnly in: {', '.join(t.grant.apps)}" if t.grant.apps else "")
            note = (f"For {int(agent_work.TASK_S / 60)} minutes and at most {agent_work.TASK_STEPS} steps. The goal is what the program says, not "
                    "something Jester checks. Deleting, replacing, closing, sending, paying and passwords are still asked. Stop ends it.")
        elif t.work.what is not None:
            title, text = f"Jester · {who} asks", t.work.said + (f"\n\n{t.why}" if t.why else "")
            note = f"{who} asks for this. Jester does it by itself: no model is asked, and it costs nothing." + (
                f" Yes also covers {more} for the next {int(agent_work.TASK_S / 60)} minutes. Anything risky is still asked." if more else "")
        else:
            title, text = f"Jester · Run this task of {who}?", t.work.said + (f"\n\n{t.why}" if t.why else "")
            note = (f"{who} asks for this. Your models get what is on the screen for it and may cost money, within your limits. "
                    "Yes covers the whole task and its answer. Risky steps are still asked, and an answer that may be private is shown to you first.")

        def decide(allow):
            if not t.pending():
                return
            t.took["approval"] += time.monotonic() - opened
            if not allow or t.epoch != self.runner._cancel_epoch or not (t.kind == "grant" or self.available()):
                self._end(t, "denied")
            elif t.kind == "grant":
                if self.current(t.session.program) != "ask":
                    self._end(t, "denied")
                else:
                    # The time begins with your yes, not while the question waited.
                    t.grant.until, t.grant.wall = time.monotonic() + agent_work.TASK_S, time.time() + agent_work.TASK_S
                    t.session.grant = t.grant
                    self._end(t, "done")
                    self.changed.emit()
            else:
                t.approved = True
                if more:
                    grant = self.grant_of(t.session) or Grant.make((), (), agent_work.TASK_S, t.epoch, owner=t.session)
                    grant.widen(t.work, agent_work.TASK_S, agent_work.TASK_STEPS)
                    t.session.grant = grant
                    self.changed.emit()
                if t.work.lane == "tab" and self.runner.background.lane_external() is None:
                    t.state = "queued"          # its turn comes, and needs no second question
                    self.line.insert(0, t)
                else:
                    self._begin(t)
            self.pump()

        self.confirm(title, text, note, decide, ticket=t)

    def _begin(self, t):
        if t in self.line:
            self.line.remove(t)
        t.state, t.since = "running", time.monotonic()
        if t.free and not t.approved and (grant := self.grant_of(t.session)) is not None:
            grant.take(t.work)
            self.changed.emit()
        if t.kind in ("see", "phone"):
            self.beside.append(t)
            return self._look(t)
        if t.kind == "work" and t.work.lane == "files":
            self.beside.append(t)
            box, hide = self._box(), self.runner.cfg.observation.get("hide_sensitive", True)
            threading.Thread(target=lambda: self.completed.emit(t, agent_work.do_files(box, t.work, t.cancel, hide)),
                             name="jester-agent-files", daemon=True).start()
            return
        try:
            def finished(result, _):
                self.completed.emit(t, result)

            if t.kind == "android":
                t.control = self.runner.background.start_external_phone(
                    t.session.program.phone, t.work.said, t.epoch, finished) if self.phone_ready(t.session.program) else None
                self.beside.append(t)
            elif t.work.lane == "tab":
                t.control = self.runner.background.start_external_tab(t.work.said, t.epoch, finished, self.current(t.session.program) == "full" and t.free)
                self.beside.append(t)
            else:
                self.on_screen = t
                full = self.current(t.session.program) == "full" and t.free
                more = {"routine": True} if full else {}
                if t.work.what is None and not t.approved:
                    more["ask_closing"] = True
                if t.work.what is not None:
                    more |= {"direct": t.work.what, "agreed": frozenset({t.work.always} if t.approved and t.work.always else ())}
                if t.work.card and not t.approved and not full:
                    more["ask_act"] = f"{t.work.said}?"
                t.control = self.runner.start_external(t.work.said, t.epoch, finished, **more)
        except Exception:
            log.exception("couldn't start a request")
            t.control = None
        if t.control is None:
            self._end(t, "failed")

    def _end(self, t, state, **more):
        """This request is over. What another one holds isn't touched."""
        for group in (self.line, self.beside):
            if t in group:
                group.remove(t)
        if self.on_screen is t:
            self.on_screen = None
        if t.since:
            t.spent += time.monotonic() - t.since
            t.since = 0.0
        t.seen = None                                       # whole pictures of your screen: not kept with what is over
        if isinstance(what := t.work.what, Direct) and "seen" in what.args:
            t.work = replace(t.work, what=what._replace(args={k: v for k, v in what.args.items() if k != "seen"}))
        if not t.over:
            t.state = state
            if state in ("denied", "cancelled", "expired"):
                t.outcome = {k: v for k, v in t.outcome.items() if k != "summary"}
            t.measures = t.measured()
            t.outcome |= {**more, "asked": t.asks.total(), **({"worked_s": round(t.spent, 2)} if t.spent else {})}
        if (number := t.session.reads.pop(t.id, None)) is not None:
            t.session.tickets.pop(t.id, None)
            self._read_over(t, number)
        if self.line:
            QTimer.singleShot(0, self, self.pump)
        elif not self.beside and self.on_screen is None:
            self.tidy.start()

    def cancel(self, t):
        """Take back this one request."""
        if t.over:
            return
        if t in self.beside and t.work.lane == "files" and not t.session.closed:
            t.cancel.set()                      # its thread says whether it was already done: never call a made file cancelled
            return
        t.cancel.set()
        asking = self.box is not None and getattr(self.box, "ticket", None) is t
        handle, t.control = t.control, None
        self._end(t, "cancelled")
        if handle is not None:
            if t.kind == "android" or t.work.lane == "tab":
                for bg in self.runner.background._lanes():
                    bg.drop(lambda job: job is handle)
                    bg.stop_current(handle)
            else:
                self.runner.cancel_external(handle)
        if asking:
            self.dismiss()

    def dismiss(self):
        box, self.box = self.box, None
        if box:
            box.reject()

    def report_bug(self, p, tried, happened):
        """Show it to you. One at a time, so that nobody can fill your screen with them."""
        if self.bug is not None:
            return {"state": "unavailable", "reason": "The user still has another report in front of them. One is enough; go on with the task."}
        if time.monotonic() < self.bug_after:
            return {"state": "unavailable", "reason": "There was a report a moment ago. Put everything into one."}

        def over():
            self.bug, self.bug_after = None, time.monotonic() + 60
        self.bug = agent_report.Report(tried, happened, p.name, over)
        self.bug.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.bug.show()
        return {"state": "shown", "reason": "The user has it on the screen now and decides. Nothing was sent. Go on with the task; don't wait for it."}

    def confirm(self, title, text, note, callback, image=None, ticket=None):
        box = QMessageBox(QMessageBox.Icon.Question, title, "", QMessageBox.StandardButton.Yes |
                          QMessageBox.StandardButton.No)
        self.box, box.ticket = box, ticket
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setInformativeText(note)
        if image:
            from PySide6.QtGui import QPixmap
            pixmap = QPixmap()
            if not pixmap.loadFromData(image):
                self.dismiss()
                callback(False)
                return
            box.setIconPixmap(pixmap.scaled(900, 560, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                              if pixmap.width() > 900 or pixmap.height() > 560 else pixmap)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        yes = box.button(QMessageBox.StandardButton.Yes)
        yes.setEnabled(False)
        QTimer.singleShot(800, box, lambda: yes.setEnabled(True))
        QTimer.singleShot(60000, box, box.reject)

        def done(value):
            if self.box is box:
                self.box = None
                callback((ticket is None or self.on(ticket.session.program)) and value == QMessageBox.StandardButton.Yes)
                self.pump()
                self._open_door()
            box.deleteLater()

        box.finished.connect(done)
        box.open()

    def _look(self, t):
        """Looking and waiting, in a thread of its own: agent_eyes.py. Your mouse and keyboard aren't needed for it."""
        from . import agent_eyes
        if self.eyes is None:
            self.eyes = agent_eyes.Eyes(self)
        t.ask["own"] = self._own_windows()

        def read():
            try:
                got = self.eyes.do(t)
            except Exception:
                log.exception("couldn't look at the screen")
                got = agent_eyes.Refused("The screen couldn't be read.")
                if "ended" in t.outcome:        # the step itself counts
                    got = agent_eyes.Look({"screen": got.why}, ok=t.outcome.pop("ended") == "done")
            self.captured.emit(t, got)

        threading.Thread(target=read, name="jester-agent-eyes", daemon=True).start()

    def _stopped(self, t):
        return t.epoch != self.runner._cancel_epoch

    @staticmethod
    def _own_windows():
        """Where Jester's own windows are, as the mouse counts: they are never part of a picture."""
        mine = [w for w in QApplication.topLevelWidgets() if w.isVisible() and not type(w).__module__.startswith("jester_desktop.hud")] if isinstance(QApplication.instance(), QApplication) else []
        if not mine:
            return []
        if sys.platform == "darwin":
            return [(float(g.x()), float(g.y()), float(g.width()), float(g.height())) for g in (w.frameGeometry() for w in mine)]
        from . import launcher
        return list(launcher.bounds([int(w.winId()) for w in mine]).values())

    def follow(self, session):
        """It follows the live view, or stopped to. The screen is compared only while somebody does."""
        from . import agent_eyes
        if self.eyes is None:
            self.eyes = agent_eyes.Eyes(self)
        if session.watching:
            self.eyes.follows.setdefault(session, None)
            self.live.start(round(self.eyes.parts[3] * 1000))
        else:
            self.eyes.follows.pop(session, None)
        self.changed.emit()

    def _live(self):
        """One comparison for everybody who follows. It takes longer pauses while nothing moves."""
        eyes = self.eyes
        for s in [s for s in eyes.follows if s.closed or not s.watching or not self.on(s.program) or self.shares(s.program) != "live"]:
            eyes.follows.pop(s, None)
            s.watching = False
        if not eyes.follows:
            self.live.stop()
            self._eyes_rest()
            return self.changed.emit()
        if eyes.comparing or self.on_screen is not None or any(t.work.lane == "eyes" for t in self.beside):
            return None
        eyes.comparing = True

        def read():
            try:
                moved = eyes.moved()
            except Exception:
                log.debug("couldn't compare the screen", exc_info=True)
                moved = []
            self.moved.emit(moved)

        threading.Thread(target=read, name="jester-agent-live", daemon=True).start()

    def _moved(self, moved):
        self.eyes.comparing = False
        line = b'{"jsonrpc": "2.0", "method": "notifications/resources/updated", "params": {"uri": "jester://screen/live"}}\n'
        for pipe, s in self.peers.items():
            if s in moved and s.watching and self.on(s.program) and pipe.bytesToWrite() < MAX_OUT:
                pipe.write(line)
        calm = round(self.eyes.parts[3] * 1000)
        self.live.setInterval(calm if moved else min(5000, max(calm, round(self.live.interval() * 1.3))))

    def read_live(self, session, number):
        """It wants to see it now: the same look as jester_observe, with a picture."""
        t = Ticket(session, "see", Work("Look at the screen", lane="eyes"), self.runner._cancel_epoch)
        t.ask = {"detail": "both", "area": "screen" if session.program.whole else "window"}
        session.reads[t.id] = number
        session.tickets[t.id] = t
        self.add(t)

    def _read_over(self, t, number):
        from . import agent_eyes
        pipe = next((x for x, s in self.peers.items() if s is t.session), None)
        if pipe is None:
            return
        ok = t.state == "done" and self.on(t.session.program)
        body = {"result": agent_eyes.contents({k: v for k, v in t.outcome.items() if k != "asked"}, t.image)} if ok else {
            "error": {"code": -32002, "message": str(t.outcome.get("reason") or "The screen can't be shown now.")}}
        t.image = None
        pipe.write(json.dumps({"jsonrpc": "2.0", "id": number, **body}).encode() + b"\n")

    def _eyes_rest(self):
        """Nobody has access: what was needed for looking is let go."""
        if self.eyes is not None and not any(p.until for p in self.programs.values()) and not any(t.work.lane == "eyes" for t in self.beside):
            self.live.stop()
            self.eyes.rest()
            self.eyes = None

    def _seen(self, t, got):
        """What it looked at is here. Between then and now you may have changed your mind."""
        from . import agent_eyes
        if t.state != "running":
            return
        p = t.session.program
        if self._stopped(t) or t.cancel.is_set() or not self.on(p) or self.shares(p) == "off":
            return self._end(t, "cancelled")
        if isinstance(got, agent_eyes.Refused):
            return self._end(t, "unavailable", reason=got.why)
        state = "done" if got.ok else "failed"
        if not (p.look_first and (got.image or got.controls)):
            got.hand_over(t)
            return self._end(t, state)

        def share(allow):
            if t.state != "review":
                return
            if not allow or self._stopped(t) or self.shares(p) == "off":
                got.withhold(t)
                return self._end(t, "denied" if t.kind == "see" else state)
            got.hand_over(t)
            self._end(t, state)

        self._review(t, f"Jester · Share this with {p.name}?", "Share this picture?" if got.image else got.words(),
                     f"{p.name} asked to see this. Check it for private data. Only Yes gives it away.", share, got.image[1] if got.image else None)

    def _after(self, t, result):
        """The step is done; what the screen shows now goes back with it."""
        t.took["act"] += time.monotonic() - t.since
        if self.on_screen is t:
            self.on_screen = None
        t.seen = getattr(result, "seen", None)
        self.beside.append(t)
        self._look(t)

    def _review(self, t, title, text, note, share, image=None):
        """Show it to you before it is given away. Another request's question comes first if one is open."""
        if t.state != "review":
            t.state, began = "review", time.monotonic()
            if t.since:
                t.spent, t.since = t.spent + time.monotonic() - t.since, 0.0
            answer = share

            def share(allow):
                t.took["share"] += time.monotonic() - began
                answer(allow)
        if self.box is not None or self.on_screen not in (None, t) or not self.available():
            if self.on(t.session.program) and t.state == "review":
                QTimer.singleShot(TURN_MS, self, lambda: t.state == "review" and (
                    self._end(t, "cancelled") if self._stopped(t) else self._review(t, title, text, note, share, image)))
            return
        t.asks["share"] += 1
        self.asked["share"] += 1
        self.confirm(title, text, note, share, image, t)

    def _finish(self, t, result):
        if t.state != "running":
            return
        handle, t.control = t.control, None
        if result is None or self._stopped(t) or not self.on(t.session.program):
            return self._end(t, "cancelled")
        usage, spans = result.usage, getattr(result, "spans", None) or {}
        for category, waited in getattr(result, "cards", ()):
            kind = "other_company" if category == "other_company" else "action"
            t.asks[kind] += 1
            self.asked[kind] += 1
            t.took["action_approval"] += waited
            t.spent -= min(waited, t.spent + time.monotonic() - t.since)        # your time, not its own
        for key, seconds in spans.items():
            t.took[key] += seconds
        t.took["model"] += sum(row.get("model_ms", 0.0) + row.get("ground_ms", 0.0) for row in getattr(result, "timings", None) or []) / 1000
        # A number you can add up, and beside it how many calls nobody knows the price of. Nothing unknown is called free.
        t.outcome = dict(steps=result.steps, calls=usage.calls, verified=result.verified, cost_usd=round(usage.cost_usd, 6),
                         calls_without_a_price=usage.unknown_cost_calls)
        if t.kind == "android":
            t.outcome["device"] = "android"
            if handle and handle.phone_stage in ("unknown", "starting", "running"):
                t.outcome = dict(device="android", steps=None, calls=None, cost_usd=None, calls_without_a_price=None, verified=None)
                return self._end(t, "failed", reason="No final phone report. Check the phone before retrying.")
            if result.status in ("unavailable", "denied", "expired"):
                return self._end(t, result.status)
        final = "done" if result.success else "cancelled" if result.status in ("stopped", "cancelled") else "failed"
        summary = hide_secrets(result.summary or "")[:1500]
        if final == "done" and t.work.lane == "files" and not t.approved and not t.work.reads and (tell := getattr(self.runner, "_toast", None)):
            tell(f"For {t.session.program.name}: {summary}")
        if final == "failed" and t.work.what is not None and t.work.what.kind != "files" and t.session.program.run == "hybrid":
            # It stays failed: a model costs money and sees the screen, and nobody asked for one.
            t.outcome["hint"] = ("No model was used. Look at the reason first; if the user wants Jester's own models to try, "
                                 "call jester_task again with use_model true.")
        if t.ask and final != "cancelled" and self.shares(t.session.program) != "off":
            # What the screen shows now goes back with the same answer.
            t.outcome |= {"summary": summary, "ended": final}
            return self._after(t, result)
        if not summary or final == "cancelled":
            return self._end(t, final)
        if t.work.reads:
            grant = self.grant_of(t.session)
            why = "" if grant is not None and "read" in grant.capabilities and grant.covers(t.work) or final == "failed" else "It is from your files."
        elif t.kind == "android":
            grant = self.grant_of(t.session)
            why = "" if grant is not None and "read" in grant.capabilities else "It is from your phone, and Jester can't tell here what was looked at for it."
        else:
            why = "" if result.plain else agent_work.private(t.work.said, result.summary, getattr(result, "places", ()))
        if not why:
            return self._end(t, final, summary=summary.replace(str(Path.home()), "~"))

        def share(allow):
            if t.state == "review":
                more = {"summary": summary} if allow and not self._stopped(t) else {"withheld": "The user kept the answer to themselves."}
                self._end(t, final, **more)

        if self.on_screen is t:
            self.on_screen = None
        self._review(t, "Jester · Share this result?", (t.work.said + ":\n\n" if t.work.reads else "") + summary,
                     f"{why} Yes gives this text to {t.session.program.name}. No tells it only that the task is over, and what it cost.", share)
