"""The first part of a spoken command: "open Chrome and …" may open Chrome while you are still speaking.

Two questions, both answered by fixed rules (spec/clauses.json, fixtures/clauses.json), never by a model:
- Early: may an app be opened now? Only opening an app may ever begin early. It must be the very first thing you say, name one
  app you have by its whole name, and be followed by "and" or "then", or by a silence ("open Chrome", and no more). The small grammar (which only knows such commands)
  suggests it; free dictation, which can hear anything, must have heard the same order, and the same name or one that sounds
  like it ("open grown and"). Dictation writes the nouns that sound like an app with their article: "open the crown and".
- rest(): once the whole sentence is there, what is left of it after that app was opened.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from . import apps, spec

_S = spec.load_json("clauses.json")


def _phrases(key: str) -> list[list[str]]:
    return sorted((apps.words(p) for p in _S[key]), key=len, reverse=True)


_OPEN, _AFTER, _POLITE, _JOINS, _MIND = map(_phrases, ("open", "open_after", "polite", "joins", "changed_mind"))
_BETWEEN = {apps.words(w)[0] for w in _S["between"]}
_MOST = int(_S["most_words"])
_ARTICLES = set(_S["articles"])
_SAID_AS = {tuple(p.split()): name for name, ps in _S["said_as"].items() for p in ps}
STEADY_S = 0.1             # the app must have been the same for this much more sound: two looks in a row
STILL_S = 0.5              # "open Chrome" and then nothing new for so long: that was all of it, or enough of it
LONG_NAME = 6              # letters: a name that nothing else is mistaken for
PATIENCE_S = 0.5           # "opening" may become "open Excel" in the next steps


def heard(text: str) -> list[str]:
    """The words of what a recogniser heard, with the apps it has no word for put back together ("what's app")."""
    w, out = apps.words(text), []
    while w:
        n = next((n for n in (3, 2) if tuple(w[:n]) in _SAID_AS), 1)
        out.append(_SAID_AS.get(tuple(w[:n]), w[0]))
        w = w[n:]
    return out


def _sounds(name: Sequence[str]) -> str:
    """The consonants, with those that are often mistaken for each other taken as one: "discord" and "discard" are tskrt."""
    s = "".join(name)
    for a, b in _S["sounds"]:
        s = s.replace(a, b)
    out = ""
    for c in s:
        if c not in _S["silent"] and not out.endswith(c):
            out += c
    return out


def alike(a: Sequence[str], b: Sequence[str]) -> bool:
    """They sound the same, but for one consonant too many or too few."""
    x, y = _sounds(a), _sounds(b)
    if min(len(x), len(y)) < int(_S["fewest_sounds"]) - 1 or max(len(x), len(y)) < int(_S["fewest_sounds"]) or abs(len(x) - len(y)) > 1:
        return False
    long, short = max(x, y, key=len), min(x, y, key=len)
    return x == y or (len(x) != len(y) and any(long[:i] + long[i + 1:] == short for i in range(len(long))))


def _at(w: Sequence[str], i: int, phrases: Iterable[list[str]]) -> int:
    """How many words of a phrase stand at place i (the longest one), or 0."""
    return next((len(p) for p in phrases if list(w[i:i + len(p)]) == p), 0)


def _start(w: Sequence[str]) -> int:
    i = 0
    while n := _at(w, i, _POLITE):
        i += n
    return i


def _tidy(name: Sequence[str]) -> list[str]:
    out = list(name)
    while len(out) > 1 and out[0] in _BETWEEN:
        out = out[1:]
    while len(out) > 1 and out[-1] in _BETWEEN:
        out = out[:-1]
    return out


def command(w: Sequence[str]) -> tuple[list[str], bool] | None:
    """(the name after "open", does "and" follow it?) when these words begin with an order to open something. None: they
    don't, and no more words will change that. An empty name: too few words to say."""
    i = _start(w)
    if i == len(w):
        return [], False
    n = _at(w, i, _OPEN)
    if n == 1 and _at(w, i, _AFTER):
        n = 0                                               # "start karo": the name should have come first
    if n:
        for j in range(i + n + 1, min(len(w), i + n + _MOST + 3)):
            if _at(w, j, _JOINS):
                return _tidy(w[i + n:j]), True
        return (_tidy(w[i + n:]), False) if len(w) - i - n <= _MOST + 2 else None
    if any(p[:len(w) - i] == list(w[i:]) for p in _OPEN):
        return [], False                                    # "switch", so far
    for j in range(i + 1, min(len(w), i + _MOST + 2)):      # "Chrome kholo aur …"
        if n := _at(w, j, _AFTER):
            return _tidy(w[i:j]), bool(_at(w, j + n, _JOINS))
    return ([], False) if len(w) - i <= _MOST else None


def grammar(have: Sequence[str]) -> list[str]:
    """Every order to open one of these apps, the way it may be said, for a recogniser that knows nothing else."""
    names = dict.fromkeys(" ".join(n) for h in have for n in (apps.bare(h), apps.words(h)) if 0 < len(n) <= _MOST)
    names |= dict.fromkeys(p for n, ps in _S["said_as"].items() if n in names for q in ps for p in (q, q.replace("what s", "what's")))
    return [*(f"{' '.join(o)} {n}" for n in names for o in _OPEN), *names,
            *(" ".join(p) for p in (*_OPEN, *_POLITE, *_JOINS, *_MIND)), *sorted(_BETWEEN)]        # "open the calculator"


def whole(name: Sequence[str], have: Sequence[str]) -> int | None:
    """The one app that is called this, by its whole name."""
    got = apps.choose(" ".join(name), have) if 0 < len(name) <= _MOST else None
    return got[0] if got and got[1] else None


def _suggests(w: Sequence[str], have: Sequence[str]) -> int | None:
    """The app right after "open", whatever comes next: the grammar has no words for the rest of your sentence."""
    i = _start(w)
    n = _at(w, i, _OPEN)
    if n:
        return next((k for j in range(min(len(w), i + n + _MOST + 1), i + n, -1)
                     if (k := whole(_tidy(w[i + n:j]), have)) is not None), None)
    c = command(w)
    return whole(c[0], have) if c else None


def first(text: str, have: Sequence[str]) -> str | None:
    """The app that "open <app> and …" begins with, if more is left to do after it and you didn't think better of it."""
    c = command(heard(text))
    i = whole(c[0], have) if c and c[1] else None
    left = rest(text, have[i], have) if i is not None else None
    return have[i] if i is not None and left is not None and left.text and not left.changed else None


class Early:
    """One sentence, look by look. feed() returns the app to open (its place in `have`), once; `over` says that nothing
    can come any more, so nobody needs to go on listening for it."""

    def __init__(self, have: Sequence[str]) -> None:
        self.have = have
        self.over = False
        self._app: int | None = None
        self._since = 0.0
        self._words: list[str] = []
        self._said: int | None = None          # the app whose very name dictation has written, and since when
        self._said_at = 0.0
        self._still = 0.0                      # since when dictation has heard nothing new
        self._whole: int | None = None         # the app, if the words so far are "open <app>" and no more
        self._not: float | None = None         # since when it hasn't been an order to open an app; the next look may correct that

    def feed(self, suggested: str, dictated: str, at: float) -> int | None:
        """suggested: what the grammar has heard so far, dictated: what free dictation has; both without the wake word.
        at: how much sound that was, in seconds."""
        if self.over:
            return None
        app = _suggests(heard(suggested), self.have)
        if app != self._app:
            self._app, self._since = app, at
        words = heard(dictated)
        if words != self._words:
            self._words, self._still = words, at
        order = command(words)
        fits, self._whole = order is not None, None
        said = whole(order[0], self.have) if order is not None else None
        if said != self._said:
            self._said, self._said_at = said, at
        if (order is not None and said is None and app is not None and _ARTICLES.isdisjoint(words)
                and alike(order[0], apps.bare(self.have[app]))):
            said = app
        if order is not None and not order[1] and app is not None and said == app:
            self._whole = app
            if at - max(self._still, self._since) >= STILL_S:
                self.over = True
                return app
        if order is not None and order[1]:
            if said is not None and said == app and at - self._since >= STEADY_S:
                self.over = True
                return app
            if app is None and self._said is not None and len("".join(order[0])) >= LONG_NAME and at - self._said_at >= STEADY_S:
                self.over = True                # the grammar heard no app, but dictation, which knows every word, wrote its name
                return self._said
            fits = said is not None             # "open the page about Chrome and": no app is called that
        if fits:
            self._not = None
        elif self._not is None:
            self._not = at
        elif at - self._not >= PATIENCE_S:
            self.over = True
        return None

    def end(self) -> int | None:
        """The sentence is over, and it was "open <app>": the app to open, unless that has happened."""
        app, done, self.over = self._whole, self.over, True
        return None if done else app


@dataclass(frozen=True)
class Rest:
    """What is left once the app is open. changed: you thought better of it; the app stays open, and that is said."""

    text: str = ""
    changed: bool = False


_WORD = re.compile(r"[^\s,.;:!?।؟…–—]+")


def rest(text: str, app: str, have: Sequence[str]) -> Rest | None:
    """The whole sentence, as the speech model wrote it, without its first part. None: it doesn't begin with opening that app,
    so the early one was a mistake, and the whole sentence counts."""
    spans = [(m.start(), m.end()) for m in _WORD.finditer(text)]
    w: list[str] = []
    ends: list[int] = []
    for a, b in spans:
        for x in apps.words(text[a:b]):
            w.append(x)
            ends.append(b)
    i = _start(w)
    n = _at(w, i, _OPEN)
    if n == 1 and _at(w, i, _AFTER):
        n = 0
    end = None
    for j in range(i + 1, min(len(w), i + n + _MOST + 2) + 1):
        name, after = (w[i + n:j], 0) if n else (w[i:j], _at(w, j, _AFTER))
        if not n and not after:
            continue
        k = whole(_tidy(name), have) if name else None
        if k is not None and have[k] == app:
            end = j + after                                 # the longest name that fits
    if end is None:
        return None
    left = text[ends[end - 1]:]
    if left and not _at(w, end, _JOINS) and not re.match(r"\s*[,.;:!?।؟…–—]", left):
        return None if end < len(w) else Rest()             # "open Chrome settings": something else was meant
    end += _at(w, end, _JOINS)
    changed = False
    while n := _at(w, end, _MIND):
        end, changed = end + n, True
    if end >= len(w):
        return Rest("", changed)
    return Rest(text[ends[end - 1]:].lstrip(" \t,.;:!?।؟…–—"), changed)
