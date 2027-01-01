"""What you asked and what Jester answered, on this device and, if you want, on the paired one too.

Off until you choose how long to keep it (log.conversation_days). Kept in history.json, encrypted like memory. What looks like
a password, a code or a card number is left out whole. The rules are in spec/history.json; History.kt has the same.

Two devices share it by telling each other everything they have. An exchange has a random id and never changes, and a deletion
always wins, so it doesn't matter who tells first or how often. Deletions go to the other device even when sharing is off:
they are ids and times, no words. No model ever gets any of this.

What is older than you chose is never given out: not shown, found, exported or shared, whoever holds this object and however
long. prune() takes it off the disk too; due() says when that is next.
"""
from __future__ import annotations

import json
import re
import secrets as rnd
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import spec, vault
from .memory import sensitive
from .paths import data_dir
from .secrets import redact

_ID = re.compile(r"[a-z0-9]{1,16}")
_DAY = 86400.0
_lock = threading.RLock()


@lru_cache(maxsize=1)
def rules() -> dict[str, Any]:
    return json.loads((spec.spec_dir() / "history.json").read_text(encoding="utf-8"))


def _words(text: Any) -> str:
    return " ".join(redact(str(text or "")).split())[:rules()["max_chars"]]


def days(log: dict[str, Any] | None) -> int:
    """How long you want it kept (the [log] part of the config). 0: not at all."""
    return int((log or {}).get("conversation_days") or 0)


def may_store(log: dict[str, Any] | None) -> bool:
    """New words may go to the disk: encrypted, or readable because you said so. A computer that can't encrypt is no such yes."""
    log = log or {}
    return days(log) > 0 and (vault.is_on() or not log.get("encrypt", True) or bool(log.get("history_readable", False)))


class History:
    """keep_days: 0 = keep nothing (and forget what there was)."""

    def __init__(self, keep_days: int, path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.keep, self.path, self.clock = int(keep_days), path or data_dir() / "history.json", clock
        self._load()

    def _load(self) -> None:
        """What is on the disk now, whatever its age."""
        self._all: list[dict[str, Any]] = []        # oldest first
        self.gone: dict[str, float] = {}
        self.cleared = 0.0
        try:
            d = json.loads(vault.read(self.path))
            self._all = [e for e in map(self._entry, d.get("entries") or []) if e]
            self.gone = self._gone(d.get("gone"))
            self.cleared = float(d.get("cleared") or 0)
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    @property
    def entries(self) -> list[dict[str, Any]]:
        """Oldest first, and only what you still want kept at this moment."""
        now = self.clock()
        return [e for e in self._all if self._wanted(e, now)]

    def _wanted(self, e: dict[str, Any], now: float) -> bool:
        return now - e["at"] < self.keep * _DAY

    def due(self) -> float | None:
        """When the next one becomes too old. In the past: something on the disk already is. None: there is nothing."""
        oldest = min((e["at"] for e in self._all), default=None)
        return None if oldest is None else oldest + self.keep * _DAY

    @staticmethod
    def stamp(path: Path | None = None) -> tuple[Any, ...]:
        """Changes whenever the file does, without reading it."""
        try:
            s = vault.where(path or data_dir() / "history.json").stat()
        except OSError:
            return ()
        return s.st_mtime_ns, s.st_size, s.st_ino

    @staticmethod
    def _gone(raw: Any) -> dict[str, float]:
        return {k: float(v) for k, v in raw.items() if isinstance(k, str) and _ID.fullmatch(k) and isinstance(v, (int, float))} \
            if isinstance(raw, dict) else {}

    @staticmethod
    def _entry(raw: Any) -> dict[str, Any] | None:
        """Checked, whoever it came from."""
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not _ID.fullmatch(raw["id"]) \
                or not isinstance(raw.get("at"), (int, float)):
            return None
        you, reply = _words(raw.get("you")), _words(raw.get("reply"))
        if not you or sensitive(you) or sensitive(reply):
            return None
        return {"id": raw["id"], "at": float(raw["at"]), "you": you, "reply": reply, "ok": raw.get("ok") is not False,
                "where": _words(raw.get("where"))[:40]}

    def _tidy(self, now: float) -> None:
        r = rules()
        self._all = sorted((e for e in self._all if e["id"] not in self.gone and e["at"] > self.cleared
                            and self._wanted(e, now)), key=lambda e: e["at"])[-r["max_entries"]:]
        self.gone = {k: t for k, t in self.gone.items() if now - t < r["gone_days"] * _DAY}      # after it did its work, however old

    def _write(self) -> bool:
        if not self._all and not self.gone and not self.cleared and not vault.where(self.path).exists():
            return True
        try:
            vault.write(self.path, json.dumps({"entries": self._all, "gone": self.gone, "cleared": self.cleared}, ensure_ascii=False))
            return True
        except OSError:
            return False

    # ---------------------------------------------------------------- changes

    def add(self, you: str, reply: str, *, ok: bool = True, where: str = "", now: float | None = None, id: str = "") -> bool:
        now = self.clock() if now is None else now
        e = self._entry({"id": id or rnd.token_hex(8), "at": now, "you": you, "reply": reply, "ok": ok, "where": where})
        if self.keep <= 0 or e is None:
            return False
        with _lock:
            self._load()       # another part of Jester may have written meanwhile
            self._all.append(e)
            self._tidy(now)
            return self._write()

    def delete(self, ids: set[str], now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        with _lock:
            self._load()
            self.gone.update({e["id"]: now for e in self._all if e["id"] in ids})
            self._tidy(now)
            return self._write()

    def clear(self, now: float | None = None) -> bool:
        """Everything up to now, here and, once it hears of it, on the other device."""
        with _lock:
            self._load()
            self.cleared = max(self.cleared, self.clock() if now is None else now)
            self._tidy(self.cleared)
            return self._write()

    def prune(self, now: float | None = None) -> None:
        """What is too old goes now, also from the disk."""
        with _lock:
            self._load()
            before = len(self._all)
            self._tidy(self.clock() if now is None else now)
            if len(self._all) != before:
                self._write()

    # ---------------------------------------------------------------- the other device

    def share(self, gone_only: bool = False) -> dict[str, Any]:
        """What the other device is told: the newest that fit, and every deletion."""
        out: list[dict[str, Any]] = []
        room = 0 if gone_only else rules()["max_share_bytes"]
        for e in reversed(self.entries):
            room -= len(json.dumps(e, ensure_ascii=False).encode())
            if room < 0:
                break
            out.append(e)
        return {"entries": out, "gone": dict(self.gone), "cleared": self.cleared}

    def merge(self, other: dict[str, Any], now: float | None = None, gone_only: bool = False) -> bool:
        """Take over what the other device has. gone_only: just its deletions. True if that changed anything here."""
        now = self.clock() if now is None else now
        with _lock:
            self._load()
            before = ([e["id"] for e in self._all], dict(self.gone), self.cleared)
            for k, t in self._gone(other.get("gone")).items():
                self.gone.setdefault(k, min(t, now))                  # a clock that is ahead
            if isinstance(other.get("cleared"), (int, float)):
                self.cleared = max(self.cleared, min(float(other["cleared"]), now))
            have = {e["id"] for e in self._all}
            theirs = other.get("entries") if not gone_only else None
            for e in map(self._entry, (theirs if isinstance(theirs, list) else [])[:rules()["max_entries"]]):
                if e is not None and e["id"] not in have:
                    e["at"] = min(e["at"], now)
                    have.add(e["id"])
                    self._all.append(e)
            self._tidy(now)
            changed = before != ([e["id"] for e in self._all], self.gone, self.cleared)
            if changed:
                self._write()
            return changed

    # ---------------------------------------------------------------- for you

    def find(self, words: str = "") -> list[dict[str, Any]]:
        """Newest first, with all these words."""
        want = words.casefold().split()
        return [e for e in reversed(self.entries) if all(w in f"{e['you']} {e['reply']}".casefold() for w in want)]

    def text(self) -> str:
        """All of it as a text file, oldest first."""
        out = ["# What you asked Jester", ""]
        for e in self.entries:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(e["at"]))
            out += [f"## {when}" + (f", {e['where']}" if e["where"] else "") + ("" if e["ok"] else ", didn't finish"), "", f"You: {e['you']}", "",
                    f"Jester: {e['reply'] or '(no words)'}", ""]
        return "\n".join(out)
