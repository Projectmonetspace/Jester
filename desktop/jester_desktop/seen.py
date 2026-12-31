"""The controls of a screen that hasn't changed needn't be read again.

A look has two halves: the picture, and the list of buttons and texts that the program in front gives, which can take a few
hundred milliseconds. The picture is taken every time. The list from the last look is used again only when nothing speaks
against it: the picture is the same to the last pixel, the same window has the keyboard, nobody used the mouse or keyboard,
neither Jester nor you, and the list is a few seconds old at most. A program that was still drawing its window may have given a
list that was not complete, so a list counts only once it stayed the same, or was read when the picture had stood still for a
while. Anything unclear means: read it again.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Hashable
from typing import Any

from .a11y import Snapshot
from .capture import Frame

OLDEST_S = 8.0      # an older list is read again, whatever the picture says
STILL_S = 1.5       # the picture was the same for this long before the list was read: the program had finished drawing


def same_picture(a: Frame, b: Frame) -> bool:
    from PIL import ImageChops
    if a.map != b.map or a.image.size != b.image.size or a.image.mode != b.image.mode:
        return False
    return ImageChops.difference(a.image, b.image).getbbox() is None


def _what(snap: Snapshot) -> Hashable:
    return snap.app, snap.title, tuple((n.role, n.bounds, n.name, n.value, n.focused, n.enabled) for n in snap.nodes)


class Seen:
    """front: which window has the keyboard; None if that can't be told, and then nothing is used again."""

    def __init__(self, front: Callable[[], Any], used_at: Callable[[], float], clock: Callable[[], float] = time.monotonic) -> None:
        self.front, self.used_at, self.clock = front, used_at, clock
        self.again = 0                    # how often a list was used again, for the timings
        self.clear()

    def clear(self) -> None:
        """Jester did something, or the task is over."""
        self._frame: Frame | None = None
        self._snap: Snapshot | None = None
        self._front: Any = None
        self._read_at = self._since = 0.0
        self._settled = False

    def ready(self) -> bool:
        """Is it worth waiting for the picture before the list is read?"""
        return self._snap is not None and self._settled and self.clock() - self._read_at < OLDEST_S and self.used_at() < self._read_at

    def get(self, frame: Frame) -> Snapshot | None:
        """The list that belongs to this picture, or None: read it."""
        if not self.ready() or self._frame is None or not same_picture(self._frame, frame):
            return None
        front = self.front()
        if front is None or front != self._front:
            return None
        self.again += 1
        return self._snap

    def keep(self, frame: Frame, snap: Snapshot | None, started: float) -> None:
        """The list that was read now, from `started` on."""
        front = self.front() if snap is not None and snap.nodes else None
        if snap is None or front is None:
            self.clear()
            return
        still = self._frame is not None and front == self._front and self.used_at() < self._since and same_picture(self._frame, frame)
        if not still:
            self._since = started
        self._settled = still and (started - self._since >= STILL_S or (self._snap is not None and _what(self._snap) == _what(snap)))
        self._frame, self._snap, self._front, self._read_at = frame, snap, front, started
