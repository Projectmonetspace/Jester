"""The web page in front, seen through the browser extension: its elements join the accessibility snapshot, so
grounding, the chooser, the safety gate and verification treat them like any other element on screen.

Clicks, typing and scrolling on those elements go through the page and leave your mouse alone. What only a real
click can do (menus, file pickers, a click that did nothing the first time) uses the mouse, after the page itself
confirms the pointer is on the right element.
"""
from __future__ import annotations

import logging
import shutil
import statistics
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jester_core.datatypes import ActionResult
from jester_core.paths import data_dir
from jester_core.tools import ToolError
from jester_core.tools.browser import Link, Pending

from .a11y import Node, Snapshot

log = logging.getLogger(__name__)

ROLES = {"button", "link", "text_field", "checkbox", "radio", "switch", "tab", "menu_item", "list_item", "slider",
         "combo_box", "text", "image"}
PAGE_S = 1.2        # a page that takes longer to answer is left to accessibility
ACT_S = 4.0
REST_S = 15.0       # after two silent answers, leave the browser alone this long
PREFIX = "page:"


class Unsure(Exception):
    """The browser took the order but never said how it went."""


def shipped_extension() -> Path:
    return Path(__file__).resolve().parent / "extension"


def extension_version(folder: Path) -> str:
    import json
    try:
        return str(json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return ""


def install_extension() -> Path:
    """Keep a copy in a folder that stays put when Jester is updated; the browser loads it from there."""
    src, dst = shipped_extension(), data_dir() / "browser-extension"
    names = {p.name for p in src.iterdir() if p.is_file()}
    dst.mkdir(parents=True, exist_ok=True)
    for n in names:
        new, old = (src / n).read_bytes(), dst / n
        if not old.is_file() or old.read_bytes() != new:
            tmp = dst / (n + ".tmp")
            shutil.copyfile(src / n, tmp)
            tmp.replace(old)
    return dst


def _num(v: Any) -> float:
    f = float(v)
    if f != f or abs(f) > 1e6:
        raise ValueError("not a sane number")
    return f


def _words(s: str) -> str:
    return " ".join(s.split()).lower()[:80]


def place(page: dict[str, Any], nodes: list[Node], device_scale: bool) -> tuple[float, float, float, bool]:
    """Page coordinates → OS input coordinates: (x0, y0, scale, confirmed).

    First from the window's own numbers (which toolbars, side panels and mixed-DPI screens can upset), then, where the
    accessibility tree shows some of the same elements, corrected by where it says they are."""
    v = page["view"]
    zoom = _num(page.get("zoom") or 1) or 1.0
    dpr = _num(v["dpr"]) or 1.0
    unit = dpr / zoom if device_scale else 1.0           # window units → input coordinates
    scale = zoom * unit                                  # page (CSS) pixels → input coordinates
    side = max(0.0, (_num(v["ow"]) - _num(v["w"]) * zoom) / 2)
    side = side if side < 12 else 0.0                    # more than a border: a panel, not a border
    top = max(0.0, _num(v["oh"]) - _num(v["h"]) * zoom - side)
    x0, y0 = (_num(v["sx"]) + side) * unit, (_num(v["sy"]) + top) * unit

    ours: dict[str, list[dict[str, Any]]] = {}
    for it in page["items"]:
        if it["name"]:
            ours.setdefault(_words(it["name"]), []).append(it)
    theirs: dict[str, list[Node]] = {}
    for n in nodes:
        if n.name:
            theirs.setdefault(_words(n.name), []).append(n)
    diffs = []
    for name, its in ours.items():
        ns = theirs.get(name) or []
        if len(its) == 1 and len(ns) == 1:
            x, y, w, h = its[0]["box"]
            nx, ny, nw, nh = ns[0].bounds
            diffs.append((nx + nw / 2 - (x + w / 2) * scale, ny + nh / 2 - (y + h / 2) * scale))
    if len(diffs) >= 3:
        mx, my = statistics.median(d[0] for d in diffs), statistics.median(d[1] for d in diffs)
        near = sum(1 for dx, dy in diffs if abs(dx - mx) < 6 and abs(dy - my) < 6)
        if near >= 3 and near >= 0.6 * len(diffs):
            return mx, my, scale, True
    return x0, y0, scale, False


def _parse(raw: Any) -> dict[str, Any]:
    """The page's answer, checked: it comes from a program the web page could try to upset."""
    items = []
    for it in list(raw["items"])[:400]:
        box = [_num(v) for v in it["box"]]
        if len(box) != 4 or box[2] <= 0 or box[3] <= 0 or it.get("role") not in ROLES:
            continue
        items.append({**it, "box": box, "name": " ".join(str(it.get("name") or "").split())[:200],
                      "value": str(it.get("value") or "")[:400], "ref": str(it["ref"])[:80]})
    holes = [[_num(v) for v in h][:4] for h in list(raw.get("holes") or [])[:20]]
    return {**raw, "items": items, "holes": [h for h in holes if len(h) == 4]}


def merge(snap: Snapshot | None, raw: Any, device_scale: bool) -> tuple[Snapshot | None, dict[str, str]]:
    """The snapshot with the page's own elements in place of accessibility's inside the page. {ref: name} of them."""
    page = _parse(raw)
    if not page["items"]:
        return snap, {}
    nodes = snap.nodes if snap else []
    x0, y0, s, _sure = place(page, nodes, device_scale)

    def to_input(b: list[float]) -> tuple[float, float, float, float]:
        return x0 + b[0] * s, y0 + b[1] * s, b[2] * s, b[3] * s

    area = to_input([0, 0, _num(page["view"]["w"]), _num(page["view"]["h"])])
    holes = [to_input(h) for h in page["holes"]]     # other sites' frames and canvases: accessibility may know more

    def inside(n: Node, r: tuple[float, float, float, float]) -> bool:
        cx, cy = n.bounds[0] + n.bounds[2] / 2, n.bounds[1] + n.bounds[3] / 2
        return r[0] <= cx < r[0] + r[2] and r[1] <= cy < r[1] + r[3]

    if page.get("cut") and sum(1 for n in nodes if inside(n, area)) > len(page["items"]):
        return snap, {}                              # a huge page, not all of it listed in time: accessibility has more
    keep = [n for n in nodes if not inside(n, area) or any(inside(n, h) for h in holes)]
    names: dict[str, str] = {}
    for it in page["items"]:
        secret = bool(it.get("password"))
        names[it["ref"]] = it["name"]
        keep.append(Node(role=it["role"], bounds=to_input(it["box"]), name=it["name"],
                         value="" if secret else it["value"], enabled=it.get("enabled") is not False,
                         focused=bool(it.get("focused")), editable=bool(it.get("editable")),
                         checked=it["checked"] if isinstance(it.get("checked"), bool) else None,
                         password=secret, filled=secret and it.get("filled") is True, selected=bool(it.get("selected")), native_id=PREFIX + it["ref"],
                         options=tuple(str(o)[:40] for o in list(it.get("options") or [])[:25])))
    title = (snap.title if snap else "") or str(page.get("title") or "")[:200]
    host = urlsplit(str(page.get("url") or "")).hostname or ""
    if host and host not in title:
        title = f"{title} — {host}"                  # so a site in blocked_apps is recognised by its address too
    return Snapshot(nodes=keep, app=(snap.app if snap else "") or str(page.get("browser") or "browser")[:40],
                    title=title, ms=snap.ms if snap else 0.0), names


class PageLink:
    """What the desktop device asks the browser during a task."""

    def __init__(self, link: Link) -> None:
        self.link = link
        self.names: dict[str, str] = {}
        self._silent = 0
        self._rest_until = 0.0

    # ------------------------------------------------------------ looking

    def begin(self) -> Pending | None:
        """Ask for the page; the screenshot and the accessibility tree are read meanwhile."""
        self.names = {}
        if time.monotonic() < self._rest_until:
            return None
        return self.link.post("page", {})

    def join(self, pending: Pending | None, snap: Snapshot | None, device_scale: bool) -> Snapshot | None:
        if pending is None:
            return snap
        try:
            raw = pending.result(PAGE_S)
            self._silent = 0
        except TimeoutError:
            self._silent += 1
            if self._silent >= 2:
                self._rest_until, self._silent = time.monotonic() + REST_S, 0
            return snap
        except ToolError as e:  # another program is in front, or a page extensions can't read
            log.debug("no page: %s", e)
            self._silent = 0
            return snap
        try:
            snap, self.names = merge(snap, raw, device_scale)
        except (KeyError, TypeError, ValueError):
            log.debug("odd answer from the page", exc_info=True)
        return snap

    @property
    def active(self) -> bool:
        """The page was in the last look."""
        return bool(self.names)

    # ------------------------------------------------------------ acting

    def do(self, op: str, args: dict[str, Any]) -> dict[str, Any] | None:
        """Carry it out in the page. None: the browser is gone, nothing was done. Unsure: it may have been done."""
        p = self.link.post(op, args)
        if p is None:
            return None
        try:
            r = p.result(ACT_S)
        except TimeoutError:
            if p.sent:
                raise Unsure from None
            return None
        return r if isinstance(r, dict) else {"value": r}

    def hovered(self, ref: str) -> bool:
        """The page says the real pointer is on that element (asked twice: the move may still be on its way)."""
        args: dict[str, Any] = {"ref": ref, "name": self.names.get(ref)}
        if sys.platform == "linux":
            args["watchRelease"] = True
        for wait in (0.05, 0.12):
            time.sleep(wait)
            try:
                if (self.do("hovered", args) or {}).get("value") is True:
                    return True
            except (ToolError, Unsure):
                return False
        return False

    def wait_release(self, ref: str) -> None:
        """On X11, restoring the pointer too early can move the release off the button."""
        try:
            pending = self.link.post("hovered", {"ref": ref, "name": self.names.get(ref), "waitRelease": True})
            if pending is not None:
                pending.result(0.15)
        except (TimeoutError, ToolError):
            pass  # Navigation can remove the listener. Never replay the click.


UNSURE = ActionResult(False, "the browser didn't say whether that worked; look at the screen before trying again")


def prepare(link: Link | None) -> Path | None:
    """Before the link starts: refresh the installed extension, and have a connected older one reload itself."""
    if link is None:
        return None
    try:
        folder = install_extension()
    except OSError:
        log.warning("couldn't write the browser extension's folder", exc_info=True)
        return None
    link.want_version = extension_version(folder)
    return folder
