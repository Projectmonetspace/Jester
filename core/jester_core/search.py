"""A search without a model: "open Chrome and search about X", "open Play Store and search X". Shared rules: spec/search.json,
fixtures/search.json.

Only what is clear: "search for my photos", "search for cats on YouTube" or "search for cats and open the first one" is for the
model. So is "search for cats" by itself, which may mean the page you are on. What you search goes into the browser's own address
bar, or into the search field of the one app you named, and only while that app is in front and shows it."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Sequence
from typing import Any, NamedTuple

from . import apps, clauses, fastpath, spec
from .datatypes import Element, Observation

_S = spec.load_json("search.json")
_OPEN, _WEB, _SEARCH = ([re.compile(p, re.I) for p in _S[k]] for k in ("open_and", "web", "search"))
_MORE, _BAR, _IS, _NOT = (re.compile(_S[k], re.I) for k in ("more_than_a_search", "address_bar", "is_search", "not_search"))
_BROWSERS = set(_S["browsers"])
APP_WAIT_S, FIELD_WAIT_S = float(_S["app_wait_s"]), float(_S["field_wait_s"])


class Search(NamedTuple):
    app: str          # the app to open first; "" if you named none
    query: str
    inside: str = ""  # the app whose own search it is; "": the web, in a browser


def is_browser(name: str) -> bool:
    return not _BROWSERS.isdisjoint(apps.words(name))


def _first(patterns: Sequence[re.Pattern[str]], text: str) -> re.Match[str] | None:
    return next((m for p in patterns if (m := p.match(text))), None)


def match(command: str, opened: str = "", have: Sequence[str] = ()) -> Search | None:
    """opened: the app that was just opened for the first part of what you said. have: the installed apps, where they are known."""
    c = " ".join(unicodedata.normalize("NFC", command).split()).rstrip(".!?।")
    app = inside = ""
    if m := _first(_OPEN, c):
        app, c = fastpath.HI_APPS.get(m[1], m[1]), m[2]
        if not _BROWSERS.issuperset(apps.bare(app)):
            if is_browser(app) or (i := clauses.whole(apps.words(app), have)) is None:     # "the Chrome settings"; no app you have
                return None
            app = inside = have[i]
    elif opened and not is_browser(opened):
        inside = opened
    if inside:
        m = None if _first(_WEB, c) else _first(_SEARCH, c)
    else:
        m = _first((*_WEB, *(_SEARCH if app or is_browser(opened) else ())), c)
    if m is None or len(m[1]) > _S["longest"] or _MORE.search(m[1]):
        return None
    return Search(app, m[1], inside)


def in_front(w: Search, obs: Observation, name: str | None = None) -> bool:
    """name: what the app in front is called, if the device knows."""
    if not w.inside:
        if not is_browser(obs.app):
            return False
        # Another browser may still be in front while the named one starts.
        wanted = _BROWSERS.intersection(apps.words(w.app)) - {"browser"}
        visible = set(apps.words(obs.app))
        if wanted.intersection({"edge", "msedge", "emmx"}):
            wanted.update(("edge", "msedge", "emmx"))
        return not wanted or not wanted.isdisjoint(visible)
    if name is not None:
        return apps.words(name) == apps.words(w.inside)
    return set(apps.bare(w.inside)) <= set(apps.words(f"{obs.app} {obs.window_title}"))


def _is_search(e: Element) -> bool:
    texts = [t for t in (e.name, e.description, e.native_id.rsplit("/", 1)[-1]) if t]
    return (len(e.label()) <= _S["longest_name"] and any(_IS.search(t) for t in texts) and not any(_NOT.search(t) for t in texts))


def summary(w: Search) -> str:
    return f"Searched {w.inside or 'the web'} for “{w.query}”"


def look(w: Search, obs: Observation, tapped: Collection[str] = ()) -> list[dict[str, Any]] | None:
    """What to do on this screen, with the right app in front: type into its search (and done), or one press on the way there.
    None: there is nothing to search with, yet. tapped: what was pressed already."""
    def found(e: Element) -> bool:
        if not e.enabled or e.password:
            return False
        return _is_search(e) if w.inside else _BAR.search(f"{e.name} {e.description}") is not None

    touch = obs.platform == "android"
    fields = [e for e in obs.elements if e.editable and found(e)]
    if field := next((e for e in fields if e.focused), None) or next(iter(fields), None):
        if touch and not field.focused and field.native_id.rsplit("/", 1)[-1] not in _S["types_at_once"] and field.label() not in tapped:
            return [_press(field, touch)]        # a box that only looks like the field: the real one comes with the keyboard
        return [{"action": "type", "target": {"element": field.id}, "text": w.query, "clear": True, "submit": True,
                 "reason": f"Searching {w.inside or 'the web'}"[:60]},
                {"action": "done", "summary": summary(w), "success": True}]
    if len(tapped) >= _S["most_taps"] or not (w.inside or touch):
        return None
    ways = [e for e in obs.elements if e.clickable and not e.editable and found(e) and e.label() not in tapped]
    return [_press(max(ways, key=lambda e: len(e.label())), touch)] if ways else None      # "Search apps & games", not the tab "Search"


def _press(e: Element, touch: bool) -> dict[str, Any]:
    return {"action": "tap" if touch else "click", "target": {"element": e.id}, "reason": f"Press {e.label() or 'Search'}"[:60]}
