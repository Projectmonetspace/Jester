"""Watch the phone's physical input while a task runs: a touch pauses the agent, Volume-down twice stops it.

`adb shell getevent -l` streams kernel input events. The agent's own taps (`input tap`) are injected above
the kernel, so they never show up here: every touch this sees is a person's finger.
"""
from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from typing import Any

log = logging.getLogger("jester.android")

STOP_WINDOW_S = 1.0  # Volume-down twice within this stops the task, as on the phone app


def parse(line: str) -> str | None:
    """One `getevent -l` line -> "touch", "voldown" or None.

    "/dev/input/event2: EV_KEY       BTN_TOUCH            DOWN"
    "/dev/input/event2: EV_ABS       ABS_MT_TRACKING_ID   00000005"   (ffffffff = finger lifted)
    "/dev/input/event0: EV_KEY       KEY_VOLUMEDOWN       DOWN"
    """
    parts = line.split()
    if len(parts) < 3:
        return None
    if parts[0].endswith(":"):
        parts = parts[1:]
    if len(parts) < 3:
        return None
    kind, code, value = parts[0], parts[1], parts[2].lower()
    if kind == "EV_KEY":
        if code == "BTN_TOUCH" and value == "down":
            return "touch"
        if code == "KEY_VOLUMEDOWN" and value == "down":
            return "voldown"
    elif kind == "EV_ABS" and code == "ABS_MT_TRACKING_ID" and value != "ffffffff":
        return "touch"
    return None


class Watcher:
    """Turns phone input into control calls. `busy()` is true while the terminal is waiting on the person
    (an approval, a handoff, a question): touches then are theirs to make, so they don't pause anything."""

    def __init__(self, control: Any, busy: Callable[[], bool] = lambda: False,
                 clock: Callable[[], float] = time.monotonic):
        self.control = control
        self.busy = busy
        self.clock = clock
        self._last_vol = -10.0
        self._last_touch = -10.0

    def feed(self, line: str) -> str | None:
        """Handle one line; returns what it did ("paused", "stopped") or None."""
        ev = parse(line)
        now = self.clock()
        if ev == "voldown":
            if now - self._last_vol <= STOP_WINDOW_S:
                self._last_vol = -10.0
                self.control.stop()
                return "stopped"
            self._last_vol = now
        elif ev == "touch":
            # One finger sends several touch lines (BTN_TOUCH and a tracking id): act on the first.
            first = now - self._last_touch > 0.3
            self._last_touch = now
            if first and not self.busy() and not self.control.paused and not self.control.stopped:
                self.control.user_activity()
                return "paused"
        return None

    def run(self, lines: Iterable[str]) -> None:
        for line in lines:
            if self.control.stopped:
                return
            self.feed(line)


class PhoneWatch:
    """Runs a Watcher over a live `adb shell getevent -l` stream in a background thread."""

    def __init__(self, adb: Any, control: Any, busy: Callable[[], bool]):
        self.adb = adb
        self.watcher = Watcher(control, busy)
        self.proc: subprocess.Popen[str] | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> bool:
        try:
            self.proc = self.adb.popen("getevent", "-l")
        except OSError as e:
            log.warning("can't watch the phone's touchscreen: %s", e)
            return False
        time.sleep(0.5)
        if self.proc.poll() is not None:  # getevent refused (a locked-down build): no touch takeover
            log.warning("getevent exited at once; touch takeover and Volume-down stop are off")
            return False
        self.thread = threading.Thread(target=self._pump, name="getevent", daemon=True)
        self.thread.start()
        return True

    def _pump(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        try:
            self.watcher.run(self.proc.stdout)
        except (OSError, ValueError):  # the stream closed under us at shutdown
            pass

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
