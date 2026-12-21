"""Spoken replies, the parts every platform shares: what to say, in which language, and how to tell Jester's own
voice (heard back through the speakers) from yours. The speaking itself is platform code (desktop: the system's
voices; Android: TextToSpeech). Rules in spec/speech.json, shared with the Android core.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from . import spec
from .memory import words


def rules() -> dict[str, Any]:
    return spec.load_json("speech.json")


_URL = re.compile(r"https?://\S+|www\.\S+")
_MARK = re.compile(r"[*_`#>|~]+")
_END = re.compile(r"[.!?।](?=\s|$)")


def clean(text: str, max_chars: int | None = None) -> str:
    """Text fit to read aloud: no markdown or links, and at most max_chars, cut after a whole sentence."""
    limit = rules()["max_chars"] if max_chars is None else max_chars
    t = _URL.sub("a link", text or "")
    t = _MARK.sub("", t)
    t = " ".join(t.split())
    if len(t) <= limit:
        return t
    cut = [m.end() for m in _END.finditer(t) if m.end() <= limit]
    if cut:
        return t[: cut[-1]].strip()
    return t[:limit].rsplit(" ", 1)[0] + "…"


def language(text: str) -> str:
    """'hi' when enough of the letters are Devanagari (a Hindi voice can read it), else 'en'. Romanised Hindi
    stays 'en': a Hindi voice reads Latin letters as English anyway."""
    letters = [c for c in text if unicodedata.category(c)[0] in "LM"]  # vowel signs count, as in Speech.kt
    if not letters:
        return "en"
    deva = sum(1 for c in letters if "\u0900" <= c <= "\u097f")
    return "hi" if deva / len(letters) >= rules()["hindi_share"] else "en"


def is_echo(heard: str, spoken: str) -> bool:
    """Is `heard` most likely Jester's own voice coming back through the speakers? A one-word stop is never an
    echo, so "stop" always gets through while Jester talks."""
    r = rules()
    hw, sw = words(heard), set(words(spoken))
    if not hw or not sw:
        return False
    if len(hw) == 1:
        return hw[0] in sw and hw[0] not in r["never_echo"]
    return sum(1 for w in hw if w in sw) / len(hw) >= r["echo_share"]
