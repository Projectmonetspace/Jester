"""Global listeners: emergency stop, takeover pause and Jester's hotkeys.

- Esc twice within 1 s stops the task; the stop hotkey stops it too.
- While Jester acts, any mouse movement beyond a small deadband, click, scroll or key press of
  yours pauses it at once. With ``desktop.pointer = "share"`` (the default) "acts" means only the
  moment it uses the mouse or keyboard: you can keep working while it thinks. Jester's own injected events are ignored (pynput's ``injected`` flag,
  backed by the injection log's time window and position).
- Hotkeys: open the command bar, hold to talk, toggle the step panel.
Wayland: global listeners only see X11/XWayland apps, so use X11 for full safety (documented).
"""
from __future__ import annotations

import logging
import math
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .input import InjectionLog, key_code

log = logging.getLogger(__name__)

DEFAULT_HOTKEYS = {
    "command_bar": "<ctrl>+<alt>+j",
    "talk": "<ctrl>+<alt>+v",       # hold to talk
    "stop": "<ctrl>+<alt>+x",
    "panel": "<ctrl>+<alt>+h",
}


@dataclass
class GuardCallbacks:
    stop: Callable[[], None] = lambda: None
    takeover: Callable[[str], None] = lambda reason: None
    hotkey: Callable[[str], None] = lambda name: None          # command_bar, panel
    talk: Callable[[bool], None] = lambda down: None           # push-to-talk press / release
    window_input: Callable[[tuple[int, int] | None], None] | None = None


@dataclass
class _Combo:
    name: str
    keys: set[Any]
    down: bool = False


@dataclass
class Guard:
    injected: InjectionLog
    callbacks: GuardCallbacks = field(default_factory=GuardCallbacks)
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))
    deadband_px: float = 8.0
    esc_window_s: float = 1.0

    def __post_init__(self) -> None:
        self.armed = False             # watching for takeover (only while Jester acts or thinks)
        self._anchor: tuple[float, float] | None = None
        self._last_esc = 0.0
        self._pressed: set[Any] = set()
        self._combos: list[_Combo] = []
        self._listeners: list[Any] = []
        self._kb_listener: Any = None
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- lifecycle

    def start(self) -> bool:
        try:
            from pynput import keyboard, mouse
        except Exception as e:  # no display, Wayland without XWayland, …
            log.warning("global listeners unavailable: %s", e)
            return False
        self.load_hotkeys()
        ml = mouse.Listener(on_move=self._on_move, on_click=self._on_click, on_scroll=self._on_scroll)
        kl = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self._kb_listener = kl
        for lst in (ml, kl):
            lst.daemon = True
            lst.start()
        self._listeners = [ml, kl]
        return True

    def use_hotkeys(self, hotkeys: dict[str, str]) -> None:
        """New shortcuts from now on, without starting the listeners again. Esc twice is not one of them: it always works."""
        self.hotkeys = dict(hotkeys)
        if self._listeners:
            self.load_hotkeys()

    def load_hotkeys(self) -> None:
        from pynput import keyboard
        combos = []
        for name, spec in self.hotkeys.items():
            if not spec:
                continue
            try:
                keys = {self._canon(k) for k in keyboard.HotKey.parse(spec)}
                combos.append(_Combo(name, keys))
            except ValueError:
                log.warning("bad hotkey %s = %r", name, spec)
        self._combos = combos                            # in one go: the listener thread may be looking

    @property
    def listening(self) -> bool:
        """It hears your mouse and keyboard (not on every desktop: see Wayland in the README)."""
        return bool(self._listeners)

    def stop_listening(self) -> None:
        for lst in self._listeners:
            try:
                lst.stop()
            except Exception:
                pass
        self._listeners = []

    def arm(self, pointer: tuple[float, float] | None = None) -> None:
        """Start watching for takeover; ``pointer`` is where the mouse is now."""
        with self._lock:
            self._anchor = pointer
            self.armed = True

    def disarm(self) -> None:
        with self._lock:
            self.armed = False

    # ---------------------------------------------------------------- mouse

    def _ours(self, injected: bool, pos: tuple[float, float] | None = None) -> bool:
        if injected:
            return True
        if not self.injected.busy():
            return False
        if pos is None or self.injected.last_pos is None:
            return True
        lx, ly = self.injected.last_pos
        return math.hypot(pos[0] - lx, pos[1] - ly) <= self.deadband_px * 4

    def _on_move(self, x: float, y: float, injected: bool = False) -> None:
        if self._ours(injected, (x, y)) or self.injected.put_there(x, y):
            with self._lock:
                self._anchor = (x, y)
            return
        self.injected.user_input()
        with self._lock:
            if not self.armed:
                return
            if self._anchor is None:
                self._anchor = (x, y)
                return
            moved = math.hypot(x - self._anchor[0], y - self._anchor[1]) > self.deadband_px
        if moved:
            self._takeover("You moved the mouse, so I paused")

    def _on_click(self, x: float, y: float, button: Any, pressed: bool, injected: bool = False) -> None:
        if injected or self.injected.claim((float(x), float(y)), self.deadband_px) or self._ours(injected, (x, y)):
            return
        self.injected.user_input()
        if pressed and self.callbacks.window_input:
            self.callbacks.window_input((int(x), int(y)))
        if pressed and self.armed:
            self._takeover("You clicked, so I paused")

    def _on_scroll(self, x: float, y: float, dx: int, dy: int, injected: bool = False) -> None:
        if self._ours(injected, (x, y)):
            return
        self.injected.user_input()
        if self.callbacks.window_input:
            self.callbacks.window_input((int(x), int(y)))
        if self.armed:
            self._takeover("You scrolled, so I paused")

    def _takeover(self, reason: str) -> None:
        with self._lock:
            if not self.armed:
                return
            self.armed = False  # one pause per takeover; Resume re-arms
        self.callbacks.takeover(reason)

    # ---------------------------------------------------------------- keyboard

    def _canon(self, key: Any) -> Any:
        kl = self._kb_listener
        return _norm_key(kl.canonical(key) if kl is not None else key)

    def _on_press(self, key: Any, injected: bool = False) -> None:
        if key is None:
            return
        from pynput.keyboard import Key
        # Esc is yours unless Jester sent one, also while it is typing: Esc twice must always stop it
        if injected or self.injected.claim(key_code(key)) or (key != Key.esc and self._ours(injected)):
            return
        self.injected.user_input(key=True)
        k = self._canon(key)
        self._pressed.add(k)
        if key == Key.esc:
            now = time.monotonic()
            if now - self._last_esc <= self.esc_window_s:
                self._last_esc = 0.0
                self.callbacks.stop()
                return
            self._last_esc = now
        for combo in self._combos:
            if not combo.down and combo.keys <= self._pressed:
                combo.down = True
                self._fire(combo.name, True)
                return  # a hotkey is not a takeover
        if any(c.down for c in self._combos) or _is_modifier(k):
            return
        if self.callbacks.window_input:
            self.callbacks.window_input(None)
        if self.armed:
            self._takeover("You pressed a key, so I paused" if key != Key.esc else "Paused. Press Esc again to stop")

    def _on_release(self, key: Any, injected: bool = False) -> None:
        if key is None:
            return
        k = self._canon(key)
        for combo in self._combos:
            if combo.down and k in combo.keys:
                combo.down = False
                if combo.name == "talk":
                    self._fire("talk", False)
        self._pressed.discard(k)

    def _fire(self, name: str, down: bool) -> None:
        try:
            if name == "stop":
                self.callbacks.stop()
            elif name == "talk":
                self.callbacks.talk(down)
            else:
                self.callbacks.hotkey(name)
        except Exception:
            log.exception("hotkey %s failed", name)


def _norm_key(key: Any) -> Any:
    """One spelling per key, so hotkeys match on every OS with or without a live listener: left/right
    modifiers become the generic one, and letters become their lowercase character (Windows and macOS report
    Ctrl+V as a control character or a bare virtual-key code)."""
    try:
        from pynput.keyboard import Key, KeyCode
    except Exception:
        return key
    generic = {Key.ctrl_l: Key.ctrl, Key.ctrl_r: Key.ctrl, Key.alt_l: Key.alt, Key.alt_r: Key.alt,
               Key.alt_gr: Key.alt, Key.shift_l: Key.shift, Key.shift_r: Key.shift,
               Key.cmd_l: Key.cmd, Key.cmd_r: Key.cmd}
    if isinstance(key, Key):
        return generic.get(key, key)
    if isinstance(key, KeyCode):
        ch = key.char
        if ch and len(ch) == 1:
            if "\x01" <= ch <= "\x1a":  # Ctrl+letter arrives as a control character
                ch = chr(ord(ch) + 96)
            return KeyCode.from_char(ch.lower())
        vk = getattr(key, "vk", None)
        if sys.platform == "win32" and vk is not None and (0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39):
            return KeyCode.from_char(chr(vk).lower())
    return key


def _is_modifier(key: Any) -> bool:
    """Ctrl, Alt, Shift or Cmd alone change nothing on screen: wait for the key that does (or a hotkey)."""
    try:
        from pynput.keyboard import Key
    except Exception:
        return False
    mods = {Key.ctrl, Key.ctrl_l, Key.ctrl_r, Key.alt, Key.alt_l, Key.alt_r, Key.alt_gr, Key.shift, Key.shift_l,
            Key.shift_r, Key.cmd, Key.cmd_l, Key.cmd_r}
    return key in mods
