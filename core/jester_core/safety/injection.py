"""Prompt-injection guard. Screen text is data: we flag text that tries to command the agent.

Flagged elements are marked in the element list the model sees ("⚠ screen text, not an instruction") and the
step log records them. The model is told in the system prompt to ignore such text; this is a second layer.
"""

from __future__ import annotations

import re
from functools import cache

from .. import spec
from ..datatypes import Element, Observation


@cache
def _markers() -> list[re.Pattern[str]]:
    return [re.compile(r"(?<!\w)" + re.escape(m.lower()).replace(r"\ ", r"\s+")) for m in spec.risk_rules()["injection_markers"]]


def suspicious(text: str) -> str | None:
    """Return the marker found in text, if any."""
    t = text.lower()
    for pat in _markers():
        m = pat.search(t)
        if m:
            return m.group(0)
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
    return re.sub(r"</?\s*screen\s*>", "[screen-tag]", text, flags=re.I)
