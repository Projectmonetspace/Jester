"""Mouse and keyboard output (pynput), and the record of what Jester itself injected, so the
guard can tell your input from Jester's."""
from __future__ import annotations

import math
import re
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

MAC = sys.platform == "darwin"
LINE_BREAK = re.compile(r"\r\n|[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]")
SAME_KEY_S = 0.012

_NAMED = {
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "opt": "alt", "altgr": "alt_gr",
    "shift": "shift", "cmd": "cmd", "command": "cmd", "win": "cmd", "windows": "cmd", "super": "cmd",
    "meta": "cmd", "enter": "enter", "return": "enter", "esc": "esc", "escape": "esc", "tab": "tab",
    "space": "space", "backspace": "backspace", "delete": "delete", "del": "delete", "up": "up",
    "down": "down", "left": "left", "right": "right", "home": "home", "end": "end", "pageup": "page_up",
    "page_up": "page_up", "pgup": "page_up", "pagedown": "page_down", "page_down": "page_down",
    "pgdn": "page_down", "capslock": "caps_lock", "caps_lock": "caps_lock", "insert": "insert",
    "menu": "menu", "printscreen": "print_screen", "print_screen": "print_screen",
    "volumeup": "media_volume_up", "volumedown": "media_volume_down", "nexttrack": "media_next", "previoustrack": "media_previous",
}
_VOLUME, VOLUME_PRESSES = {"volumeup", "volumedown"}, 3      # one press is 2% on Windows: you would hardly hear it
_MODIFIERS = {"ctrl", "alt", "alt_gr", "shift", "cmd"}


def key_for(name: str) -> Any:
    """'ctrl' → Key.ctrl, 'mod' → cmd on macOS else ctrl, 'f5' → Key.f5, 'a' → 'a'."""
    from pynput.keyboard import Key, KeyCode
    n = name.strip().lower()
    if n in ("mod", "primary", "cmdorctrl"):
        n = "cmd" if MAC else "ctrl"
    if n in _NAMED:
        if (key := getattr(Key, _NAMED[n], None)) is None:
            raise ValueError(f"this computer has no {n} key")       # Insert on a Mac
        return key
    if n.startswith("f") and n[1:].isdigit() and 1 <= int(n[1:]) <= 20:
        return getattr(Key, n)
    if len(name) == 1:
        return KeyCode.from_char(name.lower() if name.isalpha() else name)
    raise ValueError(f"unknown key: {name!r}")


def is_modifier(name: str) -> bool:
    n = name.strip().lower()
    return n in ("mod", "primary", "cmdorctrl") or _NAMED.get(n) in _MODIFIERS


SENT_S = 3.0


def key_code(key: Any) -> Any:
    """One number per key, however pynput spells it."""
    key = getattr(key, "value", key)
    char = getattr(key, "char", None)
    code = ord(char.lower()) if char and len(char) == 1 else getattr(key, "vk", None)
    return 0xFF09 if code == 0xFE20 else code  # X11 hears Shift+Tab as a key of its own


@dataclass
class InjectionLog:
    """What Jester injected recently (thread-safe enough for the guard's heuristics)."""
    last_pos: tuple[float, float] | None = None
    busy_until: float = 0.0
    keys_down: set[Any] = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)
    user_at: float = 0.0  # when you last moved, clicked, scrolled or typed (monotonic seconds)
    key_at: float = 0.0   # the same, keyboard only
    sent: list[tuple[Any, float]] = field(default_factory=list)  # what Jester sent and has not yet heard back, and when
    trail: deque[tuple[tuple[float, float], float]] = field(default_factory=lambda: deque(maxlen=80))  # where it put the pointer, and when

    def expect(self, *what: Any) -> None:
        """Jester is about to send this: a key's code, or a click's (x, y). On a slow computer the listener hears it long
        after `busy` is over."""
        now = time.monotonic()
        with self.lock:
            self.sent = [s for s in self.sent if now - s[1] < SENT_S] + [(w, now) for w in what]

    def claim(self, what: Any, within: float = 0.0) -> bool:
        """The listener heard this: was it Jester's? Each thing sent is claimed once, so yours after it still counts."""
        now = time.monotonic()
        with self.lock:
            for i, (w, t) in enumerate(self.sent):
                if now - t < SENT_S and isinstance(w, tuple) == isinstance(what, tuple) and (
                        math.hypot(w[0] - what[0], w[1] - what[1]) <= within if isinstance(w, tuple) else w == what):
                    del self.sent[i]
                    return True
        return False

    def user_input(self, key: bool = False) -> None:
        self.user_at = time.monotonic()
        if key:
            self.key_at = self.user_at

    def user_idle_s(self, keys_only: bool = False) -> float:
        return time.monotonic() - (self.key_at if keys_only else self.user_at)

    def mark(self, pos: tuple[float, float] | None = None, hold_s: float = 0.25) -> None:
        with self.lock:
            if pos is not None:
                self.last_pos = pos
                self.trail.append((pos, time.monotonic()))
            self.busy_until = max(self.busy_until, time.monotonic() + hold_s)

    def put_there(self, x: float, y: float) -> bool:
        """Jester itself just put the pointer here. For moves the listener hears long after `busy` is over."""
        now = time.monotonic()
        with self.lock:
            return any(now - t < SENT_S and abs(p[0] - x) <= 1 and abs(p[1] - y) <= 1 for p, t in self.trail)

    def busy(self) -> bool:
        return time.monotonic() < self.busy_until


class InputDriver:
    GLIDE_STEPS = 6
    GLIDE_S = 0.06
    HOLD_S = 0.03       # a program that is busy misses a button pressed and let go in the same moment: up to one click in four was lost

    still_full: Callable[[], bool] = staticmethod(lambda: False)     # does the box show text after it was cleared?
    cancelled: Callable[[], bool] = staticmethod(lambda: False)      # checked while a long text is typed

    def __init__(self, log: InjectionLog | None = None) -> None:
        from pynput import keyboard, mouse
        self.log = log or InjectionLog()
        self.mouse = mouse.Controller()
        self.kb = keyboard.Controller()
        self._buttons = {"left": mouse.Button.left, "right": mouse.Button.right, "middle": mouse.Button.middle}
        self._held_buttons: set[Any] = set()

    # ---------------------------------------------------------------- mouse

    def move(self, x: float, y: float, glide: bool = True) -> None:
        sx, sy = self.mouse.position
        steps = self.GLIDE_STEPS if glide else 1
        for i in range(1, steps + 1):
            t = i / steps
            p = (round(sx + (x - sx) * t), round(sy + (y - sy) * t))
            self.log.mark(p)
            self.mouse.position = p
            if steps > 1:
                time.sleep(self.GLIDE_S / steps)
        self.log.mark((round(x), round(y)))

    def click(self, x: float, y: float, button: str = "left", count: int = 1, *, verified: bool = False) -> None:
        if verified:
            # The browser just confirmed the pointer is over this element.
            # A second glide would drag it back if the user moved in the meantime.
            if self.position() != (round(x), round(y)):
                self.log.user_input()
                raise ValueError("the pointer moved after verification; look again")
            if self.cancelled():
                raise ValueError("cancelled before the click")
        else:
            self.move(x, y)
        self.log.mark(hold_s=0.3)
        n = max(1, min(3, int(count)))
        self._announce(x, y, 2 * n)  # each press and release
        b = self._buttons.get(button, self._buttons["left"])
        with self.mouse:                    # on a Mac this is what makes two clicks a double click
            for i in range(n):
                if i:
                    time.sleep(self.HOLD_S)
                self._held_buttons.add(b)
                self.mouse.press(b)
                try:
                    time.sleep(self.HOLD_S)
                finally:
                    self.mouse.release(b)
                    self._held_buttons.discard(b)

    def _announce(self, x: float, y: float, n: int = 1) -> None:
        if sys.platform.startswith("linux"):
            self.log.expect(*[(float(round(x)), float(round(y)))] * n)

    def drag(self, x1: float, y1: float, x2: float, y2: float, button: str = "left") -> None:
        b = self._buttons.get(button, self._buttons["left"])
        self.move(x1, y1)
        self.log.mark(hold_s=1.0)
        self._announce(x1, y1)
        self.mouse.press(b)
        self._held_buttons.add(b)
        try:
            steps = 14
            for i in range(1, steps + 1):
                t = i / steps
                p = (round(x1 + (x2 - x1) * t), round(y1 + (y2 - y1) * t))
                self.log.mark(p, hold_s=0.4)
                self.mouse.position = p
                time.sleep(0.018)
        finally:
            self._announce(x2, y2)
            self.mouse.release(b)
            self._held_buttons.discard(b)
            self.log.mark(hold_s=0.3)

    def scroll(self, direction: str, amount: int = 3, at: tuple[float, float] | None = None) -> None:
        if at is not None:
            self.move(*at)
        n = max(1, min(20, int(amount or 3)))
        dx, dy = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}.get(direction, (0, -1))
        for _ in range(n):
            self.log.mark(hold_s=0.3)
            self.mouse.scroll(dx, dy)
            time.sleep(0.012)

    # ---------------------------------------------------------------- keyboard

    def hotkey(self, keys: list[str]) -> None:
        if not keys:
            return
        times = VOLUME_PRESSES if keys[-1].strip().lower() in _VOLUME else 1
        mods = [key_for(k) for k in keys[:-1]]
        last = key_for(keys[-1])
        if getattr(last, "char", None):  # a real key press here too (see _type)
            keysym, shift = ((self._x11_keys() if sys.platform.startswith("linux") else None) or {}).get(last.char, (0, True))
            if not shift:
                from pynput.keyboard import KeyCode
                last = KeyCode.from_vk(keysym)
        self.log.mark(hold_s=0.4)
        if sys.platform.startswith("linux"):  # elsewhere the system says which keys were sent
            self.log.expect(*map(key_code, (*mods, *[last] * times)))
        pressed: list[Any] = []
        try:
            for k in mods:
                self.kb.press(k)
                pressed.append(k)
                self.log.keys_down.add(k)
            for _ in range(times):
                self.kb.press(last)
                self.kb.release(last)
        finally:
            for k in reversed(pressed):
                self.kb.release(k)
                self.log.keys_down.discard(k)
            self.log.mark(hold_s=0.2)

    def type_text(self, text: str, clear: bool = False, submit: bool = False, shift_enter: bool = False) -> None:
        """shift_enter: line breaks as Shift+Enter, where a plain Enter would send what was typed."""
        if clear:
            self.hotkey(["mod", "a"])
            self.hotkey(["backspace"])
            if sys.platform != "darwin" and self.still_full():      # many boxes with several lines don't know Ctrl+A
                self.hotkey(["ctrl", "home"])
                self.hotkey(["ctrl", "shift", "end"])
                self.hotkey(["backspace"])
        text = text.replace("\r\n", "\n")
        for n, line in enumerate(LINE_BREAK.split(text) if shift_enter else [text]):
            if n:
                self.hotkey(["shift", "enter"])
            for i in range(0, len(line), 32):  # chunks keep the guard's busy window fresh on long text
                if self.cancelled():
                    raise RuntimeError(f"interrupted after {i} of {len(line)} characters")
                chunk = line[i:i + 32]
                self.log.mark(hold_s=0.3 + 0.02 * len(chunk))
                self._type(chunk)
        if submit:
            self.hotkey(["enter"])

    def _type(self, text: str) -> None:
        """On X11 pynput sends characters as synthetic events, which terminals and some other apps ignore: the text is
        simply lost. Real key presses (XTest) reach them all, but say the right thing only on the first keyboard
        layout and without Caps Lock; otherwise, and for characters no key has, it stays pynput's way."""
        real = self._x11_keys() if sys.platform.startswith("linux") else None
        if real is None:
            self.log.expect(*[{"\n": 0xFF0D, "\r": 0xFF0D, "\t": 0xFF09}[c] for c in text if c in "\n\r\t"])
            self.kb.type(text)
            return
        from pynput.keyboard import Key, KeyCode
        before = ""
        for ch in text:
            keysym, shift = real.get(ch, (0, False))
            if ch.lower() == before:        # some programs take the same key, let go and pressed in one moment, for one that is held
                time.sleep(SAME_KEY_S)      # down, and drop it: 599.1 arrived as 59.1
            before = ch.lower()
            if not keysym:
                self.log.expect(*[{"\n": 0xFF0D, "\r": 0xFF0D, "\t": 0xFF09}[c] for c in ch if c in "\n\r\t"])
                self.kb.type(ch)
                continue
            self.log.expect(*[key_code(Key.shift)] * shift, ord(ch.lower()))
            key = KeyCode.from_vk(keysym)
            if shift:
                self.log.keys_down.add(Key.shift)
                self.kb.press(Key.shift)
            try:
                self.kb.press(key)
                self.kb.release(key)
            finally:
                if shift:
                    self.kb.release(Key.shift)
                    self.log.keys_down.discard(Key.shift)

    def _x11_keys(self) -> dict[str, tuple[int, bool]] | None:
        """What each character's key is: (keysym, with Shift). None: don't use real key presses now."""
        try:
            from Xlib import X
            from Xlib.display import Display
            d = Display()
            try:
                if d.screen().root.query_pointer().mask & (X.LockMask | 0x6000):  # Caps Lock, or a second layout
                    return None
            finally:
                d.close()
            keys = {}
            for keysym, (_, state) in self.kb.keyboard_mapping.items():
                if 0x20 <= keysym <= 0x7E and state in (0, X.ShiftMask):
                    keys[chr(keysym)] = (keysym, bool(state))
            return keys
        except Exception:
            return None

    def position(self) -> tuple[float, float]:
        x, y = self.mouse.position
        return float(x), float(y)

    def put_back(self, pos: tuple[float, float]) -> None:
        """Return the pointer to where you left it, in one jump (marked as ours, so it never pauses Jester)."""
        self.move(*pos, glide=False)

    def release_all(self) -> None:
        """Let go of anything held (called on Stop, so no key or button stays down)."""
        for b in list(self._held_buttons):
            try:
                self.mouse.release(b)
            except Exception:
                pass
        self._held_buttons.clear()
        for k in list(self.log.keys_down):
            try:
                self.kb.release(k)
            except Exception:
                pass
        self.log.keys_down.clear()
