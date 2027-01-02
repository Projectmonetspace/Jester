"""Per-OS window tricks for the HUD: capture exclusion, focus and reduce-motion.
Every function is best-effort and never raises."""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import subprocess
import sys
from typing import Any

log = logging.getLogger(__name__)


def _ns_window(win_id: int, message: bytes, *value: int) -> bool:
    """Say one thing to a Mac window. False: there is none."""
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.platformName() != "cocoa":
        return False  # tests run without real windows: win_id is a number then, not an NSView
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send = objc.objc_msgSend
    send.restype = ctypes.c_void_p
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    window = send(ctypes.c_void_p(win_id), objc.sel_registerName(b"window"))  # winId is an NSView*
    if not window:
        return False
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *(ctypes.c_ulong for _ in value)]
    send(ctypes.c_void_p(window), objc.sel_registerName(message), *value)
    return True


def to_top(widget: Any) -> None:
    """Above the other windows, and the keyboard stays where it is. On a Mac Qt's raise_() also makes Jester the active program, which takes
    the keyboard away from the one a task is using."""
    if sys.platform == "darwin":
        try:
            if _ns_window(int(widget.winId()), b"orderFrontRegardless"):
                return
        except Exception:  # pragma: no cover - platform specific
            log.debug("couldn't raise it", exc_info=True)
            return
    widget.raise_()


def exclude_from_capture(win_id: int) -> bool:
    """Hide a window from screenshots and screen sharing (and so from Jester's own capture).

    Windows 10 2004+: SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE).
    macOS: NSWindow.sharingType = NSWindowSharingNone.
    Linux/X11 has no equivalent; the capture layer blanks the HUD's rectangle instead.
    """
    try:
        if sys.platform == "win32":
            return bool(ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(win_id), 0x11))  # type: ignore[attr-defined]
        if sys.platform == "darwin":
            return _ns_window(win_id, b"setSharingType:", 0)
    except Exception:  # pragma: no cover - platform specific
        log.debug("capture exclusion failed", exc_info=True)
    return False


def capture_exclusion_supported() -> bool:
    return sys.platform in ("win32", "darwin")


def reduce_motion() -> bool:
    """The OS 'reduce motion' / 'show animations' setting. JESTER_REDUCE_MOTION=1/0 overrides."""
    env = os.environ.get("JESTER_REDUCE_MOTION")
    if env is not None:
        return env.strip().lower() in ("1", "true", "yes", "on")
    try:
        if sys.platform == "win32":
            on = ctypes.c_int(1)
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # type: ignore[attr-defined]
            return not on.value
        if sys.platform == "darwin":
            out = subprocess.run(["defaults", "read", "com.apple.universalaccess", "reduceMotion"],
                                 capture_output=True, text=True, timeout=1)
            return out.stdout.strip() == "1"
        out = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "enable-animations"],
                             capture_output=True, text=True, timeout=1)
        return out.stdout.strip() == "false"
    except Exception:
        return False


def composited() -> bool:
    """False on an X11 desktop with nothing to blend windows (openbox, i3, "compositing off"): there everything
    transparent is drawn black."""
    try:
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.platformName() != "xcb":
            return True
        from Xlib.display import Display
        d = Display()
        try:
            return bool(d.get_selection_owner(d.intern_atom(f"_NET_WM_CM_S{d.get_default_screen()}")))
        finally:
            d.close()
    except Exception:
        return True


def refuse_focus(win_id: int) -> None:
    """X11: when a dialog closes, some window managers (openbox) offer the keyboard to the pill, which never takes it, and
    then no window has it. Without WM_TAKE_FOCUS among its protocols it isn't asked. The steering box still works:
    it asks for the keyboard itself."""
    try:
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.platformName() != "xcb":
            return
        from Xlib import Xatom
        from Xlib.display import Display
        d = Display()
        try:
            win, protocols = d.create_resource_object("window", win_id), d.intern_atom("WM_PROTOCOLS")
            have = win.get_full_property(protocols, Xatom.ATOM)
            take = d.intern_atom("WM_TAKE_FOCUS")
            if have is not None and take in have.value:
                win.change_property(protocols, Xatom.ATOM, 32, [a for a in have.value if a != take])
                d.sync()
        finally:
            d.close()
    except Exception:
        log.debug("could not change the window's protocols", exc_info=True)


class CutOut:
    """Without a compositor, a transparent window is cut to the shape of what it draws instead."""

    def __init__(self, widget: Any) -> None:
        self.widget = widget
        self.on = False
        self._mask: Any = None

    def check(self) -> None:
        """Call before the window appears."""
        from PySide6.QtGui import QRegion
        self.on = not composited()
        if self.on and self._mask is None:
            self.widget.setMask(QRegion(0, 0, 1, 1))  # nothing drawn yet: no black flash
        elif not self.on and self._mask is not None:
            self.widget.clearMask()
            self._mask = None

    def paint(self, p: Any, draw: Any) -> None:
        """Run `draw(painter)` for a paint event whose painter is `p`."""
        if not self.on:
            draw(p)
            return
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QBitmap, QImage, QPainter, QRegion
        w, dpr = self.widget, self.widget.devicePixelRatioF()
        img = QImage(w.size() * dpr, QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.GlobalColor.transparent)
        ip = QPainter(img)
        draw(ip)
        ip.end()
        p.drawImage(0, 0, img)
        mask = img.createAlphaMask()
        if mask != self._mask:
            self._mask = mask
            small = mask if dpr == 1 else mask.scaled(w.size())
            small.setDevicePixelRatio(1)
            shape = QRegion(QBitmap.fromImage(small))
            w.setMask(shape if not shape.isEmpty() else QRegion(0, 0, 1, 1))     # an empty one means "no mask": the whole screen was black
            w.update()      # this paint was cut to the old shape: what is new in the shape would stay black


class _XRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short), ("width", ctypes.c_ushort), ("height", ctypes.c_ushort)]


_x11: dict[str, Any] = {}


def set_input_region_x11(win_id: int, rects: list[tuple[int, int, int, int]], dpr: float = 1.0) -> bool:
    """Input-only shape (clicks pass through everywhere else) without clipping what is drawn.

    X window ids are global, so a private Display connection can set the shape.
    """
    try:
        if not _x11:
            x11 = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11") or "libX11.so.6")
            xext = ctypes.cdll.LoadLibrary(ctypes.util.find_library("Xext") or "libXext.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XFlush.argtypes = [ctypes.c_void_p]
            xext.XShapeCombineRectangles.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                                     ctypes.c_int, ctypes.POINTER(_XRect), ctypes.c_int,
                                                     ctypes.c_int, ctypes.c_int]
            dpy = x11.XOpenDisplay(None)
            if not dpy:
                return False
            _x11.update(x11=x11, xext=xext, dpy=dpy)
        arr = (_XRect * max(1, len(rects)))()
        for i, (x, y, w, h) in enumerate(rects):
            arr[i] = _XRect(int(x * dpr), int(y * dpr), int(w * dpr), int(h * dpr))
        # ShapeInput = 2, ShapeSet = 0, Unsorted = 0
        _x11["xext"].XShapeCombineRectangles(_x11["dpy"], win_id, 2, 0, 0, arr, len(rects), 0, 0)
        _x11["x11"].XFlush(_x11["dpy"])
        return True
    except Exception:
        log.debug("X11 input shape failed", exc_info=True)
        return False
