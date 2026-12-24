"""Spoken replies, the parts every platform shares: what to say, in which language, and how to tell Jester's own
voice (heard back through the speakers) from yours. The speaking itself is platform code (desktop: the system's
voices; Android: TextToSpeech). Rules in spec/speech.json, shared with the Android core.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from itertools import pairwise
from typing import Any

from . import conductor, spec
from .memory import words
from .voice import strip_wake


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


def yours(heard: str, spoken: str, wake: str = "jester", spellings: Sequence[str] = (), platform: str = "desktop") -> str:
    """What you said, without Jester's own voice in front of it or behind it; "" if it was only its own voice.

    Its voice and yours often end up in one recording. Your part is taken out only where it is plain: from the wake word on, or a
    command that needs no thinking ("open YouTube", "stop"). Else a word it misheard of itself could become a task."""
    toks, own = heard.split(), words(spoken)
    if not own:
        return heard
    runs = set(pairwise(own))

    def its(part: list[str]) -> bool:
        return len(part) > 1 and is_echo(" ".join(part), spoken)

    def run(a: str, b: str) -> bool:
        w = words(f"{a} {b}")
        return len(w) > 1 and all(p in runs for p in pairwise(w))

    def plain(part: list[str]) -> bool:
        text = " ".join(part)
        return "".join(words(text)) not in "".join(own) and conductor.plain(text, platform) or text.casefold() in rules()["never_echo"]

    name = words(wake)
    if name and name[0] not in own:
        for i in range(1, len(toks)):
            if its(toks[:i] if i > 1 else toks[:1] * 2) and strip_wake(" ".join(toks[i:]), wake, spellings) is not None:
                return " ".join(toks[i:])
    for i in range(len(toks) - 1, 1, -1):
        if run(toks[i - 2], toks[i - 1]) and its(toks[:i]) and plain(toks[i:]):
            return " ".join(toks[i:])
    for i in range(1, len(toks) - 1):
        if run(toks[i], toks[i + 1]) and its(toks[i:]) and plain(toks[:i]):
            return " ".join(toks[:i])
    return "" if is_echo(heard, spoken) else heard
