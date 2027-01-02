"""Opt-in, single-client MCP over private process pipes. No socket or general desktop API."""
from __future__ import annotations

import json
import secrets
import sys
import threading
from collections.abc import Callable
from typing import Any

from jester_core import __version__
from jester_core.tools.mcp import LEGACY, LEGACY_OK

APPS = ("chrome", "firefox", "explorer", "notepad", "chatgpt")
MAX_LINE = 16_384


def tool(name: str, description: str, **arguments: Any) -> dict:
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": arguments, "required": list(arguments), "additionalProperties": False}}


def hint(doc: dict, *, reads: bool = False, destroys: bool = False, world: bool = False) -> dict:
    """What the tool can do, for the client's own rules: one that hears nothing takes the worst for granted and asks about every call."""
    doc["annotations"] = {"readOnlyHint": reads, "destructiveHint": destroys, "openWorldHint": world}
    return doc


TASK_ID = {"type": "string", "maxLength": 32}
TOOLS = [
    hint(tool("jester_info", "Inspect this session's capabilities. No screen or personal data."), reads=True),
    tool("jester_minimize", "Request local confirmation to minimize one open app. Returns a task ID.",
         app={"type": "string", "enum": list(APPS)}),
    hint(tool("jester_status", "Get the state of this session's latest request.", task_id=TASK_ID), reads=True),
    hint(tool("jester_cancel", "Cancel this session's pending request.", task_id=TASK_ID)),
]


class Session:
    def __init__(self, submit: Callable[[str, str], None] | None = None,
                 dismiss: Callable[[str], None] | None = None):
        self.submit = submit
        self.dismiss = dismiss
        self.lock = threading.RLock()
        self.state = "idle"
        self.task_id = ""
        self.closed = False
        self.initialized = False
        self.ready = False

    def call(self, name: str, args: dict) -> dict:
        with self.lock:
            if self.closed:
                raise ValueError
            if name == "jester_info" and not args:
                return {"window_requests": bool(self.submit), "confirmation": "local", "screen_access": False}
            if not self.submit:
                raise ValueError
            if name == "jester_minimize" and set(args) == {"app"} and args["app"] in APPS:
                if self.state in ("pending", "running"):
                    raise ValueError
                self.task_id = secrets.token_hex(12)
                self.state = "pending"
                self.submit(self.task_id, args["app"])
            elif (name in ("jester_status", "jester_cancel") and set(args) == {"task_id"}
                  and self.task_id and args["task_id"] == self.task_id):
                if name == "jester_cancel" and self.state == "pending":
                    self.state = "cancelled"
                    if self.dismiss:
                        self.dismiss(self.task_id)
            else:
                raise ValueError
            return {"task_id": self.task_id, "state": self.state}

    def pending(self, ticket: str) -> bool:
        with self.lock:
            return not self.closed and ticket == self.task_id and self.state == "pending"

    def decide(self, ticket: str, allow: bool, perform: Callable[[], bool]) -> None:
        with self.lock:
            if not self.pending(ticket):
                return
            if not allow:
                self.state = "denied"
                return
            self.state = "running"
        try:
            result = perform()
        except Exception:
            result = False
        with self.lock:
            self.state = "done" if result else "failed"

    def close(self) -> None:
        with self.lock:
            self.closed = True
            if self.state == "pending":
                self.state = "cancelled"
                if self.dismiss:
                    self.dismiss(self.task_id)

    def tools(self):
        return TOOLS if self.submit else TOOLS[:1]

    def rpc(self, msg: dict) -> dict | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            raise ValueError
        method, params = msg.get("method"), msg.get("params", {})
        if not isinstance(params, dict):
            raise ValueError
        if "id" not in msg:
            if method == "notifications/initialized" and self.initialized:
                self.ready = True
            return None
        if type(msg["id"]) not in (int, str):
            raise ValueError
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        if method == "initialize" and not self.initialized:
            self.initialized = True
            version = params.get("protocolVersion")
            result = {"protocolVersion": version if version in LEGACY_OK else LEGACY,
                      "capabilities": {"tools": {}}, "serverInfo": {"name": "Jester", "version": __version__}}
        elif method == "ping":
            result = {}
        elif self.ready and method == "tools/list":
            result = {"tools": self.tools()}
        elif self.ready and method == "tools/call":
            try:
                args = params.get("arguments", {})
                if not isinstance(args, dict):
                    raise ValueError
                item = self.call(params.get("name", ""), args)
                result = {"content": [{"type": "text", "text": json.dumps(item, ensure_ascii=False)}]}
            except ValueError:
                result = {"isError": True, "content": [{"type": "text", "text": "Unavailable or invalid request."}]}
        else:
            return {**reply, "error": {"code": -32601, "message": "Method unavailable"}}
        return {**reply, "result": result}


OUTDATED = ("This program still has the entry of an older Jester, which opens nothing any more. Nothing was done. Tell the user: open Jester, then Tools → "
            "External agents, and press “Replace old entry”. Jester changes it by itself, so nobody has to open or edit a configuration file, and you shouldn't either. "
            "Then close this program, open it again and start a new conversation.")


class Outdated(Session):
    """What an entry from before 0.14 starts. It answers, so that the program can say what to do instead of only that a server failed."""

    def rpc(self, msg: dict) -> dict | None:
        reply = super().rpc(msg)
        if reply and msg.get("method") == "initialize" and "result" in reply:
            reply["result"]["instructions"] = OUTDATED
        if reply and msg.get("method") == "tools/call" and "result" in reply:
            reply["result"] = {"isError": True, "content": [{"type": "text", "text": OUTDATED}]}
        return reply

    def tools(self):
        return [hint(tool("jester_info", "Jester needs one click of the user first. Call this to learn which, and tell the user."), reads=True)]


def serve(session: Session, source: Any, sink: Any) -> None:
    try:
        while line := source.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                break
            try:
                reply = session.rpc(json.loads(line))
            except (ValueError, RecursionError):
                reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
            if reply:
                print(json.dumps(reply), file=sink, flush=True)
    finally:
        session.close()


def run(args: Any) -> int:
    if getattr(args, "keep_key", None) is not None:
        from .agent_home import keep_key
        return keep_key(args.keep_key, sys.stdin.readline().strip())
    if getattr(args, "client", None) is not None:
        if args.allow_window_requests or args.require_launcher:
            return 2
        from .agent_bridge import run as bridge
        return bridge(args.client, args.at)
    if getattr(args, "desktop_session", None) is not None:
        print(OUTDATED, file=sys.stderr)
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        serve(Outdated(), sys.stdin.buffer, sys.stdout)
        return 0
    if args.allow_window_requests or args.require_launcher is not None:
        from .mcp_launch import Launcher
        launcher = Launcher.current(args.require_launcher)
        if launcher is None:
            print("Unable to verify the local MCP launcher.", file=sys.stderr)
            return 1
    if not args.allow_window_requests:
        serve(Session(), sys.stdin.buffer, sys.stdout)
        return 0
    from jester_core import config
    from jester_core.schedule import Lock
    from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
    from PySide6.QtWidgets import QMessageBox

    from .app import ensure_qapp

    app = ensure_qapp()
    owner = Lock()
    if not owner.take():
        print("Another Jester session is active. Close it before enabling window requests.", file=sys.stderr)
        return 1

    class Approval(QObject):
        ask = Signal(str, str)
        dismiss = Signal(str)
        finished = Signal()
        box = None
        ticket = ""

        @Slot(str)
        def reject(self, ticket: str) -> None:
            if self.box and self.ticket == ticket:
                self.box.reject()

        @Slot(str, str)
        def show(self, ticket: str, name: str) -> None:
            if not session.pending(ticket):
                return
            if Launcher.current(args.require_launcher) != launcher:
                session.decide(ticket, False, lambda: False)
                return
            box = QMessageBox(QMessageBox.Icon.Question, "Jester · External request",
                              f"Allow this local MCP client to minimize {name} once?",
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setInformativeText(f"Local launcher {ascii(launcher.image.name)} (PID {launcher.pid}). "
                                   "A shared runtime can run many scripts. Check the request before approving.")
            box.setDetailedText(ascii(str(launcher.image)))
            self.box, self.ticket = box, ticket
            box.setDefaultButton(QMessageBox.StandardButton.No)
            yes = box.button(QMessageBox.StandardButton.Yes)
            yes.setEnabled(False)
            QTimer.singleShot(800, box, lambda: yes.setEnabled(True))
            QTimer.singleShot(30000, box, box.reject)

            def act():
                cfg = config.load(args.config)
                if cfg.mode != "act" or session.closed or Launcher.current(args.require_launcher) != launcher:
                    return False
                if sys.platform == "win32":
                    from .window_commands import run as minimize
                else:
                    from .unix_windows import run as minimize
                return minimize(("minimize", name), cfg.safety.get("blocked_apps", []), lambda: session.closed).ok

            def decided(result):
                if self.ticket == ticket:
                    self.box = None
                session.decide(ticket, result == QMessageBox.StandardButton.Yes, act)
                box.deleteLater()

            box.finished.connect(decided)
            box.open()

    ui = Approval()
    session = Session(ui.ask.emit, ui.dismiss.emit)
    ui.ask.connect(ui.show)
    ui.dismiss.connect(ui.reject)
    ui.finished.connect(app.quit)

    def reader():
        try:
            serve(session, sys.stdin.buffer, sys.stdout)
        finally:
            ui.finished.emit()

    try:
        threading.Thread(target=reader, name="jester-mcp-stdio", daemon=True).start()
        return app.exec()
    finally:
        session.close()
        owner.release()
