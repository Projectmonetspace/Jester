"""Which of the installed apps is meant by "chrome", "word" or "files"? Shared rules: spec/apps.json, fixtures/apps.json.

One clear answer or none: with two apps that fit equally well, nobody guesses (the Start menu's own search, or the model,
goes on from there)."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

from . import spec

_S = spec.load_json("apps.json")
_MAKERS, _KINDS, _NOT = ({tuple(p.split()) for p in _S[k]} for k in ("makers", "kinds", "not_the_app"))


def words(name: str) -> list[str]:
    """The words of a name, small, without signs: "Visual Studio Code – Insiders" is visual, studio, code, insiders."""
    s = unicodedata.normalize("NFC", name).lower()
    return "".join(c if unicodedata.category(c)[0] in "LNM" else " " for c in s).split()


def bare(name: str) -> list[str]:
    """The words that name the app: without its maker in front and its kind at the end, as long as something is left."""
    w = words(name)
    while len(w) > 1 and (w[0],) in _MAKERS:
        w = w[1:]
    while (n := next((n for n in (2, 1) if len(w) > n and tuple(w[-n:]) in _KINDS), 0)):
        w = w[:-n]
    return w


def _helper(w: list[str]) -> bool:
    """An entry beside the app: "Uninstall Foo", "Foo Help"."""
    return any(tuple(w[:len(p)]) == p or tuple(w[-len(p):]) == p for p in _NOT) and len(w) > 1


def choose(name: str, have: Sequence[str]) -> tuple[int, bool] | None:
    """(which one, is that its whole name?) or None when no app or more than one fits."""
    want, joined = bare(name), "".join(words(name))
    if not want:
        return None
    named: list[int] = []
    partly: list[int] = []
    for i, h in enumerate(have):
        w = words(h)
        if not w:
            continue
        if "".join(w) == joined:
            return i, True                                # word for word, also "Windows Help" if you ask for that
        if _helper(w):
            continue
        b = bare(h)
        if "".join(b) == "".join(want):
            named.append(i)
        elif b[-len(want):] == want or b[:len(want)] == want:
            partly.append(i)
    for found, whole in ((named, True), (partly, False)):
        if found:
            one = len({tuple(words(have[i])) for i in found}) == 1    # the same app twice is still one
            return (found[0], whole) if one else None
    return None
