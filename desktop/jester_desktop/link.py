"""ScreenLink: the thread-safe bridge between the agent thread (device) and the GUI thread (HUD).

- The device publishes which monitor it captures; the HUD moves there and maps screenshot
  pixels to its overlay.
- The HUD publishes where it takes clicks (OS input coordinates); the device asks it to move
  aside when a target is under the pill.
- Where the OS can't exclude the HUD from capture (Linux), the device asks the HUD to vanish for
  the instant of the screenshot (falls back to painting over its rectangle).
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any

from .capture import ScreenMap

Rect = tuple[float, float, float, float]


class ScreenLink:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.map: ScreenMap | None = None
        self.hud_rects: list[Rect] = []          # OS input coords, where the HUD takes clicks
        self.paint_rects: list[Rect] = []        # OS input coords, everything the HUD draws (for masking)
        # set by the GUI side
        self.on_map: Callable[[ScreenMap], None] = lambda smap: None
        # on_dodge(to_bottom, done): move the HUD to the top or bottom edge, publish its rects, then set done
        self.on_dodge: Callable[[bool, threading.Event], None] = lambda bottom, ev: ev.set()
        # on_pass_through(on, done): let clicks go through the HUD (hide its pill) or take them again
        self.on_pass_through: Callable[[bool, threading.Event], None] | None = None
        self._through = False
        self._out = threading.local()                # .of_picture: this thread has taken the HUD off the screen
        self.on_capture_hide: Callable[[bool, threading.Event], None] | None = None

    # ---------------------------------------------------------------- device side

    def publish_map(self, smap: ScreenMap) -> None:
        with self._lock:
            changed = self.map is None or self.map.monitor != smap.monitor or \
                (self.map.img_w, self.map.img_h) != (smap.img_w, smap.img_h)
            self.map = smap
        if changed:
            self.on_map(smap)

    def blocks(self, x: float, y: float, pad: float = 6) -> bool:
        with self._lock:
            return any(rx - pad <= x <= rx + rw + pad and ry - pad <= y <= ry + rh + pad
                       for rx, ry, rw, rh in self.hud_rects)

    def clear_of(self, x: float, y: float, timeout_s: float = 0.6) -> None:
        """Make sure a click at (x, y) reaches the app under the HUD, not the HUD.

        Moves the pill to the edge away from the point and waits until it has moved. If it still covers the point
        (a big reply, a small screen), clicks pass through it until release(). Blocks the calling (agent) thread."""
        if not self.blocks(x, y):
            return
        with self._lock:
            smap = self.map
        bottom = True
        if smap is not None:
            mon = smap.monitor
            bottom = y < mon.top + mon.height / 2
        done = threading.Event()
        self.on_dodge(bottom, done)
        done.wait(timeout_s)
        if not self.blocks(x, y) or self.on_pass_through is None:
            return
        done = threading.Event()
        self.on_pass_through(True, done)
        self._through = True
        done.wait(timeout_s)

    def release(self) -> None:
        """After the click: the HUD takes clicks again (Stop, Approve)."""
        if self._through and self.on_pass_through is not None:
            self._through = False
            self.on_pass_through(False, threading.Event())

    def dodge(self) -> None:
        """Older callers: move the HUD to the other edge without waiting."""
        self.on_dodge(True, threading.Event())

    @contextmanager
    def hidden_for_capture(self, timeout_s: float = 0.15) -> Any:
        """Yields True if the HUD is out of the picture, False if the caller must mask it."""
        if getattr(self._out, "of_picture", False):          # a look within a look: it is gone already
            yield True
            return
        hide = self.on_capture_hide
        if hide is None:
            yield False
            return
        ev = threading.Event()
        hide(True, ev)
        ok = ev.wait(timeout_s)
        self._out.of_picture = ok
        try:
            yield ok
        finally:
            self._out.of_picture = False
            hide(False, threading.Event())

    def mask_rects_px(self, smap: ScreenMap) -> list[Rect]:
        with self._lock:
            rects = list(self.paint_rects)
        return [smap.rect_from_input(*r) for r in rects]

    # ---------------------------------------------------------------- HUD side

    def set_hud_rects(self, clicks: list[Rect], paint: list[Rect]) -> None:
        with self._lock:
            self.hud_rects = clicks
            self.paint_rects = paint
