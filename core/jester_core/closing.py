"""Closing tabs and windows: no more of them than you asked for.

After one is closed, the next comes to the front and looks just like the one to close. A model then closes that too, and the
next, until the browser is gone. So Jester counts for itself. The words are in spec/closing.json; the loop asks or refuses.
"""
from __future__ import annotations

import re
from functools import cache
from typing import Any

from . import spec
from .datatypes import Element, Observation
from .safety.gate import _combo, _has_phrase, _key, _norm, says_nothing, target_element

MANY = -1       # as many as there are


@cache
def _rules() -> dict[str, Any]:
    r = dict(spec.load_json("closing.json"))
    for k in ("one", "many", "not_after"):
        r[k] = {_norm(w) for w in r[k]}
    for k in ("numbers", "number_before_noun"):
        r[k] = {_norm(w): n for w, n in r[k].items()}
    r["keys"] = {kind: [set(map(_key, combo)) for combo in combos] for kind, combos in r["keys"].items()}
    r["split"] = re.compile(r["split"], re.I)
    return r


def _is_close(label: str) -> bool:
    r, text = _rules(), _norm(label)
    return label.strip().lower() in r["signs"] or any(text == b or text.startswith(b + " ") for b in map(_norm, r["buttons"]))


def _in_title_bar(el: Element, obs: Observation) -> bool:
    """It stands in a row with Minimise and Maximise."""
    (x, y), r = el.center, _rules()
    return any(e.role == el.role and _norm(e.label()) in set(map(_norm, r["beside"])) and abs(e.center[1] - y) < 12
               and abs(e.center[0] - x) < 6 * max(el.bounds[2], 24) for e in obs.elements)


def what(action: dict[str, Any], obs: Observation) -> str:
    """"tab" or "window" when this step closes one, else "". A dialog or a cookie notice is neither."""
    r, name = _rules(), action["action"]
    if name == "hotkey":
        return next((kind for kind, combos in r["keys"].items() if _combo(action) in combos), "")
    if name not in ("click", "tap") or not action.get("target") or "describe" in action["target"] or action.get("button") == "right":
        return ""
    el = target_element(obs, action["target"])
    if el is None and "x" not in action["target"]:      # it isn't there any more: the step fails by itself
        return ""
    x, y = el.center if el is not None else (action["target"]["x"] * obs.width, action["target"]["y"] * obs.height)
    on_tab = any(e.role == "tab" and e is not el and e.bounds[0] <= x <= e.bounds[0] + e.bounds[2]
                 and e.bounds[1] <= y <= e.bounds[1] + e.bounds[3] for e in obs.elements)
    if action.get("button") == "middle":
        return "tab" if on_tab or el is not None and el.role == "tab" else ""
    label = el.label() if el is not None else ""
    said = f"{action.get('reason') or ''} {action.get('described') or ''}"
    unread = says_nothing(label) or el is not None and el.role == "tab" and "described" in action      # the x on a tab, found in the picture
    if unread:
        if not _has_phrase(said, r["doing"]):
            return ""
    elif el is None or el.role in r["not_roles"] or not _is_close(label):
        return ""
    if on_tab or _has_phrase(f"{'' if unread else label} {said}", r["tab"]):
        return "tab"
    if _has_phrase(said if unread else label, r["window"]) or el is not None and _in_title_bar(el, obs):
        return "window"
    return ""


def asked(words: str) -> int:
    """How many tabs or windows your words tell Jester to close: 0 when they don't speak of it, MANY for "all" and "the tabs"."""
    r, total = _rules(), 0
    for clause in r["split"].split(words or ""):
        if not _has_phrase(clause, r["orders"]) or _has_phrase(clause, r["not"]):
            continue
        t = _norm(clause).split()
        first = next((i for i, w in enumerate(t) if w in r["one"]), len(t))
        n = 1
        for i, w in enumerate(t[:first]):
            if w.isascii() and w.isdigit() and 2 <= int(w) <= 99:
                n = int(w)
            elif w in r["numbers"]:
                n = r["numbers"][w]
            elif w in r["number_before_noun"] and i + 1 < len(t) and t[i + 1] in r["one"] | r["many"]:
                n = r["number_before_noun"][w]
            else:
                continue
            break
        else:
            if any(w in r["many"] and not (i and t[i - 1] in r["not_after"]) for i, w in enumerate(t[:first])):
                return MANY
        total += n
    return total
