"""The process a connected program starts: `jester-cli mcp-stdio --client codex`.

It stays up as long as that program does. It answers the beginning by itself, so the program starts whether Jester runs or not, and passes
everything else to the running Jester over a local pipe both sides prove a key on. When Jester isn't there, a call fails with a sentence
that says what to do, and the next one works once it is: the program needs no new configuration and no restart. Nothing is asked on a
timer. Jester is looked for when the program asks something, and when Jester writes its address.
"""
from __future__ import annotations

import hmac
import io
import json
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QFileSystemWatcher, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtNetwork import QLocalSocket

from jester_core import __version__
from jester_core.tools.mcp import LEGACY, LEGACY_OK

from . import agent_home
from .agent_tools import HOW, away          # all of it now: an update may put other files in their place while this runs
from .mcp_launch import Launcher

MAX_LINE = 65_536           # what a program may send in one message
TOO_LONG = 4_000_000        # then it isn't speaking MCP
ANSWER_S = 90               # Jester answers sooner than this, or something is wrong with it
KEY_S = 4.0                 # how long the list of tools waits for the keychain
CHECK = "jester-check"      # Jester's own test of the bridge calls itself this

CLOSED = ("Jester isn't running on this computer. Nothing was done. Ask the user to start Jester, then call this again. "
          "This program needs no restart and no new configuration.")
NO_KEY = ("Jester has no key for this program, so nothing was done. Ask the user to open Tools → External agents in Jester and press Repair, "
          "then call this again.")
REFUSED = ("Jester didn't accept this connection, so nothing was done. Ask the user to open Tools → External agents in Jester and press Repair, "
           "then call this again.")
FULL = "Jester already has as many connections as it takes. Close another program that uses it, then call this again."
CUT = ("Jester was closed while it worked on this. It may have been done, in part or not at all: look at the result before you ask for it again. "
       "Nothing is repeated by itself.")
SLOW = "Jester hasn't answered for a while. Look at the computer before you ask for it again."


def proof(key: str, role: bytes, client: str, both: bytes) -> bytes:
    return hmac.digest(bytes.fromhex(key), b"jester-mcp-v2/" + role + b"/" + client.encode() + b"/" + both, "sha256").hex().encode()


def _line(pipe: QLocalSocket, seconds: float = 5) -> bytes:
    end = time.monotonic() + seconds
    while not pipe.canReadLine():
        left = int((end - time.monotonic()) * 1000)
        if left <= 0 or not pipe.waitForReadyRead(left):
            return bytes(pipe.readLine()) if pipe.canReadLine() else b""
    return bytes(pipe.readLine())


def prove(pipe: QLocalSocket, client: str, key: str) -> str:
    """Both sides show they hold the key without sending it. "": done; otherwise why not."""
    challenge = _line(pipe)
    if not re.fullmatch(rb"[a-f0-9]{64}\n", challenge):
        return REFUSED
    nonce = secrets.token_hex(32).encode()
    both = challenge[:-1] + nonce
    said = b"2 " + client.encode() + b" " + nonce + proof(key, b"bridge", client, both) + b"\n"
    if pipe.write(said) != len(said) or (pipe.bytesToWrite() and not pipe.waitForBytesWritten(2000)):
        return REFUSED
    answer = _line(pipe)
    if answer == b"full\n":
        return FULL
    return "" if hmac.compare_digest(answer, proof(key, b"desktop", client, both) + b"\n") else REFUSED


class Bridge(QObject):
    said = Signal(bytes)

    def __init__(self, app, client, at, source, sink):
        super().__init__()
        self.app, self.client, self.at, self.source, self.sink = app, client, at, source, sink
        self.room = threading.Semaphore(16)
        self.pipe: QLocalSocket | None = None
        self.hello: dict | None = None      # the program's own first message
        self.ready = False                  # it has heard the answer
        self.open: dict[str, object] = {}   # its questions that Jester hasn't answered yet
        self.alive = False                  # Jester has just been found again
        self.key = ""
        self.keyed = threading.Event()
        self.over = self.leaving = False
        self.why = CLOSED
        self.watch = QTimer(self)
        self.watch.setSingleShot(True)
        self.watch.timeout.connect(self.slow)
        self.soon = QTimer(self)
        self.soon.setSingleShot(True)
        self.soon.setInterval(150)
        self.soon.timeout.connect(self.back)
        self.files = QFileSystemWatcher(self)
        self.files.addPath(str(at))
        self.files.directoryChanged.connect(lambda _: None if self.soon.isActive() else self.soon.start())
        self.said.connect(self.take, Qt.ConnectionType.QueuedConnection)
        self.look()

    def look(self):
        """Ask the keychain beside everything else: a Mac may ask you first."""
        self.keyed.clear()

        def read():
            self.key = agent_home.key_of(self.client, self.at, bridge=True)
            self.keyed.set()
        threading.Thread(target=read, name="jester-key", daemon=True).start()

    # ------------------------------------------------------------------ the program

    def read(self):
        while True:
            self.room.acquire()
            try:
                line = self.source.readline(TOO_LONG)
            except (OSError, ValueError):
                line = b""
            try:
                self.said.emit(line)
            except RuntimeError:            # the program is ending
                return
            if not line:
                return

    def tell(self, doc):
        try:
            self.sink.write(doc if isinstance(doc, bytes) else json.dumps(doc).encode() + b"\n")
            self.sink.flush()
        except (OSError, ValueError):
            self.end()

    def fail(self, number, text):
        self.tell({"jsonrpc": "2.0", "id": number, "result": {"isError": True, "content": [{"type": "text", "text": text}]}})

    @Slot(bytes)
    def take(self, line):
        self.room.release()
        if self.over:
            return
        if not line:                        # the program is gone; what is on its way is still handed over
            self.leaving = True
            return self.end() if not self.open else QTimer.singleShot(1000, self, self.end)
        if not line.strip():
            return
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ValueError
        except (ValueError, RecursionError):
            return self.tell({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}})
        method, number = msg.get("method"), msg.get("id")
        if method == "initialize" and number is not None and self.hello is None:
            return self.begin(msg)
        if method == "ping" and number is not None:
            return self.tell({"jsonrpc": "2.0", "id": number, "result": {}})
        if method == "notifications/initialized":
            self.ready = self.hello is not None
            return QTimer.singleShot(0, self, self.reach)       # so Jester shows at once that the program is here
        if method is None and number is not None:
            return None                     # an answer to nothing we asked
        if number is not None and type(number) not in (int, str) or not self.ready:
            return self.tell({"jsonrpc": "2.0", "id": number if type(number) in (int, str) else None,
                              "error": {"code": -32600, "message": "Invalid request"}})
        if len(line) > MAX_LINE:
            if number is not None:
                self.tell({"jsonrpc": "2.0", "id": number, "error": {"code": -32600, "message": "That message is too long for Jester. Send less at once."}})
            return None
        there = self.reach()
        if number is None:
            if there:
                if method == "notifications/cancelled" and isinstance(msg.get("params"), dict):
                    self.open.pop(json.dumps(msg["params"].get("requestId")), None)
                self.pipe.write(line if line.endswith(b"\n") else line + b"\n")
            return None
        if there:
            self.open[json.dumps(number)] = number
            self.pipe.write(line if line.endswith(b"\n") else line + b"\n")
            return self.beat()
        if method == "tools/list":
            return self.tell({"jsonrpc": "2.0", "id": number, "result": {"tools": away()}})
        if method == "tools/call":
            return self.fail(number, self.why)
        return self.tell({"jsonrpc": "2.0", "id": number, "error": {"code": -32601, "message": "Method unavailable"}})

    def begin(self, msg):
        self.hello = msg
        params = msg.get("params")
        version = params.get("protocolVersion") if isinstance(params, dict) else None
        self.tell({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "protocolVersion": version if version in LEGACY_OK else LEGACY,
            "capabilities": {"tools": {"listChanged": True}, "resources": {"subscribe": True, "listChanged": True}},
            "serverInfo": {"name": "Jester", "version": __version__}, "instructions": HOW}})

    # ------------------------------------------------------------------ Jester

    def reach(self):
        """Is Jester there? Connects if it is."""
        if self.pipe is not None:
            return True
        name = agent_home.desktop(self.at)
        if not name:
            self.why = CLOSED
            return False
        if not self.keyed.wait(KEY_S) or not self.key:
            self.why = NO_KEY
            if self.keyed.is_set():
                self.look()                 # for the next time: it may have been repaired meanwhile
            return False
        pipe = QLocalSocket()
        pipe.setReadBufferSize(256)
        pipe.connectToServer(name)
        if not pipe.waitForConnected(1500):
            self.why = CLOSED
            pipe.abort()
            return False
        self.why = prove(pipe, self.client, self.key)
        if self.why:
            pipe.abort()
            if self.why == REFUSED:         # a new key was made since this process began
                before = self.key
                self.look()
                if self.keyed.wait(KEY_S) and self.key and self.key != before:
                    return self.reach()
            return False
        pipe.setReadBufferSize(0)
        self.pipe = pipe
        by = Launcher.current()
        about = {"protocol": agent_home.PROTOCOL, "version": __version__, "pid": os.getpid(), **({"program": by.image.name, "program_pid": by.pid} if by else {})}
        for doc in ({"jsonrpc": "2.0", "method": "bridge/hello", "params": about}, {**self.hello, "id": "bridge"},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"}):
            pipe.write(json.dumps(doc).encode() + b"\n")
        pipe.readyRead.connect(self.receive)
        pipe.disconnected.connect(self.lost)
        return True

    def back(self):
        """Jester has written its address, or taken it away, or is being uninstalled."""
        if agent_home.leaving(self.at):
            return self.end()
        if self.ready and self.pipe is None and agent_home.desktop(self.at):
            if not self.key and self.keyed.is_set():
                self.look()
            if self.reach():
                self.tell({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})

    def receive(self):
        pipe = self.pipe
        while pipe is not None and pipe is self.pipe and not self.over and pipe.canReadLine():
            line = bytes(pipe.readLine())
            try:
                doc = json.loads(line)
                number = json.dumps(doc.get("id"))
            except (ValueError, AttributeError, RecursionError):
                return self.lost()
            if "method" not in doc:
                if number not in self.open:     # the answer to our own first message, or to what was taken back
                    continue
                del self.open[number]
            self.tell(line)
            self.beat()
        if self.leaving and not self.open:
            self.end()

    def beat(self):
        if self.open:
            self.watch.start(ANSWER_S * 1000)
        else:
            self.watch.stop()

    def slow(self):
        self.lost(SLOW)

    def lost(self, why=CUT):
        pipe, self.pipe = self.pipe, None
        if pipe is None:
            return
        pipe.blockSignals(True)
        pipe.abort()
        pipe.deleteLater()
        self.watch.stop()
        waiting, self.open = list(self.open.values()), {}
        for number in waiting:
            self.fail(number, why)
        if self.leaving:
            self.end()

    def end(self):
        if not self.over:
            self.over = True
            self.app.exit(0)


def run(client: str, at: str | None) -> int:
    if not agent_home.ID.fullmatch(client):
        print("Jester: unknown program name.", file=sys.stderr)
        return 2
    folder = Path(at) if at else agent_home._usual()
    if not folder.is_dir():
        folder = agent_home.folder()
    if agent_home.leaving(folder, 30):      # Jester's files are being replaced right now
        print("Jester is being updated. Start this again in a minute.", file=sys.stderr)
        return 3
    app = QCoreApplication.instance() or QCoreApplication(["jester-bridge"])
    # A reader of its own: the thread may still be waiting in it when the program ends, and Python has to close sys.stdin itself.
    bridge = Bridge(app, client, folder, io.open(os.dup(sys.stdin.fileno()), "rb"), sys.stdout.buffer)
    threading.Thread(target=bridge.read, name="jester-bridge", daemon=True).start()
    try:
        return app.exec()
    finally:
        if bridge.pipe is not None:
            bridge.pipe.blockSignals(True)
            bridge.pipe.abort()
