"""What is taken out of the words on the screen, and of what tools read, before they go to an AI model.

Card and ID numbers, one-time codes, passwords that are written out, and keys (spec/privacy.json, shared with the phone).
The numbers must also add up, so an order number stays. On a screenshot, the small fields they are in are blacked out, as
password fields always are. It is a filter, not a promise: what no rule knows still goes out.
"""
from __future__ import annotations

import re
from dataclasses import replace
from functools import cache
from typing import Any

from . import secrets, spec
from .datatypes import Observation

MOST_OF_SCREEN = 0.2       # a bigger element (a whole document) isn't blacked out: there would be nothing left to see


def _luhn(text: str) -> bool:
    from .safety.gate import luhn_ok
    return luhn_ok(text)


def _iban(text: str) -> bool:
    t = re.sub(r"\s", "", text)
    if not 15 <= len(t) <= 34:
        return False
    return int("".join(str(int(c, 36)) for c in t[4:] + t[:4])) % 97 == 1


_D = ((0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5), (2, 3, 4, 0, 1, 7, 8, 9, 5, 6), (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
      (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1), (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
      (8, 7, 6, 5, 9, 3, 2, 1, 0, 4), (9, 8, 7, 6, 5, 4, 3, 2, 1, 0))
_P = ((0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), (5, 8, 0, 3, 7, 9, 6, 1, 4, 2), (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
      (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1), (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8))


def _verhoeff(text: str) -> bool:
    c = 0
    for i, d in enumerate(reversed([int(x) for x in text if x.isdigit()])):
        c = _D[c][_P[i % 8][d]]
    return c == 0


_CHECKS = {"": lambda t: True, "luhn": _luhn, "iban": _iban, "verhoeff": _verhoeff}


@cache
def _rules() -> list[tuple[re.Pattern[str], Any, str]]:
    d = spec.load_json("privacy.json")
    return [(re.compile(p), _CHECKS[check], f"{d['mark']}{instead}]") for _, p, check, instead in d["rules"]]


def mark() -> str:
    """How everything that was taken out starts. A model that writes this back would destroy the original."""
    return spec.load_json("privacy.json")["mark"]


def clean(text: str) -> str:
    """The text without what looks sensitive."""
    if not text or len(text) < 3:
        return text
    for v in secrets.known():
        text = text.replace(v, f"{mark()}key]")
    for pattern, right, instead in _rules():
        def swap(m: re.Match[str], right: Any = right, instead: str = instead) -> str:
            keep = m.group(1) if m.re.groups else ""
            return keep + instead if right(m.group(0)[len(keep):]) else m.group(0)
        text = pattern.sub(swap, text)
    return text


class Harmless:
    """Words of the last look that had nothing sensitive in them. Most of a screen is the same on the next look, and those
    words need no second check. Only what came out unchanged is kept, and only while your saved keys are the same."""

    def __init__(self) -> None:
        self.keys: list[str] = []
        self.words: set[str] = set()


def clean_screen(obs: Observation, words: bool = True, last: Harmless | None = None) -> Observation:
    """The same screen with the sensitive words replaced (if `words`), and their fields and password fields black on the
    picture. `last`: what the look before found harmless; it is updated."""
    black, out = [], []
    keys = secrets.known()
    before = last.words if last is not None and last.keys == keys else set()
    fine: set[str] = set()

    def checked(text: str) -> str:
        if text in before or text in fine:
            fine.add(text)
            return text
        new = clean(text)
        if new == text:
            fine.add(text)
        return new

    for e in obs.elements:
        name, value, description = (checked(e.name), checked(e.value), checked(e.description)) if words else (e.name, e.value, e.description)
        differs = name != e.name or value != e.value or description != e.description
        new = replace(e, name=name, value=value, description=description) if differs else e
        x, y, w, h = e.bounds
        if e.password or (differs and w * h <= MOST_OF_SCREEN * max(1, obs.width * obs.height)):
            black.append(e.bounds)
        out.append(new)
    obs.elements = out
    if words:
        obs.window_title = checked(obs.window_title)
    if last is not None:
        last.keys, last.words = keys, fine
    if black and obs.image is not None and obs.width:
        from .log import mask
        k = obs.image.width / obs.width
        obs.image = mask(obs.image, [(x * k, y * k, w * k, h * k) for x, y, w, h in black])
    return obs
