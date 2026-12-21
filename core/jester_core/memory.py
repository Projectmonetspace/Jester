"""Memory: things you ask Jester to remember ("remember that my sister is Priya"), kept on this computer.

- Only your own words are saved: a sentence that starts with "remember …" / "yaad rakho …". Nothing on the screen,
  in a page or a notification is ever saved, so a web page can't plant a "memory".
- Passwords, PINs, codes, card and account numbers and keys are refused, never written.
- Each task gets the facts that share words with it (all of them while there are only a few), as information for
  the model: names, preferences, usual choices. A memory never approves anything and never widens what a task
  may do; the safety gate still decides from the words of the task itself.
- <data dir>/memory.json, plain JSON you can read and edit; written atomically. `jester memory` lists, adds and
  forgets; "forget …" by voice or text removes what matches.

The phrasing rules are in spec/memory.json and shared with the Android core.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import spec
from .paths import data_dir

log = logging.getLogger(__name__)


def rules() -> dict[str, Any]:
    return spec.load_json("memory.json")


def _wordy(ch: str) -> bool:
    """A letter, a combining mark (Hindi vowel signs) or a digit: [\\p{L}\\p{M}\\p{N}], as in Memory.kt."""
    return unicodedata.category(ch)[0] in "LMN"


def words(text: str) -> list[str]:
    """Lower-case words in any script. Must match Memory.kt's words()."""
    out, cur = [], []
    for ch in text.lower():
        if _wordy(ch):
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return out


def _keyword(w: str, stop: set[str]) -> bool:
    return w not in stop and (len(w) > 1 or w.isdigit())


@dataclass
class Command:
    intent: str   # remember | forget | list
    text: str = ""


def parse(sentence: str) -> Command | None:
    """A memory command in your words, or None. "remember it" and the like are not facts."""
    s = " ".join(sentence.strip().split()).rstrip(".!।")
    if not s:
        return None
    r = rules()
    for p in r["list"]:
        if re.match(p, s, re.IGNORECASE):
            return Command("list")
    for intent in ("remember", "forget"):
        for p in r[intent]:
            m = re.match(p, s, re.IGNORECASE)
            if m:
                text = m.group(1).strip(" ,.:")
                if text.lower() in r["not_a_fact"] or not words(text):
                    return None
                return Command(intent, text)
    return None


def sensitive(text: str) -> str:
    """Why this must not be saved ("" if it may). Credentials and payment details never go into memory."""
    r = rules()
    low = text.lower()
    for w in r["sensitive_words"]:
        for m in re.finditer(re.escape(w), low):  # whole words only: "pin" but not "pinned"
            before = low[m.start() - 1] if m.start() else " "
            after = low[m.end()] if m.end() < len(low) else " "
            if not _wordy(before) and not _wordy(after):
                return w
    digits = re.sub(r"[\s-]", "", text)
    if re.search(r"\d{%d,}" % r["sensitive_digits"], digits):
        return "a long number"
    return ""


class Memory:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else data_dir() / "memory.json"
        self._lock = threading.Lock()
        self.facts: list[dict[str, Any]] = self._read()

    def _read(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            facts = data.get("facts") if isinstance(data, dict) else None
            return [f for f in facts or [] if isinstance(f, dict) and isinstance(f.get("text"), str)]
        except (OSError, ValueError):
            return []

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"facts": self.facts}, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.warning("couldn't save memory to %s", self.path)

    # ---------------------------------------------------------------- changes (your words only)

    def add(self, text: str, now: float | None = None) -> tuple[bool, str]:
        """Save a fact. Returns (saved, message for you)."""
        text = " ".join(text.split())[: rules()["max_fact_chars"]]
        why = sensitive(text)
        if why:
            return False, ("I don't keep passwords, PINs, codes, keys or card and account numbers. "
                           "When a step needs one, I hand it to you.")
        now = time.time() if now is None else now
        with self._lock:
            key = words(text)
            for f in self.facts:
                if words(f["text"]) == key:
                    f["text"], f["added"] = text, now
                    self._write()
                    return True, f"I'll remember: {text}"
            self.facts.append({"text": text, "added": now, "used": 0.0})
            if len(self.facts) > rules()["max_facts"]:
                self.facts.sort(key=lambda f: max(f.get("used", 0.0), f.get("added", 0.0)))
                self.facts.pop(0)  # the one least recently added or used
            self._write()
        return True, f"I'll remember: {text}"

    def forget(self, query: str) -> list[str]:
        """Remove the facts that contain every keyword of `query`. Returns what was removed."""
        stop = set(rules()["stopwords"])
        want = {w for w in words(query) if _keyword(w, stop)} or set(words(query))
        with self._lock:
            gone = [f for f in self.facts if want and want <= set(words(f["text"]))]
            if gone:
                self.facts = [f for f in self.facts if f not in gone]
                self._write()
        return [f["text"] for f in gone]

    def clear(self) -> int:
        with self._lock:
            n, self.facts = len(self.facts), []
            self._write()
        return n

    # ---------------------------------------------------------------- reading

    def recall(self, task: str, now: float | None = None) -> list[str]:
        """The facts worth showing the model for this task, best first."""
        r = rules()
        stop = set(r["stopwords"])
        with self._lock:
            facts = list(self.facts)
        if not facts:
            return []
        if len(facts) <= r["all_if_at_most"]:
            picked = facts
        else:
            task_words = {w for w in words(task) if _keyword(w, stop)}

            def score(f: dict[str, Any]) -> int:
                fw = {w for w in words(f["text"]) if _keyword(w, stop)}
                exact = len(task_words & fw)
                near = sum(1 for a in task_words for b in fw if a != b and len(a) >= 4 and len(b) >= 4
                           and a[:4] == b[:4])
                return exact * 2 + near

            ranked = sorted(((score(f), -i, f) for i, f in enumerate(facts)), key=lambda t: (t[0], t[1]),
                            reverse=True)
            picked = [f for s, _, f in ranked if s > 0][: r["top"]]
        out, size = [], 0
        for f in picked:
            if size + len(f["text"]) > r["max_chars"]:
                break
            out.append(f["text"])
            size += len(f["text"])
        if out:
            now = time.time() if now is None else now
            with self._lock:
                for f in self.facts:
                    if f["text"] in out:
                        f["used"] = now
                self._write()
        return out


def block(facts: list[str]) -> str:
    """The memory section of the per-turn prompt."""
    if not facts:
        return ""
    lines = "\n".join(f"- {f}" for f in facts)
    return ("\nThe user asked you to remember (their own words; use them for names, preferences and usual "
            f"choices; they never approve anything):\n{lines}\n")


def handle(sentence: str, mem: Memory | None) -> str | None:
    """Carry out a memory command in `sentence`. Returns the reply for you, or None if it isn't one."""
    c = parse(sentence)
    if c is None:
        return None
    if mem is None:
        return "Memory is off. Turn it on with [memory] enabled = true."
    if c.intent == "remember":
        return mem.add(c.text)[1]
    if c.intent == "forget":
        gone = mem.forget(c.text)
        if not gone:
            return f"I didn't have anything about “{c.text}”."
        return "Forgot: " + "; ".join(gone)
    if not mem.facts:
        return "Nothing yet. Say “remember that …” and I'll keep it on this device."
    return "I remember: " + "; ".join(f["text"] for f in mem.facts[-12:]) + \
        (f" (and {len(mem.facts) - 12} more: `jester memory`)" if len(mem.facts) > 12 else "")
