"""Is what was chosen on an earlier look at the screen still there? Asked before every action: a model needs seconds to
answer, and you may take minutes to approve. Rules only, no model. Kotlin has the same (Again.kt); both run
spec/fixtures/again.json."""

from __future__ import annotations

import re
from typing import Any

from ..datatypes import Element, Observation
from ..safety.gate import hit_test, target_element

ANYWHERE = {"open_app", "home", "recents", "wait", "note", "look", "done", "ask_user", "tool"}   # don't care what is in front
KEYS = {"type", "hotkey"}
MOVES = {"scroll", "swipe"}     # move what is there: a place is enough
PATCH = 8              # how far around a point the picture is compared, in pixels of a screen 320 wide
PATCH_CHANGED = 0.1    # so much of it may be different: a blinking cursor is less

WHY = {
    "gone": "it isn't there any more, or it can't be told which one it is now",
    "covered": "something else lies over it now",
    "app": "another app came to the front",
    "window": "another window came to the front",
    "keyboard": "the keyboard is somewhere else now",
    "picture": "that part of the screen looks different now",
}


def _name(e: Element) -> str:
    return " ".join((e.name or e.description or "").lower().split())


def _once(obs: Observation) -> list[tuple[Element, str]]:
    """The elements whose name stands only once on the screen, with that name."""
    names = [(e, _name(e)) for e in obs.elements]
    seen: dict[str, int] = {}
    for _, n in names:
        seen[n] = seen.get(n, 0) + 1
    return [(e, n) for e, n in names if seen[n] == 1 and any(c.isalpha() for c in n)]


def _beside(el: Element, obs: Observation, once: list[tuple[Element, str]]) -> dict[str, bool]:
    """What stands in the same row and only once on the screen: what tells one "Delete" from the next. True: plain words
    (what the row is about), False: another control."""
    x, y, w, h = el.bounds
    own = _name(el)
    out: dict[str, bool] = {}
    for e, n in once:
        if e.id == el.id or n == own:
            continue
        ew, eh = e.bounds[2:]
        if ew * eh * 4 > obs.width * obs.height or abs(e.center[1] - el.center[1]) * 2 > max(h, eh):
            continue
        out[n] = e.role in ("text", "list_item", "link") and not e.editable
    return out


def _apart(a: Element, b: Element) -> float:
    (ax, ay), (bx, by) = a.center, b.center
    return (ax - bx) ** 2 + (ay - by) ** 2


def _overlap(a: Element, b: Element) -> bool:
    ax, ay, aw, ah = a.bounds
    bx, by, bw, bh = b.bounds
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def rematch(eid: int, old: Observation, new: Observation, strict: bool = False, approved: bool = False) -> int | None:
    """Element eid of an earlier look, on the new screen: same role and label; of several, the one in the same row, else the
    nearest. `strict`: None too when it can't be told which one it is. `approved`: nor when its row is about something else."""
    el = old.element(eid)
    if el is None:
        return None
    if old is new:
        return eid
    same = [e for e in new.elements if e.role == el.role and e.label() == el.label()]
    if not same and strict and el.editable and not _name(el):         # it is only known by the text in it, which changes
        same = [e for e in new.elements if e.role == el.role and e.editable and not _name(e) and _overlap(e, el)]
    if not same:
        return None
    row = _beside(el, old, _once(old))
    once = _once(new)
    rows = {e.id: _beside(e, new, once) for e in same}
    best = min(same, key=lambda e: (-len(row.keys() & rows[e.id].keys()), _apart(e, el)))
    if not strict:
        return best.id
    before = sum(1 for e in old.elements if e.role == el.role and e.label() == el.label())
    shared = row.keys() & rows[best.id].keys()
    if row and not shared and (rows[best.id] or before > 1 or len(same) > 1):
        return None
    if not row and (before > 1 or len(same) > 1) and (before != len(same) or not _overlap(best, el)):
        return None                                                   # equal ones with nothing beside them, and they moved
    if approved and any(words and n not in rows[best.id] for n, words in row.items()):
        return None
    return best.id


def _covered(el: Element, old_el: Element, old: Observation, new: Observation) -> bool:
    """Something you can press lies over the middle of it that wasn't there before: a banner, a dialog, a menu."""
    def top(e: Element, obs: Observation) -> Element | None:
        cx, cy = e.center
        return hit_test(obs, cx / max(1, obs.width), cy / max(1, obs.height))

    over, was = top(el, new), top(old_el, old)
    if over is None or over.id == el.id or not (over.clickable or over.editable):
        return False
    return was is None or was.id == old_el.id or (was.role, _name(was)) != (over.role, _name(over))


def _looks_different(old: Observation, new: Observation, fx: float, fy: float) -> bool:
    """Compare a small part of the two pictures. Without pictures there is nothing to say."""
    if old.image is None or new.image is None:
        return False
    if old.image.size != new.image.size:
        return True
    w, h = old.image.size
    k = w / 320
    cx, cy, r = fx * w, fy * h, PATCH * k
    box = (int(max(0, cx - r)), int(max(0, cy - r)), int(min(w, cx + r)), int(min(h, cy + r)))
    if box[2] <= box[0] or box[3] <= box[1]:
        return False
    from PIL import Image, ImageChops
    size = (max(1, round((box[2] - box[0]) / k)), max(1, round((box[3] - box[1]) / k)))
    a, b = (i.crop(box).convert("L").resize(size, Image.Resampling.BOX) for i in (old.image, new.image))
    return sum(ImageChops.difference(a, b).histogram()[25:]) > PATCH_CHANGED * size[0] * size[1]


def _title(t: str) -> str:
    """A window title without what changes by itself: a count, a star for "not saved"."""
    return " ".join(re.sub(r"[\W\d_]+", " ", t.lower()).split())


def find(action: dict[str, Any], old: Observation, new: Observation, approved: bool = False
         ) -> tuple[dict[str, Any] | None, str]:
    """The action with its targets where they are on the new screen, or (None, why it must not be done).

    `approved`: you said yes to it, so what can't be told counts as changed."""
    name = action.get("action")
    if old is new or name in ANYWHERE:
        return action, ""
    if old.app and new.app and old.app != new.app:
        return None, "app"
    out = dict(action)
    for k in ("target", "from", "to"):
        t = out.get(k)
        if not isinstance(t, dict) or "describe" in t or (name in MOVES and "element" not in t):
            continue
        el = target_element(old, t)
        if "element" in t:
            if el is None:
                continue                  # it never was there: said when its place is looked up
        elif el is None or el.bounds[2] * el.bounds[3] * 4 > old.width * old.height or not (el.clickable or el.editable or _name(el)):
            if _looks_different(old, new, float(t["x"]), float(t["y"])):
                return None, "picture"
            continue
        now = new.element(rematch(el.id, old, new, True, approved) or -1)
        if now is None:
            return None, "gone"
        if name not in MOVES and _covered(now, el, old, new):
            return None, "covered"
        if "element" in t:
            out[k] = {"element": now.id}
        elif now.bounds != el.bounds:     # the same spot on it
            (x, y, w, h), (nx, ny, nw, nh) = el.bounds, now.bounds
            px, py = (float(t["x"]) * old.width - x) / max(1, w), (float(t["y"]) * old.height - y) / max(1, h)
            out[k] = {"x": round((nx + px * nw) / new.width, 4), "y": round((ny + py * nh) / new.height, 4)}
    if name in KEYS and "target" not in action:
        if approved and _title(old.window_title) != _title(new.window_title):
            return None, "window"
        had, has = old.focused(), new.focused()
        if had is not None and (has is None and approved or has is not None and not _same_box(had, has)):
            return None, "keyboard"
    return out, ""


def _same_box(a: Element, b: Element) -> bool:
    if a.role != b.role or _name(a) != _name(b):
        return False
    return bool(_name(a)) or _overlap(a, b)
