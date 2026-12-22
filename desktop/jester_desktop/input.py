"""Mouse and keyboard output (pynput), and the record of what Jester itself injected, so the
guard can tell your input from Jester's."""
from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any

MAC = sys.platform == "darwin"

_NAMED = {
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "opt": "alt", "altgr": "alt_gr",
    "shift": "shift", "cmd": "cmd", "command": "cmd", "win": "cmd", "windows": "cmd", "super": "cmd",
    "meta": "cmd", "enter": "enter", "return": "enter", "esc": "esc", "escape": "esc", "tab": "tab",
    "space": "space", "backspace": "backspace", "delete": "delete", "del": "delete", "up": "up",
    "down": "down", "left": "left", "right": "right", "home": "home", "end": "end", "pageup": "page_up",
    "page_up": "page_up", "pgup": "page_up", "pagedown": "page_down", "page_down": "page_down",
    "pgdn": "page_down", "capslock": "caps_lock", "caps_lock": "caps_lock", "insert": "insert",
    "menu": "menu", "printscreen": "print_screen", "print_screen": "print_screen",
}
_MODIFIERS = {"ctrl", "alt", "alt_gr", "shift", "cmd"}


def key_for(name: str) -> Any:
    """'ctrl' → Key.ctrl, 'mod' → cmd on macOS else ctrl, 'f5' → Key.f5, 'a' → 'a'."""
    from pynput.keyboard import Key, KeyCode
    n = name.strip().lower()
    if n in ("mod", "primary", "cmdorctrl"):
        n = "cmd" if MAC else "ctrl"
    if n in _NAMED:
        return getattr(Key, _NAMED[n])
    if n.startswith("f") and n[1:].isdigit() and 1 <= int(n[1:]) <= 20:
        return getattr(Key, n)
    if len(name) == 1:
        return KeyCode.from_char(name.lower() if name.isalpha() else name)
    raise ValueError(f"unknown key: {name!r}")


def is_modifier(name: str) -> bool:
    n = name.strip().lower()
    return n in ("mod", "primary", "cmdorctrl") or _NAMED.get(n) in _MODIFIERS


@dataclass
class InjectionLog:
    """What Jester injected recently (thread-safe enough for the guard's heuristics)."""
    last_pos: tuple[float, float] | None = None
    busy_until: float = 0.0
    keys_down: set[Any] = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)
    user_at: float = 0.0  # when you last moved, clicked, scrolled or typed (monotonic seconds)
    key_at: float = 0.0   # the same, keyboard only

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
            self.busy_until = max(self.busy_until, time.monotonic() + hold_s)

    def busy(self) -> bool:
        return time.monotonic() < self.busy_until


class InputDriver:
    GLIDE_STEPS = 6
    GLIDE_S = 0.06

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

    def click(self, x: float, y: float, button: str = "left", count: int = 1) -> None:
        self.move(x, y)
        self.log.mark(hold_s=0.3)
        self.mouse.click(self._buttons.get(button, self._buttons["left"]), max(1, min(3, int(count))))

    def drag(self, x1: float, y1: float, x2: float, y2: float, button: str = "left") -> None:
        b = self._buttons.get(button, self._buttons["left"])
        self.move(x1, y1)
        self.log.mark(hold_s=1.0)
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
        mods = [key_for(k) for k in keys[:-1]]
        last = key_for(keys[-1])
        self.log.mark(hold_s=0.4)
        pressed: list[Any] = []
        try:
            for k in mods:
                self.kb.press(k)
                pressed.append(k)
                self.log.keys_down.add(k)
            self.kb.press(last)
            self.kb.release(last)
        finally:
            for k in reversed(pressed):
                self.kb.release(k)
                self.log.keys_down.discard(k)
            self.log.mark(hold_s=0.2)

    def type_text(self, text: str, clear: bool = False, submit: bool = False) -> None:
        if clear:
            self.hotkey(["mod", "a"])
            self.hotkey(["backspace"])
        for i in range(0, len(text), 32):  # chunks keep the guard's busy window fresh on long text
            chunk = text[i:i + 32]
            self.log.mark(hold_s=0.3 + 0.02 * len(chunk))
            self.kb.type(chunk)
        if submit:
            self.hotkey(["enter"])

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
