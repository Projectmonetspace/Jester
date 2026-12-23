"""A web search without a model: "open Chrome and search about X". Shared rules: spec/search.json, fixtures/search.json.

Only what is clear: "search for my photos", "search for cats on YouTube" or "search for cats and open the first one" is for the
model. So is "search for cats" by itself, which may mean the page you are on. What you search goes into the browser's own address
bar: it is used only when a browser is in front and shows one."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, NamedTuple

from . import apps, fastpath, spec
from .datatypes import Observation

_S = spec.load_json("search.json")
_OPEN, _WEB, _SEARCH = ([re.compile(p, re.I) for p in _S[k]] for k in ("open_and", "web", "search"))
_MORE, _BAR = re.compile(_S["more_than_a_search"], re.I), re.compile(_S["address_bar"], re.I)
_BROWSERS = set(_S["browsers"])


class Search(NamedTuple):
    app: str          # the browser to open first; "" if you named none
    query: str


def is_browser(name: str) -> bool:
    return not _BROWSERS.isdisjoint(apps.words(name))


def match(command: str, opened: str = "") -> Search | None:
    """opened: the app that was just opened for the first part of what you said."""
    c = " ".join(unicodedata.normalize("NFC", command).split()).rstrip(".!?।")
    app = ""
    if m := next((m for p in _OPEN if (m := p.match(c))), None):
        app, c = fastpath.HI_APPS.get(m[1], m[1]), m[2]
        if not _BROWSERS.issuperset(apps.bare(app)):        # not "the Chrome settings"
            return None
    known = bool(app) or is_browser(opened)
    m = next((m for p in (*_WEB, *(_SEARCH if known else ())) if (m := p.match(c))), None)
    if m is None or len(m[1]) > _S["longest"] or _MORE.search(m[1]):
        return None
    return Search(app, m[1])


def batch(query: str, obs: Observation) -> list[dict[str, Any]] | None:
    """None: no browser is in front, or its address bar can't be seen."""
    if not is_browser(obs.app):
        return None
    bar = next((e for e in obs.elements if e.editable and e.enabled and _BAR.search(f"{e.name} {e.description}")), None)
    if bar is None:
        return None
    return [{"action": "type", "target": {"element": bar.id}, "text": query, "clear": True, "submit": True, "reason": "Searching the web"},
            {"action": "done", "summary": f"Searched the web for “{query}”", "success": True}]
