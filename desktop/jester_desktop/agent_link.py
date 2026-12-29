"""Temporary, user-only local pipe between the running desktop and a single MCP client."""
from __future__ import annotations

import json
import re
import secrets
import sys
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal, Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QMessageBox

from jester_core.secrets import hide_secrets

from .mcp_stdio import MAX_LINE, Session, TOOLS, tool

REQUEST = tool("jester_task", "Ask the person at this desktop to run one task in Jester. "
               "Poll jester_status with the returned task_id. Never retry a pending action.",
               task={"type": "string", "minLength": 1, "maxLength": 1000})
CLIENTS = ("Claude Code", "Codex", "Cursor", "OpenCode", "OpenClaw", "Custom MCP client")


def command(address):
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        prefix = [str(exe.with_name("jester-cli" + exe.suffix))]
    else:
        console = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
        prefix = [str(console), "-m", "jester_desktop.cli"]
    return [*prefix, "mcp-stdio", "--desktop-session", address]


def snippet(client, address):
    cmd = command(address)
    spec = {"command": cmd[0], "args": cmd[1:]}
    if client == "Codex":
        return ('[mcp_servers.jester]\ncommand = ' + json.dumps(cmd[0], ensure_ascii=False)
                + '\nargs = ' + json.dumps(cmd[1:], ensure_ascii=False))
    if client == "OpenCode":
        return json.dumps({"mcp": {"jester": {"type": "local", "command": cmd, "enabled": True}}},
                          indent=2, ensure_ascii=False)
    if client == "Custom MCP client":
        return json.dumps(spec, indent=2, ensure_ascii=False)
    return json.dumps({"mcpServers": {"jester": spec}}, indent=2, ensure_ascii=False)


def relay(address):
    """Forward bounded JSON lines. MCP notifications have no reply."""
    if not re.fullmatch(r"jester-[a-f0-9]{32}", address):
        return 2
    _app = QCoreApplication.instance() or QCoreApplication(["jester-mcp"])
    pipe = QLocalSocket()
    pipe.connectToServer(address)
    if not pipe.waitForConnected(2500):
        print("Open Tools → External agents and copy a fresh session configuration.", file=sys.stderr)
        return 1
    try:
        while line := sys.stdin.buffer.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE or not line.endswith(b"\n"):
                return 1
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                return 1
            if pipe.write(line) != len(line) or (pipe.bytesToWrite() and not pipe.waitForBytesWritten(2000)):
                return 1
            if "id" not in request:
                continue
            end = time.monotonic() + 5
            while not pipe.canReadLine():
                left = int((end - time.monotonic()) * 1000)
                if left <= 0 or not pipe.waitForReadyRead(left):
                    return 1
            sys.stdout.buffer.write(bytes(pipe.readLine()))
            sys.stdout.buffer.flush()
        return 0
    except (ValueError, OSError, RecursionError):
        return 1
    finally:
        pipe.abort()


class DesktopSession(Session):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.outcome = {}
        self.control = None

    def tools(self):
        return [TOOLS[0], REQUEST, *TOOLS[2:]]

    def call(self, name, args):
        if self.closed:
            raise ValueError
        if name == "jester_info" and not args:
            return {"tasks": True, "confirmation": "local per task", "screen_access": False,
                    "result": "status, usage and locally reviewed summary"}
        if name == "jester_task" and set(args) == {"task"}:
            text = args["task"]
            if (not isinstance(text, str) or not text.strip() or len(text) > 1000
                    or not text.isprintable() or self.state in ("pending", "running", "review")):
                raise ValueError
            if not self.host.available():
                return {"state": "unavailable", "reason": "Jester must be idle in Act mode."}
            self.task_id = secrets.token_hex(12)
            self.state, self.outcome = "pending", {}
            self.host.ask(self, text)
        elif (name in ("jester_status", "jester_cancel") and set(args) == {"task_id"}
              and self.task_id and args["task_id"] == self.task_id):
            if name == "jester_cancel":
                self.cancel()
        else:
            raise ValueError
        return {"task_id": self.task_id, "state": self.state, **self.outcome}

    def cancel(self):
        if self.state in ("pending", "running", "review"):
            self.state = "cancelled"
            if self.control:
                self.host.runner.cancel_external(self.control)
            self.host.dismiss()

    def close(self):
        self.closed = True
        self.cancel()
        self.outcome.clear()


class AgentLink(QObject):
    changed = Signal(str)
    completed = Signal(object, str, object)

    def __init__(self, runner, parent=None):
        super().__init__(parent)
        self.runner = runner
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.setMaxPendingConnections(1)
        self.server.newConnection.connect(self._accept)
        self.completed.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self.pipe = self.session = self.box = None
        self.address = ""

    def enable(self):
        if not self.address:
            address = "jester-" + secrets.token_hex(16)
            if not self.server.listen(address):
                raise OSError("Couldn't open a private local session.")
            self.address = address
            self.changed.emit("Waiting for a local client")
        return self.address

    def disable(self):
        self.address = ""
        self.server.close()
        self._drop()
        self.changed.emit("Off")

    def _drop(self):
        pipe, self.pipe = self.pipe, None
        if self.session:
            self.session.close()
            self.session = None
        if pipe:
            pipe.abort()
            pipe.deleteLater()
        if self.address:
            self.changed.emit("Waiting for a local client")

    def _accept(self):
        while self.server.hasPendingConnections():
            pipe = self.server.nextPendingConnection()
            if self.pipe or not self.address:
                pipe.abort()
                pipe.deleteLater()
                continue
            self.pipe = pipe
            self.session = DesktopSession(self)
            pipe.setReadBufferSize(MAX_LINE + 1)
            pipe.disconnected.connect(lambda p=pipe: self._drop() if p is self.pipe else None)
            pipe.readyRead.connect(lambda p=pipe: self._read(p))
            self.changed.emit("Local client connected")
            self._read(pipe)

    def _read(self, pipe):
        for _ in range(16):
            if pipe is not self.pipe:
                return
            if not pipe.canReadLine():
                if pipe.bytesAvailable() > MAX_LINE:
                    self._drop()
                return
            line = bytes(pipe.readLine())
            try:
                if len(line) > MAX_LINE or pipe.bytesToWrite() > 65536:
                    raise ValueError
                reply = self.session.rpc(json.loads(line))
                if reply:
                    pipe.write(json.dumps(reply).encode() + b"\n")
            except (ValueError, RecursionError, TypeError):
                self._drop()
                return
        QTimer.singleShot(0, self, lambda: self._read(pipe))

    def available(self):
        r = self.runner
        return (r.cfg.mode == "act" and r.free() and not r.background.asking
                and not any(b.running or b.queue for b in r.background._lanes()))

    def dismiss(self):
        box, self.box = self.box, None
        if box:
            box.reject()

    def confirm(self, title, text, note, callback):
        box = QMessageBox(QMessageBox.Icon.Question, title, "", QMessageBox.StandardButton.Yes |
                          QMessageBox.StandardButton.No)
        self.box = box
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setInformativeText(note)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        yes = box.button(QMessageBox.StandardButton.Yes)
        yes.setEnabled(False)
        QTimer.singleShot(800, box, lambda: yes.setEnabled(True))
        QTimer.singleShot(60000, box, box.reject)

        def done(value):
            if self.box is box:
                self.box = None
                callback(value == QMessageBox.StandardButton.Yes)
            box.deleteLater()

        box.finished.connect(done)
        box.open()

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
                session.control = self.runner.start_external(
                    task, epoch, lambda result, _: self.completed.emit(session, ticket, result))
            except Exception:
                session.control = None
            if session.control is None:
                session.state = "failed"

        self.confirm("Jester · Run this external task?", task,
                     "A local MCP client requests desktop control. Your configured models may receive screen data "
                     "and incur charges. Check the entire request. Results require separate review.", decide)

    def _finish(self, session, ticket, result):
        if session is not self.session or session.task_id != ticket or session.state != "running":
            return
        session.control = None
        if result is None:
            session.state = "cancelled"
            return
        session.outcome = dict(steps=result.steps, calls=result.usage.calls, verified=result.verified,
                               cost_usd=None if result.usage.unknown_cost_calls else result.usage.cost_usd)
        final = "done" if result.success else "cancelled" if result.status == "stopped" else "failed"
        summary = hide_secrets(result.summary or "")[:1500]
        if not summary or final == "cancelled":
            session.state = final
            return
        session.state = "review"

        def share(allow):
            if session is self.session and session.state == "review" and session.task_id == ticket:
                if allow:
                    session.outcome["summary"] = summary
                session.state = final

        self.confirm("Jester · Share this result?", summary,
                     "Yes shares this text with the external client. No shares only task status and usage.", share)
