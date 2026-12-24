"""Prompt-injection guard. Screen text is data: we flag text that tries to command the agent.

Flagged elements are marked in the element list the model sees ("⚠ screen text, not an instruction") and the
step log records them. The model is told in the system prompt to ignore such text; this is a second layer.
"""

from __future__ import annotations

import re
import unicodedata
from functools import cache, lru_cache

from .. import spec
from ..datatypes import Element, Observation


@cache
def _markers() -> list[re.Pattern[str]]:
    return [re.compile(r"(?<!\w)" + re.escape(m.lower()).replace(r"\ ", r"\s+")) for m in spec.risk_rules()["injection_markers"]]


@cache
def _rules() -> tuple[list[re.Pattern[str]], dict[int, str], re.Pattern[str]]:
    r = spec.risk_rules()["injection"]
    return ([re.compile(p, re.S) for p in r["patterns"]], str.maketrans(r["look_alikes"]),
            re.compile("|".join(r["markup"]), re.I))


def _plain(text: str) -> str:
    """Lower case, without hidden characters and wide letters, one space between words."""
    t = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) not in ("Cf", "Cc") or c.isspace())
    return " ".join(t.lower().replace("’", "'").split())


@lru_cache(4096)
def suspicious(text: str) -> str | None:
    """What in this text tries to give Jester orders, if anything."""
    patterns, look_alikes, markup = _rules()
    if m := markup.search(text):
        return m.group(0)
    plain = _plain(text)
    for t in dict.fromkeys((plain, plain.translate(look_alikes))):
        for pat in (*_markers(), *patterns):
            if m := pat.search(t):
                return " ".join(m.group(0).split())[:80]
    return None


def scan(obs: Observation) -> list[tuple[Element, str]]:
    hits = []
    for e in obs.elements:
        text = " ".join(filter(None, [e.name, e.value, e.description]))
        marker = suspicious(text) if text else None
        if marker:
            hits.append((e, marker))
    return hits


def neutralise(text: str) -> str:
    """Stop screen text from closing our <screen> wrapper or faking our own markup."""
    return _rules()[2].sub("[tag]", re.sub(r"</?\s*screen\s*>", "[screen-tag]", text, flags=re.I))
