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
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QMimeData, QObject, QTimer, Signal, Slot, Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QMessageBox

from jester_core.paths import config_dir
from jester_core.secrets import hide_secrets

from .mcp_stdio import MAX_LINE, TASK_ID, Session, TOOLS, tool

REQUEST = tool("jester_task", "Ask the person at this desktop to run one task in Jester. "
               "Then call jester_status with the returned task_id until it is over. Never retry a pending action.",
               task={"type": "string", "minLength": 1, "maxLength": 1000})
ANDROID = tool("jester_android_task", "Ask to run one task on the paired Android phone. Requires separate "
               "approval on both devices. Then call jester_status with the task_id until it is over. Do not retry.",
               task={"type": "string", "minLength": 1, "maxLength": 1000})
INSPECT = tool("jester_inspect", "Ask to read locally reviewed app and control labels. Then call jester_status.")
PICTURE = tool("jester_screenshot", "Ask to share one reviewed monitor preview. Then call jester_status for the image.")
STATUS = tool("jester_status", "Get the state of this session's latest request. Waits for the end by itself, up to 20 seconds a call, "
              "so don't sleep between calls: call it again while the state is pending, running or review.", task_id=TASK_ID)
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
ACTIVE = ("pending", "running", "review")
STATUS_S = 20           # how long jester_status waits for the end. Clients give up on a tool after 30 to 60 seconds
MAX_WAITING = 4         # of a client's questions; one more is answered at once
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
ASK = "Ask it, for example: “Use Jester to open Calculator.” Jester then asks you here. Approve within a minute."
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
        return f"claude --mcp-config {path}"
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
                AGAIN + "Press Start session and Copy start command again, and start it anew."]
    paste = AGAIN + "Start a new one, replace the jester part in that file and restart."
    if client == "Codex":
        return ["Press Start session, then Copy configuration.",
                f"Open {own('.codex', 'config.toml')} in a text editor, paste at the end and save.",
                f"Start Codex anew. “codex mcp list” in {terminal} should show jester.", ASK, paste + " Two jester parts are an error."]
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


class DesktopSession(Session):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.outcome = {}
        self.control = None
        self.android = False
        self.image = None

    def tools(self):
        return [TOOLS[0], REQUEST, STATUS, *(t for t in TOOLS[2:] if t["name"] != "jester_status"), *([ANDROID] if self.host.phone else []),
                *(t for t in (INSPECT, PICTURE) if self.host.allows(t["name"]))]

    def waits(self, msg):
        """Is this a question about a request that isn't over yet?"""
        if not (self.ready and isinstance(msg, dict) and msg.get("method") == "tools/call" and type(msg.get("id")) in (int, str)):
            return False
        params = msg.get("params")
        return (isinstance(params, dict) and params.get("name") == "jester_status"
                and params.get("arguments") == {"task_id": self.task_id} and self.state in ACTIVE)

    def rpc(self, msg):
        reply = super().rpc(msg)
        if reply and msg.get("method") == "tools/call" and "result" in reply:
            result = reply["result"]
            if not result.get("isError"):
                result["structuredContent"] = json.loads(result["content"][0]["text"])
                if (msg["params"].get("name") == "jester_status" and self.image
                        and self.state == "done" and self.host.allows("jester_screenshot")):
                    result["content"].append({"type": "image", "mimeType": "image/png",
                                              "data": base64.b64encode(self.image).decode("ascii")})
                    self.image = None
        return reply

    def call(self, name, args):
        if self.closed:
            raise ValueError
        if name == "jester_info" and not args:
            return {"tasks": True, "android": self.host.phone_ready(), "confirmation": "local per task", "screen_access": self.host.allows("jester_screenshot"),
                    "result": "status, usage and locally reviewed summary"}
        visual = name in ("jester_inspect", "jester_screenshot") and not args and self.host.allows(name)
        android = name == "jester_android_task" and bool(self.host.phone)
        if visual or ((android or name == "jester_task") and set(args) == {"task"}):
            if android and not self.host.phone_ready():
                return {"state": "unavailable", "reason": "The selected phone must be connected."}
            text = name if visual else args["task"]
            if (not isinstance(text, str) or not text.strip() or len(text) > 1000
                    or not text.isprintable() or self.state in ("pending", "running", "review")):
                raise ValueError
            if self.host.session and self.host.session.state in ("pending", "running", "review"):
                return {"state": "unavailable", "reason": "Another request is active."}
            if not self.host.available():
                return {"state": "unavailable", "reason": "Jester must be idle in Act mode."}
            self.android = android
            self.epoch = self.host.runner._cancel_epoch
            self.host.session = self
            self.task_id = secrets.token_hex(12)
            self.state, self.outcome = "pending", {}
            self.image = None
            if visual:
                self.host.ask_preview(self, name)
            else:
                self.host.ask(self, text)
        elif (name in ("jester_status", "jester_cancel") and set(args) == {"task_id"}
              and self.task_id and args["task_id"] == self.task_id):
            if name == "jester_cancel":
                self.cancel()
        else:
            raise ValueError
        if self.android and self.state == "running" and self.control is not None:
            return {"task_id": self.task_id, "state": self.state, "device": "android",
                    "stage": self.control.phone_stage or "contacting"}
        return {"task_id": self.task_id, "state": self.state, **self.outcome}

    def cancel(self):
        if self.state in ("pending", "running", "review"):
            self.state = "cancelled"
            if self.control:
                if self.android:
                    bg = self.host.runner.background
                    bg.drop(lambda job: job is self.control)
                    bg.stop_current(self.control)
                else:
                    self.host.runner.cancel_external(self.control)
            self.host.dismiss()

    def close(self):
        self.closed = True
        self.cancel()
        self.outcome.clear()
        self.image = None


log = logging.getLogger(__name__)


class AgentLink(QObject):
    changed = Signal(str)
    completed = Signal(object, str, object)
    captured = Signal(object, str, str, int, object)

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
        self.waiting = []       # (client, its question, until when)
        self.waiter = QTimer(self)
        self.waiter.setInterval(100)
        self.waiter.timeout.connect(self._answer)
        self.session = self.box = None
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
        for pipe in (*self.pending, *self.peers):
            self._drop(pipe)
        if self.session:
            self.session.close()
            self.session = None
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
        if session is self.session:
            self.session = None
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
                    self.waiting.append((pipe, msg, time.monotonic() + STATUS_S))
                    self.waiter.start()
                    continue
                if isinstance(msg, dict) and msg.get("method") == "notifications/cancelled" and isinstance(msg.get("params"), dict):
                    self.waiting = [w for w in self.waiting if w[0] is not pipe or w[1]["id"] != msg["params"].get("requestId")]
                self._reply(pipe, msg)
            except (ValueError, RecursionError, TypeError):
                self._drop(pipe)
                return
        QTimer.singleShot(0, self, lambda: self._read(pipe))

    def _reply(self, pipe, msg):
        reply = self.peers[pipe].rpc(msg)
        if reply:
            pipe.write(json.dumps(reply).encode() + b"\n")

    def _answer(self):
        """The questions whose request is over, or that have waited long enough. Only runs while there are any."""
        now = time.monotonic()
        ready = [w for w in self.waiting if now >= w[2] or not self.peers[w[0]].waits(w[1])]
        self.waiting = [w for w in self.waiting if w not in ready]
        for pipe, msg, _ in ready:
            if pipe in self.peers:
                self._reply(pipe, msg)
        if not self.waiting:
            self.waiter.stop()

    def available(self):
        r = self.runner
        return (r.cfg.mode == "act" and r.free() and not r.background.asking
                and not any(b.running or b.queue for b in r.background._lanes()))

    def dismiss(self):
        box, self.box = self.box, None
        if box:
            box.reject()

    def confirm(self, title, text, note, callback, image=None):
        box = QMessageBox(QMessageBox.Icon.Question, title, "", QMessageBox.StandardButton.Yes |
                          QMessageBox.StandardButton.No)
        self.box = box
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
            box.deleteLater()

        box.finished.connect(done)
        box.open()

    def allows(self, name):
        if not self.preview:
            return False
        from .agent_preview import permitted
        return permitted(self.runner.cfg, name == "jester_screenshot")

    def ask_preview(self, session, name):
        ticket = session.task_id
        epoch = self.runner._cancel_epoch
        picture = name == "jester_screenshot"

        def decide(allow):
            if session is not self.session or not session.pending(ticket):
                return
            if not allow or epoch != self.runner._cancel_epoch or not self.available() or not self.allows(name):
                session.state = "denied"
                return
            session.state = "running"
            cfg = self.runner.cfg

            def read():
                from .agent_preview import capture
                try:
                    data = capture(cfg, picture)
                except Exception:
                    data = None
                self.captured.emit(session, ticket, name, epoch, data)

            threading.Thread(target=read, daemon=True).start()

        self.confirm("Jester · External observation",
                     "Capture one monitor for review?" if picture else "Read foreground app controls for review?",
                     "An external client is requesting this. You can decline after seeing the preview. "
                     "A monitor may include private information and other windows.", decide)

    def review_preview(self, session, ticket, name, epoch, data):
        if session is not self.session or session.task_id != ticket or session.state != "running":
            return
        if not data or not self.available() or epoch != self.runner._cancel_epoch or not self.allows(name):
            session.state = "failed"
            return
        payload, image = data
        session.state = "review"

        def share(allow):
            if session is not self.session or session.task_id != ticket or session.state != "review":
                return
            if allow and self.allows(name) and self.available() and epoch == self.runner._cancel_epoch:
                session.outcome, session.image = payload, image
                session.state = "done"
                def expire():
                    if session.task_id == ticket:
                        session.outcome = {}
                        session.image = None
                QTimer.singleShot(60000, self, expire)
            else:
                session.state = "denied"

        self.confirm("Jester · Share this preview?", "Share this image?" if image else
                     json.dumps(payload, ensure_ascii=False), "Check the preview for private data. "
                     "Only choose Yes to send this to the external client.", share, image)

    def ask(self, session, task):
        ticket = session.task_id
        epoch = self.runner._cancel_epoch

        def decide(allow):
            if session is not self.session or not session.pending(ticket):
                return
            if not allow or epoch != self.runner._cancel_epoch or not self.available():
                session.state = "denied"
                return
            session.state = "running"
            try:
                def finished(result, _):
                    self.completed.emit(session, ticket, result)

                if session.android:
                    if self.phone_ready():
                        session.control = self.runner.background.start_external_phone(self.phone, task, epoch, finished)
                else:
                    session.control = self.runner.start_external(task, epoch, finished)
            except Exception:
                session.control = None
            if session.control is None:
                session.state = "failed"

        if session.android:
            phone = self.runner.together.peers.phones.get(self.phone, "Android")
            self.confirm("Jester · Send request to Android?", task,
                         f"Send this request to {phone}? Open Jester on that phone and review it there. "
                         "The phone uses its own models and budget. Its answer returns here for review.", decide)
            return
        self.confirm("Jester · Run this external task?", task,
                     "A local MCP client requests desktop control. Your configured models may receive screen data "
                     "and incur charges. Check the entire request. Results require separate review.", decide)

    def _finish(self, session, ticket, result):
        if session is not self.session or session.task_id != ticket or session.state != "running":
            return
        handle, session.control = session.control, None
        if result is None or session.epoch != self.runner._cancel_epoch:
            session.state = "cancelled"
            return
        session.outcome = dict(steps=result.steps, calls=result.usage.calls, verified=result.verified,
                               cost_usd=None if result.usage.unknown_cost_calls else result.usage.cost_usd)
        if session.android:
            session.outcome["device"] = "android"
            if handle and handle.phone_stage in ("unknown", "starting", "running"):
                session.state = "failed"
                session.outcome = dict(device="android", steps=None, calls=None, cost_usd=None, verified=None,
                                       reason="No final phone report. Check the phone before retrying.")
                return
            if result.status in ("unavailable", "denied", "expired"):
                session.state = result.status
                return
        final = "done" if result.success else "cancelled" if result.status in ("stopped", "cancelled") else "failed"
        summary = hide_secrets(result.summary or "")[:1500]
        if not summary or final == "cancelled":
            session.state = final
            return
        session.state = "review"

        def share(allow):
            if session is self.session and session.state == "review" and session.task_id == ticket:
                if allow and session.epoch == self.runner._cancel_epoch:
                    session.outcome["summary"] = summary
                session.state = final

        self.confirm("Jester · Share this result?", summary,
                     "Yes shares this text with the external client. No shares only task status and usage.", share)
