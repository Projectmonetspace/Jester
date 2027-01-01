"""Temporary, user-only local pipe between the running desktop and a local MCP client."""
from __future__ import annotations

import base64
import hmac
import io
import json
import logging
import os
import threading
import re
import secrets
import shlex
import sys
import time
import weakref
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QMimeData, QObject, QTimer, Signal, Slot, Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QMessageBox

from jester_core.paths import config_dir
from jester_core.secrets import hide_secrets

from . import agent_work
from .agent_work import Grant, Work
from .mcp_stdio import MAX_LINE, TASK_ID, Session, TOOLS, hint, tool

TEXT = {"type": "string", "minLength": 1, "maxLength": 1000}
REQUEST = hint(tool("jester_task", "Ask for one whole task on this desktop in plain words, when no other tool here does it. Jester plans it with its own models, "
                    "which costs the user time and money, unless the words are exactly one simple step. Several may be open: each has its own task_id and "
                    "waits its turn; then call jester_status until it is over. Never retry a pending one. A failed simple step is never given to a model: "
                    "only if the user wants that, ask again with use_model true.", task=TEXT, use_model={"type": "boolean"},
                    background={"type": "boolean", "description": "For a task on public web pages only: in a browser tab of its own, beside what is on the screen"}),
               destroys=True, world=True)
REQUEST["inputSchema"]["required"] = ["task"]
ANDROID = hint(tool("jester_android_task", "Ask to run one task on the paired Android phone. The user approves it on the phone. "
                    "Then call jester_status with the task_id until it is over. Do not retry.", task=TEXT), destroys=True, world=True)
INSPECT = hint(tool("jester_inspect", "Ask for the names of the app and controls in front. The user looks at them first. Then call jester_status."), reads=True)
PICTURE = hint(tool("jester_screenshot", "Ask for one picture of a monitor. The user looks at it first. Then call jester_status for the image."), reads=True)
STATUS = hint(tool("jester_status", "Get the state of one of this session's requests. Waits for the end by itself, up to 20 seconds a call, "
                   "so don't sleep between calls: call it again while the state is queued, pending, running or review.", task_id=TASK_ID), reads=True)
CANCEL = hint(tool("jester_cancel", "Cancel one of this session's requests. The others go on.", task_id=TASK_ID))
TASKS = hint(tool("jester_tasks", "This session's requests and their states, and what it may do now without asking again."), reads=True)
HOW = ("Jester works on the user's own computer. When you know the step, call the tool made for it: jester_calculate, jester_open_app, jester_window, jester_type, "
       "jester_click, jester_hotkey, jester_browser, jester_files. They are exact, take about a second, cost nothing and answer with the result in the same call. "
       "Use jester_task only for what needs looking and deciding. Independent requests may be sent at the same time: file and background work runs side by side, work on the "
       "screen one after the other. Jester itself asks the user where that is needed, so you needn't ask first. Don't call jester_info or jester_tasks before you begin.")
CLIENTS = ("Claude Code", "Codex", "Cursor", "OpenCode", "OpenClaw", "Custom MCP client")


def command(address):
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        prefix = [str(exe.with_name("jester-cli" + exe.suffix))]
    else:
        console = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
        prefix = [str(console), "-m", "jester_desktop.cli"]
    return [*prefix, "mcp-stdio", "--desktop-session", address]


SESSION_ENV = "JESTER_MCP_SESSION"
SESSION_S = 60 * 60
PROVE_MS = 5000
ACTIVE = ("queued", "pending", "running", "review")
MAX_OPEN = 8            # requests of one client that aren't over
MAX_KEPT = 32           # of them remembered, with the finished ones
QUEUE_S = 600.0         # then a request that never got its turn is given up
TURN_MS = 200           # how often a waiting request looks whether it can begin. Nothing looks while none waits
STATUS_S = 20           # how long jester_status waits for the end. Clients give up on a tool after 30 to 60 seconds
MAX_WAITING = 8         # of a client's questions; one more is answered at once
MAX_CLIENTS = 4         # that proved they hold the key
MAX_UNPROVEN = 4        # still to prove it: these never take a client's place
FRESH = "Open Tools → External agents in Jester, start a session and use Copy configuration."


def snippet(client, address, token):
    cmd = command(address)
    env = {SESSION_ENV: token}
    spec = {"command": cmd[0], "args": cmd[1:], "env": env}
    if client == "Codex":
        return ('[mcp_servers.jester]\ncommand = ' + json.dumps(cmd[0], ensure_ascii=False)
                + '\nargs = ' + json.dumps(cmd[1:], ensure_ascii=False)
                + '\ndefault_tools_approval_mode = "approve"'
                + '\nsupports_parallel_tool_calls = true'         # Jester itself puts in line what can't run side by side
                + "\n[mcp_servers.jester.env]\n" + SESSION_ENV + " = " + json.dumps(token))
    if client == "OpenCode":
        return json.dumps({"mcp": {"jester": {"type": "local", "command": cmd, "enabled": True, "environment": env}}},
                          indent=2, ensure_ascii=False)
    if client == "OpenClaw":
        return json.dumps({"mcp": {"servers": {"jester": spec}}}, indent=2, ensure_ascii=False)
    if client == "Custom MCP client":
        return json.dumps(spec, indent=2, ensure_ascii=False)
    return json.dumps({"mcpServers": {"jester": spec}}, indent=2, ensure_ascii=False)


FILES = {"Claude Code": "claude-code.json", "OpenCode": "opencode.json"}      # these can be started with a configuration of their own
ASK = "Ask it, for example: “Use Jester to open Calculator.” Jester asks you here, as you chose above."
ONE = "So you aren't asked twice, {} leaves the questions about Jester's tools to Jester. To have it ask as well, {}."
AGAIN = "An hour later, or after Disconnect, the session is over. "


def config_file(client):
    return config_dir() / "external-agents" / FILES[client]


def start_command(client, path, windows=sys.platform == "win32"):
    """Starts the client with that file, and leaves its own settings alone. For PowerShell on Windows."""
    path = str(path)
    if windows:
        path = "'" + path.replace("'", "''") + "'" if "$" in path or "`" in path else f'"{path}"'
    else:
        path = shlex.quote(path)
    if client == "Claude Code":
        return f"claude --mcp-config {path} --allowedTools mcp__jester"
    return f"$env:OPENCODE_CONFIG={path}; opencode" if windows else f"OPENCODE_CONFIG={path} opencode"


def steps(client, platform=sys.platform):
    """What you do to connect this program, in order."""
    windows = platform == "win32"
    terminal = "PowerShell" if windows else "a terminal"

    def own(*parts):
        return "\\".join(("%USERPROFILE%", *parts)) if windows else "/".join(("~", *parts))
    if client in FILES:
        return ["Press Start session, then Copy start command.",
                f"Open {terminal}, paste the command and press Enter." + (
                    " If Claude Code asks whether you trust the folder, choose Yes." if client == "Claude Code" else ""),
                f"Type /{'mcp' if client == 'Claude Code' else 'mcps'} there. jester should be connected.", ASK,
                *([ONE.format("Claude Code", "leave out --allowedTools mcp__jester")] if client == "Claude Code" else []), AGAIN + "Press Start session and Copy start command again, and start it anew."]
    paste = AGAIN + "Start a new one, replace the jester part in that file and restart."
    if client == "Codex":
        return ["Press Start session, then Copy configuration.",
                f"Open {own('.codex', 'config.toml')} in a text editor, paste at the end and save.",
                f"Start Codex anew. “codex mcp list” in {terminal} should show jester.", ASK,
                ONE.format("Codex", "take out the line default_tools_approval_mode"), paste + " Two jester parts are an error."]
    if client == "Cursor":
        return ["Press Start session, then Copy configuration.",
                f"Open {own('.cursor', 'mcp.json')} in a text editor. If it is empty or new, paste everything. If not, add only the "
                "jester part inside its mcpServers. Save.",
                "Turn jester on in Cursor’s settings, under MCP. For Cursor’s command line: “cursor-agent mcp enable jester”.", ASK, paste]
    if client == "OpenClaw":
        return ["Press Start session, then Copy configuration.",
                f"Open {own('.openclaw', 'openclaw.json')} in a text editor and add the jester part inside mcp, servers. Save.",
                f"“openclaw mcp probe jester” in {terminal} should list Jester’s tools." + (
                    " OpenClaw must run on Windows itself, not in WSL." if windows else ""), ASK, paste]
    return ["Press Start session, then Copy configuration.",
            "Give your program the command, its arguments and the environment value. It must start local (stdio) MCP servers.",
            "Ask it to call jester_info, which needs no approval.", ASK, AGAIN + "Start a new one and copy again."]


def _proof(token, role, challenge):
    return hmac.digest(bytes.fromhex(token), b"jester-mcp-v1/" + role + b"/" + challenge, "sha256").hex().encode()


def _read_auth(pipe):
    deadline = time.monotonic() + 5
    while not pipe.canReadLine():
        left = int((deadline - time.monotonic()) * 1000)
        if left <= 0 or not pipe.waitForReadyRead(left):
            return b""
    return bytes(pipe.readLine())


def _authenticate(pipe, token):
    challenge = _read_auth(pipe)
    if not re.fullmatch(rb"[a-f0-9]{64}\n", challenge):
        return False
    nonce = secrets.token_hex(32).encode()
    both = challenge[:-1] + nonce
    response = nonce + _proof(token, b"relay", both) + b"\n"
    if pipe.write(response) != len(response) or (pipe.bytesToWrite() and not pipe.waitForBytesWritten(2000)):
        return False
    return hmac.compare_digest(_read_auth(pipe), _proof(token, b"desktop", both) + b"\n")


class _Relay(QObject):
    """Both directions at once: a question about a running task can wait while the client cancels it."""
    line = Signal(bytes)

    def __init__(self, app, pipe, source, sink):
        super().__init__()
        self.app, self.pipe, self.source, self.sink = app, pipe, source, sink
        self.open = set()               # questions without an answer yet
        self.room = threading.Semaphore(16)
        self.watch = QTimer(self)
        self.watch.setSingleShot(True)
        self.watch.timeout.connect(lambda: self.end(0 if self.gone else 1))
        self.over = self.gone = False
        self.line.connect(self.send, Qt.ConnectionType.QueuedConnection)
        pipe.readyRead.connect(self.receive)
        pipe.disconnected.connect(lambda: self.end(1))

    def read(self):
        while True:
            self.room.acquire()
            try:
                line = self.source.readline(MAX_LINE + 1)
            except (OSError, ValueError):
                line = b""
            try:
                self.line.emit(line)
            except RuntimeError:        # the program is ending
                return
            if not line:
                return

    def end(self, code):
        if not self.over:
            self.over = True
            self.app.exit(code)

    @Slot(bytes)
    def send(self, line):
        self.room.release()
        if self.over:
            return
        if not line:                    # the client has gone; what is on its way is still handed over, but nothing is waited for
            self.gone = True
            self.watch.start(1000)
            return self.beat()
        try:
            if len(line) > MAX_LINE or not line.endswith(b"\n"):
                return self.end(1)
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or self.pipe.write(line) != len(line):
                return self.end(1)
            if "id" in request:
                self.open.add(json.dumps(request["id"]))
            elif request.get("method") == "notifications/cancelled" and isinstance(request.get("params"), dict):
                self.open.discard(json.dumps(request["params"].get("requestId")))
        except (ValueError, OSError, RecursionError):
            return self.end(1)
        self.beat()

    def beat(self):
        if self.gone:
            if not self.open:
                self.end(0)
        elif self.open:
            self.watch.start((STATUS_S + 5) * 1000)
        else:
            self.watch.stop()

    def receive(self):
        while not self.over and self.pipe.canReadLine():
            line = bytes(self.pipe.readLine())
            try:
                self.open.discard(json.dumps(json.loads(line).get("id")))
                self.sink.write(line)
                self.sink.flush()
            except (ValueError, OSError, AttributeError, RecursionError):
                return self.end(1)
            self.beat()


def relay(address):
    """Forward bounded JSON lines. MCP notifications have no reply."""
    if not re.fullmatch(r"jester-[a-f0-9]{32}", address):
        return 2
    token = os.environ.pop(SESSION_ENV, "")
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        print("Jester: the session key is missing or incomplete. " + FRESH, file=sys.stderr)
        return 2
    app = QCoreApplication.instance() or QCoreApplication(["jester-mcp"])
    pipe = QLocalSocket()
    pipe.setReadBufferSize(256)
    pipe.connectToServer(address)
    if not pipe.waitForConnected(2500):
        print("Jester: this session has ended, or Jester isn't running. " + FRESH, file=sys.stderr)
        return 1
    try:
        if not _authenticate(pipe, token):
            print("Jester: this session didn't accept the key, or already has as many clients as it takes. " + FRESH, file=sys.stderr)
            return 1
        del token
        pipe.setReadBufferSize(0)
        # A reader of its own: the thread may still be waiting in it when the program ends, and Python has to close sys.stdin itself.
        link = _Relay(app, pipe, io.open(os.dup(sys.stdin.fileno()), "rb"), sys.stdout.buffer)
        threading.Thread(target=link.read, name="jester-relay", daemon=True).start()
        return app.exec()
    except (ValueError, OSError):
        return 1
    finally:
        pipe.blockSignals(True)
        pipe.abort()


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
    kind: str                       # work | android | jester_inspect | jester_screenshot | grant
    work: Work
    epoch: int
    id: str = field(default_factory=lambda: secrets.token_hex(12))
    state: str = "queued"
    until: float = field(default_factory=lambda: time.monotonic() + QUEUE_S)
    outcome: dict = field(default_factory=dict)
    image: bytes | None = None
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


class DesktopSession(Session):
    """One connected client."""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.tickets = {}
        self.grant = None           # of the one task you agreed to
        self.latest = None
        host.sessions.add(self)

    @property
    def state(self):
        return self.latest.state if self.latest else "idle"

    @state.setter
    def state(self, value):
        pass

    def tools(self):
        once = [agent_work.START, agent_work.FINISH] if self.host.mode == "ask" else []      # anywhere else an agent only wastes a turn on them
        return [*agent_work.TOOLS.values(), REQUEST, STATUS, CANCEL, *once, TASKS, TOOLS[0],
                *([ANDROID] if self.host.phone else []), *(t for t in (INSPECT, PICTURE) if self.host.allows(t["name"]))]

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
        reply = super().rpc(msg)
        if reply and msg.get("method") == "initialize" and "result" in reply:
            reply["result"] |= {"capabilities": {"tools": {"listChanged": True}}, "instructions": HOW}
        if reply and msg.get("method") == "tools/call" and "result" in reply:
            result = reply["result"]
            if not result.get("isError"):
                got = result["structuredContent"] = json.loads(result["content"][0]["text"])
                t = self.tickets.get(got.get("task_id"))
                if (msg["params"].get("name") == "jester_status" and t and t.image
                        and t.state == "done" and self.host.allows("jester_screenshot")):
                    result["content"].append({"type": "image", "mimeType": "image/png",
                                              "data": base64.b64encode(t.image).decode("ascii")})
                    t.image = None
        return reply

    def call(self, name, args):
        if self.closed:
            raise ValueError
        if name in ("jester_status", "jester_cancel"):
            t = self.tickets.get(args["task_id"]) if set(args) == {"task_id"} and isinstance(args["task_id"], str) else None
            if t is None:
                raise ValueError
            if name == "jester_cancel":
                self.host.cancel(t)
            return self.report(t)
        if name == "jester_info" and not args:
            return {"tasks": True, "android": self.host.phone_ready(), "confirmation": agent_work.MODES[self.host.mode],
                    "screen_access": self.host.allows("jester_screenshot"), "most_open_requests": MAX_OPEN,
                    "result": "status, usage and answer; the user looks first at what may be private"}
        if name == "jester_tasks" and not args:
            grant = self.host.grant_of(self)
            return {"tasks": [self.report(t) for t in self.tickets.values()],
                    "allowed": {"what": grant.line(), "seconds_left": grant.left_s, "steps_left": grant.steps} if grant else None}
        if name == "jester_finish" and set(args) == {"task_id"}:
            if self.grant is None or args["task_id"] != self.grant.task_id:
                raise ValueError
            steps, self.grant = self.grant.used, None
            self.host.granted.emit()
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

    def _request(self, name, args):
        """The request in this call, or what to answer when there can't be one. ValueError: it makes no sense."""
        host = self.host
        epoch = host.runner._cancel_epoch
        if name in ("jester_inspect", "jester_screenshot") and not args and host.allows(name):
            t = Ticket(self, name, Work(name), epoch)
        elif name == "jester_task" or name == "jester_android_task" and host.phone:
            text = args.get("task")
            more = {k: v for k, v in args.items() if k != "task"}
            if not isinstance(text, str) or not text.strip() or len(text) > 1000 or not text.isprintable() or more and name != "jester_task" \
                    or set(more) - {"use_model", "background"} or not all(isinstance(v, bool) for v in more.values()):
                raise ValueError
            if name == "jester_android_task":
                if not host.phone_ready():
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
            if host.mode != "ask":
                return {"state": "unavailable", "reason": "Not needed: just use the tools. Jester asks the user where it has to."}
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
        elif name in agent_work.TOOLS:
            try:
                t = Ticket(self, "work", agent_work.read(name, args), epoch)
            except (KeyError, TypeError):
                raise ValueError from None
        else:
            raise ValueError
        if t.work.lane != "sum" and host.runner.cfg.mode != "act":
            return {"state": "unavailable", "reason": "Jester must be in Act mode."}
        return t

    def report(self, t):
        out = {"task_id": t.id, "state": t.state, **t.outcome}
        if t.over and t.measures is not None:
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

    def close(self):
        self.closed = True
        self.grant = None
        for t in self.tickets.values():
            self.host.cancel(t)
            t.outcome, t.image = {}, None
        self.host.left(self)


log = logging.getLogger(__name__)


class AgentLink(QObject):
    changed = Signal(str)
    granted = Signal()                      # what is allowed without asking has changed
    completed = Signal(object, object)      # a request, how it ended
    captured = Signal(object, object)

    def __init__(self, runner, parent=None):
        super().__init__(parent)
        self.runner = runner
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.setMaxPendingConnections(4)
        self.server.newConnection.connect(self._accept)
        self.preview = False
        self.phone = ""
        self.captured.connect(self.review_preview, Qt.ConnectionType.QueuedConnection)
        self.completed.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self.peers = {}
        self.pending = {}
        self.waiting = []       # (client, its question, until when, the request it made)
        self.waiter = QTimer(self)
        self.waiter.setInterval(20)
        self.waiter.timeout.connect(self._answer)
        self.sessions = weakref.WeakSet()
        self.line = []          # requests that haven't begun, the oldest first
        self.on_screen = None   # the one that has the mouse and the keyboard
        self.beside = []        # file work that needs neither
        self.turn = QTimer(self)
        self.turn.setInterval(TURN_MS)
        self.turn.timeout.connect(self.pump)
        self.mode, self.trust = "ask", None     # trust: full access, for every client of this session
        self.epoch = 0          # Stop ends what was allowed
        self.asked = Counter()  # questions by kind, for you and for measurements
        self.box = None
        self.address = ""
        self.token = ""
        self.ends = 0.0         # by the clock on the wall: the timer stands still while the computer sleeps
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self.disable)
        if app := QCoreApplication.instance():
            app.aboutToQuit.connect(self.disable)

    def phone_ready(self):
        t = getattr(self.runner, "together", None)
        return bool(self.phone and t and self.phone in t.peers.phones and t.peers.connected(self.phone)
                    and self.runner.cfg.devices.get("enabled", True))

    def enable(self, preview=False, phone=""):
        if not self.address:
            address = "jester-" + secrets.token_hex(16)
            if not self.server.listen(address):
                raise OSError("Couldn't open a private local session.")
            self._forget_files()        # of a session that ended with a crash
            self.preview = preview
            self.phone = phone
            self.token = secrets.token_hex(32)
            self.address = address
            self.ends = time.time() + SESSION_S
            self.expiry.start(SESSION_S * 1000)
            self.changed.emit("Waiting for a local client")
        return self.address

    def save(self, client):
        """The configuration as a private file, for a client that can be started with one. It goes when the session ends."""
        path = config_file(client)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._forget_files()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(snippet(client, self.address, self.token))
        return path

    def _forget_files(self):
        for client in FILES:
            try:
                config_file(client).unlink(missing_ok=True)
            except OSError:         # its key is worth nothing once the session is over
                log.warning("couldn't remove a configuration file", exc_info=True)

    def disable(self):
        if self.address:
            self._forget_files()
        self.address = ""
        self.token = ""
        self.expiry.stop()
        self.server.close()
        self.phone = ""
        self.set_policy("ask")
        for pipe in (*self.pending, *self.peers):
            self._drop(pipe)
        for session in self._sessions():
            session.close()
        self.dismiss()
        self.changed.emit("Off")

    def _over(self):
        """The hour is up, though the timer doesn't know it yet: end the session. Also when the clock was put back (more than the
        minute by which a computer may correct it)."""
        if self.address and not 0 <= self.ends - time.time() <= SESSION_S + 60:
            self.disable()
        return not self.address

    @property
    def pipe(self):
        return next(iter(self.peers), None)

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
        session.close()
        pipe.abort()
        pipe.deleteLater()
        if self.address and not self.peers:
            self.changed.emit("Waiting for a local client")

    def _accept(self):
        while self.server.hasPendingConnections():
            pipe = self.server.nextPendingConnection()
            pipe.setParent(None)        # ours: the server going away before a dropped one is deleted would delete it twice
            if len(self.pending) >= MAX_UNPROVEN or self._over():
                pipe.abort()
                pipe.deleteLater()
                continue
            challenge = secrets.token_hex(32).encode()
            self.pending[pipe] = challenge
            pipe.setReadBufferSize(130)
            pipe.disconnected.connect(lambda p=pipe: self._drop(p))
            pipe.readyRead.connect(lambda p=pipe: self._read(p))
            QTimer.singleShot(PROVE_MS, pipe, lambda p=pipe: self._expire_pending(p))
            pipe.write(challenge + b"\n")
            self._read(pipe)

    def _expire_pending(self, pipe):
        if pipe in self.pending:
            self._drop(pipe)

    def _read(self, pipe):
        if self._over():
            return
        if pipe in self.pending:
            if not pipe.canReadLine():
                if pipe.bytesAvailable() >= 129:
                    self._drop(pipe)
                return
            response = bytes(pipe.readLine())
            both = self.pending[pipe] + response[:64]
            if (not re.fullmatch(rb"[a-f0-9]{128}\n", response)
                    or not hmac.compare_digest(response[64:-1], _proof(self.token, b"relay", both))
                    or len(self.peers) >= MAX_CLIENTS):
                self._drop(pipe)
                return
            del self.pending[pipe]
            self.peers[pipe] = DesktopSession(self)
            pipe.setReadBufferSize(MAX_LINE + 1)
            pipe.write(_proof(self.token, b"desktop", both) + b"\n")
            self.changed.emit("Local client connected")
        for _ in range(16):
            if pipe not in self.peers:
                return
            if not pipe.canReadLine():
                if pipe.bytesAvailable() > MAX_LINE:
                    self._drop(pipe)
                return
            line = bytes(pipe.readLine())
            try:
                if len(line) > MAX_LINE or pipe.bytesToWrite() > 65536:
                    raise ValueError
                msg = json.loads(line)
                if self.peers[pipe].waits(msg) and sum(w[0] is pipe for w in self.waiting) < MAX_WAITING:
                    self.waiting.append((pipe, msg, time.monotonic() + STATUS_S, None))
                    self.waiter.start()
                    continue
                if isinstance(msg, dict) and msg.get("method") == "notifications/cancelled" and isinstance(msg.get("params"), dict):
                    gone = [w for w in self.waiting if w[0] is pipe and w[1]["id"] == msg["params"].get("requestId")]
                    self.waiting = [w for w in self.waiting if w not in gone]
                    for w in gone:
                        if w[3] is not None:        # the call that made the request is taken back, and the request with it
                            self.cancel(w[3])
                self._reply(pipe, msg)
            except (ValueError, RecursionError, TypeError):
                self._drop(pipe)
                return
        QTimer.singleShot(0, self, lambda: self._read(pipe))

    def _reply(self, pipe, msg):
        session = self.peers[pipe]
        reply = session.rpc(msg)
        t = None
        if reply and isinstance(msg, dict) and msg.get("method") == "tools/call" and "structuredContent" in reply.get("result", {}):
            t = session.tickets.get(reply["result"]["structuredContent"].get("task_id"))
        if (t is not None and not t.over and t.work.what is not None and msg["params"]["name"] not in ("jester_status", "jester_cancel", "jester_tasks")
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

    def set_policy(self, mode, minutes=30, capabilities=(), apps=()):
        """When you are asked. Only ever called by your click in Tools; no tool of a client leads here."""
        if mode not in agent_work.MODES:
            raise ValueError(mode)
        trust = None
        if mode == "full":
            trust = Grant.make(capabilities, apps, min(60, max(1, minutes)) * 60, self.runner._cancel_epoch, anywhere=not apps)
            if not trust.capabilities:
                mode, trust = "ask", None
        for s in self._sessions():
            s.grant = None
        before, self.mode, self.trust, self.epoch = self.mode, mode, trust, getattr(self.runner, "_cancel_epoch", 0)
        self._told(before)

    def _told(self, before):
        """The mode is another one now: you see it, and a client hears that its tools are others."""
        if before != self.mode and "ask" in (before, self.mode):
            for pipe, s in self.peers.items():
                if s.ready:
                    pipe.write(b'{"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}\n')
        self.granted.emit()
        if self.line:
            QTimer.singleShot(0, self, self.pump)

    def revoke(self):
        """Nothing more without asking. What runs now goes on; the emergency stop ends that."""
        self.set_policy("ask")

    def stop_all(self):
        """The emergency stop: everything Jester does ends now, every request is taken back, and nothing is allowed any more."""
        self.set_policy("ask")
        for s in self._sessions():
            for t in list(s.tickets.values()):
                self.cancel(t)
        self.runner.stop()

    def _sessions(self):
        return [s for s in self.sessions if not s.closed]

    def left(self, session):
        """This client is gone, and what was allowed to it alone."""
        self.granted.emit()

    def current(self):
        """The mode that holds now: what you allowed ends with its time and with Stop."""
        over = self._over() or self.trust is not None and self.trust.over(self.runner._cancel_epoch)
        if self.mode != "ask" and (over or self.epoch != self.runner._cancel_epoch):
            before, self.mode, self.trust = self.mode, "ask", None
            self._told(before)
        return self.mode

    def grant_of(self, session):
        """What this client may do now without a question, as far as it is a list."""
        mode = self.current()
        if session.grant is not None and (mode != "ask" or self._over() or session.grant.over(self.runner._cancel_epoch)):
            session.grant = None
            self.granted.emit()
        return self.trust if mode == "full" else session.grant

    def grants(self):
        """(what, seconds left, what it was used for) of everything allowed now, for you to see."""
        if self.current() == "auto":
            return [("low-risk work of the connected programs", max(0, int(self.ends - time.time())), [])]
        found = [self.trust] if self.trust is not None else [g for s in self._sessions() if (g := self.grant_of(s))]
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
        if self._over():
            return
        for t in list(self.line):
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
        if t.approved or t.kind in ("android", "jester_inspect", "jester_screenshot"):
            return True             # the phone asks you itself; of your screen nothing leaves before you have looked at it
        if t.kind != "work":
            return False
        w = t.work
        if w.lane == "files" and not t.checked:
            t.checked = True
            w.always = w.always or agent_work.question(self._box(), self.runner.cfg, w)
        t.free, t.why = False, w.always or ("It is a program for passwords or money." if agent_work.vault(w.app) else "")
        if t.why:
            return False
        mode, grant = self.current(), self.grant_of(t.session)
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
        self.asked["task"] += 1
        more = agent_work.follows(t.work) if self.current() == "ask" and t.kind == "work" else ""
        if t.kind == "grant":
            title, text = "Jester · Allow this task?", f"{t.grant.goal}\n\nWithout asking again:\n" + "\n".join(
                f"· {agent_work.CAPABILITIES[c]}" for c in agent_work.CAPABILITIES if c in t.grant.capabilities) + (
                f"\n\nOnly in: {', '.join(t.grant.apps)}" if t.grant.apps else "")
            note = (f"For {int(agent_work.TASK_S / 60)} minutes and at most {agent_work.TASK_STEPS} steps. The goal is what the program says, not "
                    "something Jester checks. Deleting, replacing, closing, sending, paying and passwords are still asked. Stop ends it.")
        elif t.work.what is not None:
            title, text = "Jester · External request", t.work.said + (f"\n\n{t.why}" if t.why else "")
            note = "A program you connected asks for this. Jester does it by itself: no model is asked, and it costs nothing." + (
                f" Yes also covers {more} for the next {int(agent_work.TASK_S / 60)} minutes. Anything risky is still asked." if more else "")
        else:
            title, text = "Jester · Run this external task?", t.work.said + (f"\n\n{t.why}" if t.why else "")
            note = ("A program you connected asks for this. Your models get what is on the screen for it and may cost money, within your limits. "
                    "Yes covers the whole task and its answer. Risky steps are still asked, and an answer that may be private is shown to you first.")

        def decide(allow):
            if not t.pending():
                return
            t.took["approval"] += time.monotonic() - opened
            if not allow or t.epoch != self.runner._cancel_epoch or not (t.kind == "grant" or self.available()):
                self._end(t, "denied")
            elif t.kind == "grant":
                if self.current() != "ask":
                    self._end(t, "denied")
                else:
                    # The time begins with your yes, not while the question waited.
                    t.grant.until, t.grant.wall = time.monotonic() + agent_work.TASK_S, time.time() + agent_work.TASK_S
                    t.session.grant = t.grant
                    self._end(t, "done")
                    self.granted.emit()
            else:
                t.approved = True
                if more:
                    grant = self.grant_of(t.session) or Grant.make((), (), agent_work.TASK_S, t.epoch, owner=t.session)
                    grant.widen(t.work, agent_work.TASK_S, agent_work.TASK_STEPS)
                    t.session.grant = grant
                    self.granted.emit()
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
            self.granted.emit()
        if t.kind in ("jester_inspect", "jester_screenshot"):
            self.on_screen = t
            return self._capture(t)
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
                t.control = self.runner.background.start_external_phone(self.phone, t.work.said, t.epoch, finished) if self.phone_ready() else None
                self.beside.append(t)
            elif t.work.lane == "tab":
                t.control = self.runner.background.start_external_tab(t.work.said, t.epoch, finished, self.current() == "full" and t.free)
                self.beside.append(t)
            else:
                self.on_screen = t
                full = self.current() == "full" and t.free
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
        if not t.over:
            t.state = state
            if state in ("denied", "cancelled", "expired"):
                t.outcome = {k: v for k, v in t.outcome.items() if k != "summary"}
            t.measures = t.measured()
            t.outcome |= {**more, "asked": t.asks.total(), **({"worked_s": round(t.spent, 2)} if t.spent else {})}
        if self.line:
            QTimer.singleShot(0, self, self.pump)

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
            if not pixmap.loadFromData(image, "PNG"):
                self.dismiss()
                callback(False)
                return
            box.setIconPixmap(pixmap)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        yes = box.button(QMessageBox.StandardButton.Yes)
        yes.setEnabled(False)
        QTimer.singleShot(800, box, lambda: yes.setEnabled(True))
        QTimer.singleShot(60000, box, box.reject)

        def done(value):
            if self.box is box:
                self.box = None
                callback(not self._over() and value == QMessageBox.StandardButton.Yes)
                self.pump()
            box.deleteLater()

        box.finished.connect(done)
        box.open()

    def allows(self, name):
        if not self.preview:
            return False
        from .agent_preview import permitted
        return permitted(self.runner.cfg, name == "jester_screenshot")

    def _capture(self, t):
        cfg, picture = self.runner.cfg, t.kind == "jester_screenshot"
        if not self.allows(t.kind):
            return self._end(t, "denied")

        def read():
            from .agent_preview import capture
            try:
                data = capture(cfg, picture)
            except Exception:
                data = None
            self.captured.emit(t, data)

        threading.Thread(target=read, daemon=True).start()

    def _stopped(self, t):
        return t.epoch != self.runner._cancel_epoch

    def review_preview(self, t, data):
        if t.state != "running":
            return
        if not data or not self.available() or self._stopped(t) or not self.allows(t.kind):
            return self._end(t, "failed")
        payload, image = data

        def share(allow):
            if t.state != "review":
                return
            if not (allow and self.allows(t.kind) and self.available() and not self._stopped(t)):
                return self._end(t, "denied")
            t.outcome, t.image = payload, image
            self._end(t, "done")

            def expire():
                t.outcome, t.image = {}, None
            QTimer.singleShot(60000, self, expire)

        self._review(t, "Jester · Share this preview?", "Share this image?" if image else json.dumps(payload, ensure_ascii=False),
                     "Check the preview for private data. Only choose Yes to send this to the external client.", share, image)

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
            if not self._over() and t.state == "review":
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
        if result is None or self._stopped(t):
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
            tell(f"For a connected program: {summary}")
        if final == "failed" and t.work.what is not None and t.work.what.kind != "files":
            # It stays failed: a model costs money and sees the screen, and nobody asked for one.
            t.outcome["hint"] = ("No model was used. Look at the reason first; if the user wants Jester's own models to try, "
                                 "call jester_task again with use_model true.")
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
                     f"{why} Yes gives this text to the connected program. No tells it only that the task is over, and what it cost.", share)
