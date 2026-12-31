"""Desktop accessibility trees: AT-SPI (Linux, over D-Bus), UI Automation (Windows), AX (macOS).

Each backend returns the focused window's visible nodes in OS input coordinates. ``to_elements``
turns them into core Elements in screenshot pixels, keeps what is useful to act on or read, and
numbers them for set-of-marks.
"""
from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Protocol

from jester_core.datatypes import Element

from ..capture import ScreenMap

log = logging.getLogger(__name__)

ACTIONABLE = {"button", "link", "text_field", "checkbox", "radio", "switch", "tab", "menu_item", "list_item",
              "slider", "combo_box"}


@dataclass
class Node:
    role: str                                   # normalised spec role
    bounds: tuple[float, float, float, float]   # x, y, w, h in OS input coordinates
    name: str = ""
    value: str = ""
    description: str = ""
    enabled: bool = True
    focused: bool = False
    editable: bool = False
    checked: bool | None = None
    password: bool = False
    filled: bool = False                        # a password field with something in it, where the system tells that
    selected: bool = False
    native_id: str = ""
    shown: str | None = None                    # a terminal: the text for a model, without passwords and keys
    options: tuple[str, ...] = ()               # of a drop-down on a web page: type picks one without opening it


@dataclass
class Snapshot:
    nodes: list[Node] = field(default_factory=list)
    app: str = ""
    title: str = ""
    ms: float = 0.0


class Backend(Protocol):
    name: str

    def snapshot(self, max_nodes: int = 3000, budget_s: float = 0.8) -> Snapshot | None: ...


class NoBackend:
    name = "none"

    def snapshot(self, max_nodes: int = 3000, budget_s: float = 0.8) -> Snapshot | None:
        return None


def backend() -> Backend:
    try:
        if sys.platform.startswith("linux"):
            from .atspi import AtspiBackend
            return AtspiBackend()
        if sys.platform == "win32":
            from .uia import UiaBackend
            return UiaBackend()
        if sys.platform == "darwin":
            from .ax import AxBackend
            return AxBackend()
    except Exception as e:
        log.warning("accessibility backend unavailable: %s", e)
    return NoBackend()


def to_elements(snap: Snapshot, smap: ScreenMap, limit: int = 150) -> list[Element]:
    """Nodes on this monitor → Elements in screenshot pixels, ids 1..n in reading order."""
    W, H = smap.img_w, smap.img_h
    keep: list[tuple[int, Node, tuple[float, float, float, float]]] = []
    seen: set[tuple] = set()
    for n in snap.nodes:
        x, y, w, h = smap.rect_from_input(*n.bounds)
        x0, y0, x1, y1 = max(0.0, x), max(0.0, y), min(float(W), x + w), min(float(H), y + h)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue  # off this monitor, or too small to hit
        if x1 - x0 > W * 0.98 and y1 - y0 > H * 0.9 and n.role not in ACTIONABLE and not n.value.strip():
            continue  # window-sized containers say nothing (a terminal's text does)
        useful = n.role in ACTIONABLE or (n.role in ("text", "image") and (n.name or n.value).strip())
        if not useful:
            continue
        key = (n.role, round(x0), round(y0), round(x1), round(y1), n.name)
        if key in seen:
            continue
        seen.add(key)
        prio = 0 if n.role in ACTIONABLE else 1
        keep.append((prio, n, (x0, y0, x1 - x0, y1 - y0)))
    if len(keep) > limit:  # actionable first, then labels
        keep = sorted(keep, key=lambda k: k[0])[:limit]
    keep.sort(key=lambda k: (round(k[2][1] / 8), k[2][0]))
    out = []
    for i, (_p, n, b) in enumerate(keep, start=1):
        out.append(Element(
            id=i, role=n.role, bounds=tuple(round(v, 1) for v in b), name=n.name[:120],
            value="" if n.password else n.value[:400], description=n.description[:120], enabled=n.enabled,
            focused=n.focused, editable=n.editable, clickable=n.role in ACTIONABLE, checked=n.checked,
            password=n.password, filled=n.password and n.filled, selected=n.selected, native_id=n.native_id[:80],
            shown=n.shown, options=list(n.options)))
    return out


class Timer:
    def __init__(self, budget_s: float) -> None:
        self.t0 = time.monotonic()
        self.budget = budget_s

    @property
    def over(self) -> bool:
        return time.monotonic() - self.t0 > self.budget

    @property
    def ms(self) -> float:
        return (time.monotonic() - self.t0) * 1000
