"""Parse planner replies that carry several actions, and pick them out of a stream as soon as each one closes.

The planner replies with
    {"thought": "...", "plan": "...", "facts": {...}, "actions": [{"action": "click", ...}, {"action": "type", ...}]}
A single action object ({"action": "click", ...}) and the UI-TARS / AutoGLM text styles are still accepted;
they yield one action.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .parse import ParseError, _ANSWER, _THINK, parse_action

# Actions after which nothing else in the same batch may run.
TERMINAL = {"done", "ask_user", "look"}


@dataclass
class Batch:
    actions: list[dict[str, Any]] = field(default_factory=list)  # raw (un-normalised) action objects
    plan: str = ""
    thought: str = ""
    facts: Any = None      # exact values to keep for the rest of the task, unchecked (kept.py)


def _strip(text: str) -> str:
    raw = _THINK.sub("", text or "")
    m = _ANSWER.search(raw)
    return (m.group(1) if m else raw).strip()


def parse_batch(text: str) -> Batch:
    """Raw action objects from a complete JSON-style reply (not yet normalised). Raises ParseError."""
    raw = _strip(text)
    if not raw:
        raise ParseError("empty reply; reply with one JSON object")
    decoder = json.JSONDecoder()
    for i, ch in enumerate(raw):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(raw, i)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        if isinstance(obj.get("actions"), list):
            acts = [a for a in obj["actions"] if isinstance(a, dict)]
            if not acts:
                raise ParseError("\"actions\" is empty; give at least one action")
            return Batch(acts, str(obj.get("plan") or ""), str(obj.get("thought") or ""), obj.get("facts"))
        if any(k in obj for k in ("action", "type", "name")):
            plan = str(obj.pop("plan", "") or "")
            facts = obj.pop("facts", None)
            return Batch([obj], plan, str(obj.get("thought") or ""), facts)
    raise ParseError("no JSON object with an \"actions\" list found; reply with exactly one JSON object")


class BatchStreamParser:
    """Feed text deltas; get back each complete raw action object from the "actions" array as soon as it closes.

    A small JSON scanner (strings, escapes, nesting) that never re-reads text. Anything it cannot follow
    is left to finish(), which parses the full reply and returns the actions not yet emitted."""

    def __init__(self) -> None:
        self.buf: list[str] = []
        self._pos = 0
        self._start = 0                        # where the reply starts, after any thinking
        self._depth = 0
        self._in_str = False
        self._esc = False
        self._str_start = -1
        self._last_str = ""
        self._await_colon_key: str | None = None
        self._key_for_value: str | None = None
        self._array_depth: int | None = None   # depth inside the "actions" array
        self._obj_start: int | None = None
        self._text = ""
        self.emitted = 0
        self.head: Batch | None = None  # plan, thought and facts, known before the first action: a batch may end early

    def feed(self, delta: str) -> list[dict[str, Any]]:
        self._text += delta
        out: list[dict[str, Any]] = []
        t = self._text
        while self._pos < len(t):
            i, ch = self._pos, t[self._pos]
            self._pos += 1
            if self._in_str:
                if self._esc:
                    self._esc = False
                elif ch == "\\":
                    self._esc = True
                elif ch == '"':
                    self._in_str = False
                    try:
                        self._last_str = json.loads(t[self._str_start:i + 1])
                    except ValueError:
                        self._last_str = ""
                    if self._depth == 1 and self._array_depth is None:
                        self._await_colon_key = self._last_str
                continue
            if ch == "<" and self._depth == 0:
                # Thinking a host wrote into the reply (<think>…</think>): skip it, wait for it to close.
                head = t[i:i + 7].lower()
                if head == "<think>":
                    end = t.lower().find("</think>", i)
                    if end < 0:
                        self._pos = i
                        break
                    self._pos = self._start = end + 8
                    continue
                if "<think>".startswith(head) and i + len(head) == len(t):
                    self._pos = i
                    break
                continue
            if ch == '"':
                self._in_str, self._str_start = True, i
            elif ch == ":":
                self._key_for_value = self._await_colon_key if self._depth == 1 else None
                self._await_colon_key = None
            elif ch in "{[":
                self._depth += 1
                if ch == "[" and self._depth == 2 and self._key_for_value == "actions" and self._array_depth is None:
                    self._array_depth = 2
                    try:
                        obj = json.loads(t[t.index("{", self._start):i] + "[]}")
                        self.head = Batch([], str(obj.get("plan") or ""), str(obj.get("thought") or ""), obj.get("facts"))
                    except ValueError:
                        pass  # finish() reads it
                elif ch == "{" and self._array_depth is not None and self._depth == self._array_depth + 1:
                    self._obj_start = i
                self._key_for_value = None
            elif ch in "}]":
                if (ch == "}" and self._array_depth is not None and self._obj_start is not None
                        and self._depth == self._array_depth + 1):
                    try:
                        obj = json.loads(t[self._obj_start:i + 1])
                    except ValueError:
                        obj = None
                    self._obj_start = None
                    if isinstance(obj, dict):
                        out.append(obj)
                if ch == "]" and self._array_depth is not None and self._depth == self._array_depth:
                    self._array_depth = -1  # array closed; ignore anything later
                self._depth -= 1
            elif ch == ",":
                self._await_colon_key = None
        self.emitted += len(out)
        return out

    @property
    def text(self) -> str:
        return self._text

    def finish(self) -> Batch:
        """Parse the whole reply. .actions holds only the actions feed() has not already returned."""
        b = parse_batch(self._text)
        b.actions = b.actions[self.emitted:]
        return b


def normalise_style_reply(text: str, *, platform: str, prompt_style: str, convention: str,
                          image_size: tuple[int, int] | None) -> list[dict[str, Any]]:
    """Single-action text styles (uitars / autoglm) parsed into a one-action list of normalised actions."""
    return [parse_action(text, platform=platform, prompt_style=prompt_style, convention=convention,
                         image_size=image_size)]


def looks_like_text_style(text: str) -> bool:
    raw = _strip(text)
    return bool(re.match(r"^\s*(do|finish)\s*\(", raw) or re.search(r"(?im)^\s*Action\s*:", raw))
