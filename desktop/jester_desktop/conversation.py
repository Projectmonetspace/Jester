"""Reviewed plain text only, held in RAM for a single live paired conversation."""
from __future__ import annotations

import re
import secrets
import threading
import time
from collections.abc import Callable

KEY = re.compile(r"[a-f0-9]{32}")
MAX_BYTES = 4000
MINUTES = 15
LIMIT = 5


def valid(text):
    return (isinstance(text, str) and bool(text.strip()) and len(text) <= MAX_BYTES
            and all(c == "\n" or c.isprintable() for c in text)
            and len(text.encode("utf-8")) <= MAX_BYTES)


class Conversation:
    """Both peers open a view. A fresh address on each side confines messages to this view."""

    def __init__(self, who: str, send: Callable):
        self.who = who
        self._send = send
        self._lock = threading.RLock()
        self.key = secrets.token_hex(16)
        self.other = ""
        self.expires = time.monotonic() + MINUTES * 60
        self._rows = []
        self.sent = self.received = 0

    def _emit(self, kind, **kw):
        return self._send(self.who, {"t": "conversation", "op": kind, "key": self.key, "to": self.other, **kw})

    def begin(self):
        with self._lock:
            if not self._emit("hello"):
                self.close(False)

    def close(self, tell=True):
        with self._lock:
            if self.key and self.other and tell:
                self._emit("close")
            self.key = self.other = ""
            self._rows.clear()
            self.sent = self.received = 0

    def view(self):
        with self._lock:
            if time.monotonic() >= self.expires:
                self.close()
            return bool(self.key), bool(self.other), tuple(self._rows)

    def share(self, text):
        with self._lock:
            if not self.view()[1] or self.sent >= LIMIT or not valid(text):
                return False
            if not self._emit("entry", n=self.sent + 1, text=text):
                self.close(False)
                return False
            self.sent += 1
            self._rows.append(("Computer", text))
            return True

    def receive(self, who, msg):
        with self._lock:
            key, op = msg.get("key"), msg.get("op")
            if who != self.who or not self.view()[0] or not isinstance(key, str) or not KEY.fullmatch(key):
                return
            if self.other and self.other != key:
                return
            if op == "hello":
                self.other = key
                if not self._emit("ready"):
                    self.close(False)
                return
            if msg.get("to") != self.key:
                return
            if op == "ready":
                self.other = key
            elif key == self.other:
                if op == "close":
                    self.close(False)
                elif (op == "entry" and self.received < LIMIT and type(msg.get("n")) is int
                      and msg["n"] == self.received + 1 and valid(msg.get("text"))):
                    self.received += 1
                    self._rows.append(("Phone", msg["text"]))
