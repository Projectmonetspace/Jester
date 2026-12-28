"""One-time local reminders triggered by a phrase the user submits. No background capture."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from . import memory, vault
from .paths import data_dir
from .secrets import redact

_LOCK = threading.RLock()
_DAYS = 7
_MAX = 30
_ADD = re.compile(r"remind me when i mention (.{1,60}?) to (.{1,160})", re.I)
_DROP = re.compile(r"forget (?:the )?reminder about (.{1,60})", re.I)


def _phrase(text: str) -> str:
    return " ".join(memory.words(text))


class Reminders:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "context-reminders.json"

    def _write(self, rows: list[dict]) -> None:
        vault.write(self.path, json.dumps(rows, ensure_ascii=False))

    def _current(self, now: float) -> list[dict]:
        try:
            items = json.loads(vault.read(self.path))
        except FileNotFoundError:
            return []
        if not isinstance(items, list) or len(items) > _MAX:
            raise ValueError
        for row in items:
            if (not isinstance(row, dict) or set(row) != {"topic", "note", "expires", "ready"}
                    or not isinstance(row["topic"], str) or not isinstance(row["note"], str)
                    or type(row["expires"]) not in (int, float) or type(row["ready"]) is not bool):
                raise ValueError
        rows = [r for r in items if now < r["expires"]]
        if len(rows) != len(items):
            self._write(rows)
        return rows

    def add(self, topic: str, note: str) -> str:
        with _LOCK:
            text = topic + " " + note
            key = _phrase(topic)
            if not key or not note.strip() or len(topic) > 60 or len(note) > 160:
                return "Choose a short topic and reminder."
            if memory.sensitive(text) or redact(text) != text:
                return "I can't keep sensitive details in a reminder."
            now = time.time()
            rows = self._current(now)
            if any(_phrase(r["topic"]) == key for r in rows):
                return "A reminder already uses that topic. Forget it before replacing it."
            if len(rows) >= _MAX:
                return "Remove a reminder before adding another."
            rows.append(dict(topic=topic, note=note, expires=now + _DAYS * 86400, ready=False))
            self._write(rows)
            return "Saved on this computer for seven days, or until you read it."

    def match(self, text: str) -> bool:
        """Mark matching entries ready without adding their contents to the task."""
        with _LOCK:
            rows = self._current(time.time())
            if not rows:
                return False
            phrase = " " + _phrase(text) + " "
            found = False
            for row in rows:
                if not row["ready"] and " " + _phrase(row["topic"]) + " " in phrase:
                    row["ready"] = found = True
            if found:
                self._write(rows)
            return found

    def take(self) -> str:
        with _LOCK:
            rows = self._current(time.time())
            for i, row in enumerate(rows):
                if row["ready"]:
                    rows.pop(i)
                    self._write(rows)
                    return row["note"]
        return ""

    def forget(self, topic: str) -> bool:
        with _LOCK:
            rows = self._current(time.time())
            keep = [r for r in rows if _phrase(r["topic"]) != _phrase(topic)]
            if len(keep) == len(rows):
                return False
            self._write(keep)
            return True

    def export(self, target: Path) -> None:
        """Explicit plaintext export to a new file only."""
        with _LOCK:
            data = json.dumps(self._current(time.time()), ensure_ascii=False, indent=2)
            if target.resolve() in (self.path.resolve(), vault.where(self.path).resolve()):
                raise ValueError
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)

    def clear(self) -> None:
        with _LOCK:
            self._write([])


def command(text: str, enabled: bool) -> str | None:
    """Reserve management commands even when disabled. Never forward a note to a planner."""
    text = text.strip().rstrip(".!?")
    store = Reminders()
    if m := _DROP.fullmatch(text):
        return "Forgot the reminder." if store.forget(m[1]) else "No matching reminder."
    if not enabled:
        return "Turn on Context reminders in Settings → Behaviour first."
    if text.casefold() == "show my reminder":
        return store.take() or "No reminder is ready."
    if m := _ADD.fullmatch(text):
        return store.add(*m.groups())
    return "Try “remind me when I mention groceries to bring a bag”."
