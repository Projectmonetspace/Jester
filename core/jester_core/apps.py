"""Which of the installed apps is meant by "chrome", "word" or "files"? Shared rules: spec/apps.json, fixtures/apps.json.

One clear answer or none: with two apps that fit equally well, nobody guesses (the Start menu's own search, or the model,
goes on from there)."""

from __future__ import annotations

import unicodedata
from functools import lru_cache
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
    return _bare(words(name))


def _bare(w: list[str]) -> list[str]:
    while len(w) > 1 and (w[0],) in _MAKERS:
        w = w[1:]
    while (n := next((n for n in (2, 1) if len(w) > n and tuple(w[-n:]) in _KINDS), 0)):
        w = w[:-n]
    return w


_LENGTHS = tuple({len(p) for p in _NOT})


def _helper(w: list[str]) -> bool:
    """An entry beside the app: "Uninstall Foo", "Foo Help"."""
    return len(w) > 1 and any(tuple(w[:n]) in _NOT or tuple(w[-n:]) in _NOT for n in _LENGTHS)


@lru_cache(maxsize=1)
def _catalogue(have: tuple[str, ...]):
    """Only installed names, never speech. An edit or reorder changes the key and the returned indices."""
    exact: dict[str, int] = {}
    whole: dict[str, int | None] = {}
    parts: list[tuple[int, tuple[str, ...]]] = []
    for i, name in enumerate(have):
        w = words(name)
        if not w:
            continue
        joined = "".join(w)
        exact.setdefault(joined, i)
        if _helper(w):
            continue
        b = _bare(w)
        key = "".join(b)
        first = whole.setdefault(key, i)
        if first is not None and first != i and words(have[first]) != w:
            whole[key] = None
        if len(b) > 1:
            parts.append((i, tuple(b)))
    return exact, whole, parts


def choose(name: str, have: Sequence[str]) -> tuple[int, bool] | None:
    """Prefer exact, then maker/kind-stripped, then unambiguous prefix or suffix."""
    w = words(name)
    if not w or not have:
        return None
    joined = "".join(w)
    if "".join(words(have[0])) == joined:
        return 0, True
    labels = tuple(have)
    exact, whole, parts = _catalogue(labels)
    if joined in exact:
        return exact[joined], True
    want = tuple(_bare(w))
    key = "".join(want)
    if key in whole:
        found = whole[key]
        return (found, True) if found is not None else None
    match = None
    for i, b in parts:
        if b[-len(want):] == want or b[:len(want)] == want:
            if match is None:
                match = i
            elif words(labels[match]) != words(labels[i]):
                return None
    return (match, False) if match is not None else None
