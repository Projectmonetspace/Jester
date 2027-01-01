"""Screen capture with mss, and the mapping between screenshot pixels and OS input coordinates.

The screenshot is always in physical pixels (what the model sees, before core downscales it).
mss reports each monitor in the coordinate space the OS uses for input: points on macOS,
physical pixels on Windows (Jester and Qt are per-monitor DPI aware) and pixels on X11.
So one ratio per axis maps a screenshot pixel to an input coordinate on every OS.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

from PIL import Image


@dataclass(frozen=True)
class Monitor:
    index: int          # mss index (1 = first real monitor)
    left: int
    top: int
    width: int
    height: int

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x < self.left + self.width and self.top <= y < self.top + self.height


@dataclass(frozen=True)
class ScreenMap:
    """Screenshot pixels ↔ OS input coordinates for one monitor."""
    monitor: Monitor
    img_w: int
    img_h: int

    @property
    def sx(self) -> float:
        return self.img_w / self.monitor.width

    @property
    def sy(self) -> float:
        return self.img_h / self.monitor.height

    def to_input(self, x: float, y: float) -> tuple[float, float]:
        x = min(max(x, 0), self.img_w - 1)
        y = min(max(y, 0), self.img_h - 1)
        return self.monitor.left + x / self.sx, self.monitor.top + y / self.sy

    def from_input(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.monitor.left) * self.sx, (y - self.monitor.top) * self.sy

    def rect_from_input(self, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        ix, iy = self.from_input(x, y)
        return ix, iy, w * self.sx, h * self.sy


@dataclass
class Frame:
    image: Image.Image
    map: ScreenMap
    timestamp: float


def list_monitors(sct: Any) -> list[Monitor]:
    return [Monitor(i, m["left"], m["top"], m["width"], m["height"])
            for i, m in enumerate(sct.monitors) if i > 0]


def pointer_position() -> tuple[float, float] | None:
    try:
        from pynput.mouse import Controller
        return tuple(Controller().position)  # type: ignore[return-value]
    except Exception:
        return None


def new_mss() -> Any:
    """mss ≥ 10.1 renamed the factory to MSS; keep working on both."""
    import mss
    return (getattr(mss, "MSS", None) or mss.mss)()


def mask_rects(img: Image.Image, rects: list[tuple[float, float, float, float]]) -> Image.Image:
    """Paint over regions (Jester's own HUD where the OS can't hide it) with the colour around them."""
    if not rects:
        return img
    from PIL import ImageDraw
    out = img.copy()
    draw = ImageDraw.Draw(out)
    W, H = out.size
    for x, y, w, h in rects:
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(W, int(x + w)), min(H, int(y + h))
        if x1 <= x0 or y1 <= y0:
            continue
        # Sample only the 4 px strips around the rect, never the rect itself.
        strips = [(x0, max(0, y0 - 4), x1, y0), (x0, y1, x1, min(H, y1 + 4)),
                  (max(0, x0 - 4), y0, x0, y1), (x1, y0, min(W, x1 + 4), y1)]
        px: list[tuple[int, ...]] = []
        for box in strips:
            if box[2] > box[0] and box[3] > box[1]:
                raw = img.crop(box).convert("RGB").tobytes()
                px.extend(tuple(raw[i:i + 3]) for i in range(0, len(raw), 3))
        if px:
            fill = tuple(sorted(p[c] for p in px)[len(px) // 2] for c in range(3))
        else:
            fill = (0, 0, 0)
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=fill)
    return out


class _Grabber:
    """mss for one thread. It closes what it holds when the thread ends: on Windows that is a picture of the whole screen, and mss doesn't
    close itself. Every task and every look has a thread of its own."""

    def __init__(self) -> None:
        self.sct = new_mss()

    def __del__(self) -> None:
        try:
            self.sct.close()
        except Exception:  # noqa: BLE001 - there may be no screen any more, or it never opened
            pass


class Capturer:
    """Grabs one monitor. 'active' picks the monitor under the pointer when a task starts and keeps it."""

    def __init__(self, monitor: str | int = "active") -> None:
        self.choice = monitor
        self._local = threading.local()
        self._locked: Monitor | None = None

    def _sct(self) -> Any:
        mine = getattr(self._local, "grabber", None)
        if mine is None:  # mss handles are per thread
            mine = self._local.grabber = _Grabber()
        return mine.sct

    def monitors(self) -> list[Monitor]:
        return list_monitors(self._sct())

    def pick(self) -> Monitor:
        mons = self.monitors()
        if not mons:
            raise RuntimeError("no monitor found")
        if isinstance(self.choice, int) or (isinstance(self.choice, str) and self.choice.isdigit()):
            i = int(self.choice)
            return next((m for m in mons if m.index == i), mons[0])
        pos = pointer_position()
        if pos:
            for m in mons:
                if m.contains(*pos):
                    return m
        return mons[0]

    def lock(self) -> Monitor:
        """Fix the monitor for the rest of the task."""
        self._locked = self.pick()
        return self._locked

    def unlock(self) -> None:
        self._locked = None

    @property
    def monitor(self) -> Monitor:
        return self._locked or self.pick()

    def grab(self) -> Frame:
        mon = self.monitor
        shot = self._sct().grab({"left": mon.left, "top": mon.top, "width": mon.width, "height": mon.height})
        img = Image.frombytes("RGB", shot.size, shot.raw, "raw", "BGRX")         # shot.rgb would copy the whole screen once more
        return Frame(img, ScreenMap(mon, img.width, img.height), time.time())
