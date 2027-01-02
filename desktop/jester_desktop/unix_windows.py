"""Minimize, restore, maximize, focus or close an existing window. Never launch an app."""
from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from jester_core.datatypes import ActionResult

from .native import BROWSERS
from .window_commands import CLOSE_S

_NAMES = {"google chrome": "chrome", "google-chrome": "chrome", "google-chrome-stable": "chrome",
          "microsoft edge": "msedge", "microsoft-edge": "msedge", "brave-browser": "brave",
          "mozilla firefox": "firefox", "firefox-esr": "firefox", "visual studio code": "code",
          "org.gnome.nautilus": "nautilus", "org.kde.dolphin": "dolphin", "microsoft word": "winword",
          "microsoft powerpoint": "powerpnt"}
_FILES = {"finder", "nautilus", "dolphin", "thunar", "nemo", "pcmanfm", "caja"}
_BROWSER = BROWSERS | {"safari", "arc", "zen", "epiphany", "org.gnome.epiphany"}


@dataclass
class Window:
    handle: Any
    app: str
    title: str
    active: bool

    @property
    def name(self) -> str:
        return _NAMES.get(self.app.casefold(), self.app.casefold())


def _matches(name: str, app: str) -> bool:
    return name == app or (name == "explorer" and app in _FILES) or bool(app) and name.endswith(" " + app)      # "Navigator firefox": both names of X11


_PAST = {"minimize": "Minimized", "restore": "Restored", "maximize": "Maximized", "focus": "Focused", "close": "Closed"}


def _change(name, windows, blocked, cancelled, valid, reached, send, op, first=False) -> ActionResult:
    """reached(window): is it as asked? None: it can't be told. windows: from the back to the front."""
    restore = op == "restore"
    active = next((w for w in windows if w.active), None)
    matches = [w for w in windows if _matches(name, w.name)] if name else ([active] if active else [])
    if not matches:
        return ActionResult(False, f"No open {name or 'active'} window found.")
    if len(matches) > 1 and op in ("focus", "maximize"):
        matches = [active if active in matches else matches[-1]]        # the one you used last
    if first and len(matches) > 1 and op in ("minimize", "restore"):
        matches = [w for w in matches if reached(w) is False][-1:] or matches[-1:]
    if len(matches) > 1 and (restore or active not in matches):
        if restore:
            return ActionResult(False, "Several windows match. Choose one in your task switcher.")
        return ActionResult(False, "Several windows match. Bring the one you want to the front and try again.")
    target = active if active in matches else matches[0]
    if blocked and (not active or any(
        w.name in _BROWSER or any(b.casefold() in f"{w.app} {w.name} {w.title}".casefold() for b in blocked)
        for w in (active, target)
    )):
        return ActionResult(False, "Can't confirm the windows are allowed by your blocked apps setting.")
    there = reached(target)
    if there is None or not valid(target) or (blocked and target is not active and not valid(active)) or cancelled():
        return ActionResult(False, "Window unavailable or task changed. No action taken.")
    if there:
        detail = {"restore": "is not minimized", "focus": "is already in front"}.get(op, f"is already {_PAST[op].lower()}")
        return ActionResult(True, data={"summary": f"{target.app} {detail}.", "already": True})
    if send(target):
        deadline = time.monotonic() + (CLOSE_S if op == "close" else 0.6)
        while not cancelled():
            if reached(target):
                return ActionResult(True, data={"summary": f"{_PAST[op]} {target.app}."})
            if time.monotonic() >= deadline:
                break
            time.sleep(0.01)
    return ActionResult(False, f"{target.app} is still open. It may be asking you something." if op == "close"
                        else f"Couldn't confirm {op} for {target.app}.")


def _mac(name, blocked, cancelled, op="minimize", first=False):
    import ApplicationServices as ax
    from AppKit import NSWorkspace

    from .a11y.ax import front_app
    if not ax.AXIsProcessTrusted():
        return ActionResult(False, "Allow Jester in System Settings → Privacy & Security → Accessibility.")
    ws = NSWorkspace.sharedWorkspace()

    def read(obj, attr):
        err, value = ax.AXUIElementCopyAttributeValue(obj, attr, None)
        return None if err else value

    front = front_app()
    windows = []
    for app in ws.runningApplications():
        label = str(app.localizedName() or "")
        pid = app.processIdentifier()
        if not label or pid == os.getpid() or app.activationPolicy() != 0:
            continue
        # Avoid accessibility round trips to unrelated processes.
        if app != front and not _matches(name, _NAMES.get(label.casefold(), label.casefold())):
            continue
        ref = ax.AXUIElementCreateApplication(pid)
        focused = read(ref, "AXFocusedWindow") if app == front else None
        for win in read(ref, "AXWindows") or ():
            title = str(read(win, "AXTitle") or "") if blocked else ""
            windows.append(Window(win, label, title, win == focused))

    def valid(w):
        if front_app() != front:
            return False
        if w.active and read(ax.AXUIElementCreateApplication(front.processIdentifier()), "AXFocusedWindow") != w.handle:
            return False
        return not blocked or str(read(w.handle, "AXTitle") or "") == w.title

    def owner(w):
        err, pid = ax.AXUIElementGetPid(w.handle, None)
        return next((a for a in ws.runningApplications() if a.processIdentifier() == pid), None) if not err else None

    def frame():
        """All of the screen the menu bar and the Dock leave, counted from the top as windows are."""
        from AppKit import NSScreen
        whole, free = NSScreen.screens()[0].frame(), NSScreen.mainScreen().visibleFrame()
        return (free.origin.x, whole.size.height - free.origin.y - free.size.height), (free.size.width, free.size.height)

    def size(w):
        raw = read(w.handle, "AXSize")
        ok, got = ax.AXValueGetValue(raw, ax.kAXValueCGSizeType, None) if raw is not None else (False, None)
        return (got.width, got.height) if ok else None

    def reached(w):
        if op == "close":
            return not any(x == w.handle for x in read(ax.AXUIElementCreateApplication(owner(w).processIdentifier()), "AXWindows") or ()) \
                if owner(w) is not None else True
        small = read(w.handle, "AXMinimized")
        if op != "minimize" and not small and (mine := owner(w)) is not None and mine.isHidden():
            return False                                    # its window says that it isn't minimized, and nobody sees it
        if small is None or op in ("minimize", "restore"):
            return None if small is None else bool(small) == (op == "minimize")
        if small:
            return False
        if op == "focus":
            now, mine = front_app(), owner(w)
            return bool(now and mine and now.processIdentifier() == mine.processIdentifier()) and bool(read(w.handle, "AXMain"))
        got, want = size(w), frame()[1]
        return None if got is None else abs(got[0] - want[0]) < 40 and abs(got[1] - want[1]) < 40

    def send(w):
        if op not in ("minimize", "close") and (mine := owner(w)) is not None and mine.isHidden():
            mine.unhide()
        if op in ("minimize", "restore"):
            return ax.AXUIElementSetAttributeValue(w.handle, "AXMinimized", op == "minimize") == 0
        if op == "close":
            button = read(w.handle, "AXCloseButton")
            return button is not None and ax.AXUIElementPerformAction(button, "AXPress") == 0
        if read(w.handle, "AXMinimized"):
            ax.AXUIElementSetAttributeValue(w.handle, "AXMinimized", False)
        if op == "maximize":
            import Quartz
            (x, y), (width, height) = frame()
            at = ax.AXValueCreate(ax.kAXValueCGPointType, Quartz.CGPointMake(x, y))
            return ax.AXUIElementSetAttributeValue(w.handle, "AXPosition", at) == 0 and ax.AXUIElementSetAttributeValue(
                w.handle, "AXSize", ax.AXValueCreate(ax.kAXValueCGSizeType, Quartz.CGSizeMake(width, height))) == 0
        mine = owner(w)
        if mine is None:
            return False
        end = time.monotonic() + 1.5
        while True:                                         # asked once, it isn't always given the front, whatever the call says
            ax.AXUIElementPerformAction(w.handle, "AXRaise")
            ax.AXUIElementSetAttributeValue(ax.AXUIElementCreateApplication(mine.processIdentifier()), "AXFrontmost", True)
            mine.activateWithOptions_(2)                    # NSApplicationActivateIgnoringOtherApps
            again = time.monotonic() + 0.25
            while time.monotonic() < again:
                if reached(w) or cancelled():
                    return True
                time.sleep(0.02)
            if time.monotonic() > end:
                return True

    return _change(name, windows, blocked, cancelled, valid, reached, send, op, first)


def _x11(name, blocked, cancelled, op="minimize", first=False):
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" and not os.environ.get("JESTER_VIRTUAL"):
        return ActionResult(False, "Wayland restricts window control. Local window control needs an X11 session.")
    from Xlib import X, Xutil
    from Xlib.display import Display
    from Xlib.protocol.event import ClientMessage

    d = Display()
    try:
        root = d.screen().root
        atoms = {key: d.intern_atom(key) for key in ("_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING",
                                                     "_NET_WM_PID", "_NET_WM_NAME", "WM_CHANGE_STATE", "_NET_WM_STATE", "_NET_CLOSE_WINDOW",
                                                     "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")}

        def prop(w, key):
            p = w.get_full_property(atoms[key], X.AnyPropertyType)
            return p.value if p is not None else ()

        def identity(w):
            return (w.get_wm_class() or ("",))[-1]

        def title(w):
            raw = prop(w, "_NET_WM_NAME")
            return raw.decode("utf-8", "replace") if raw else str(w.get_wm_name() or "")

        front = prop(root, "_NET_ACTIVE_WINDOW")
        windows = []
        for wid in prop(root, "_NET_CLIENT_LIST_STACKING"):
            w = d.create_resource_object("window", int(wid))
            app = identity(w)
            if not app or (wid not in front and not _matches(name, _NAMES.get(app.casefold(), app.casefold()))):
                continue
            if os.getpid() not in prop(w, "_NET_WM_PID"):
                windows.append(Window(w, app, title(w) if blocked else "", wid in front))

        def valid(w):
            return (identity(w.handle) == w.app and (not blocked or title(w.handle) == w.title)
                    and prop(root, "_NET_ACTIVE_WINDOW") == front)

        def reached(w):
            if op == "close":
                return w.handle.id not in prop(root, "_NET_CLIENT_LIST_STACKING")
            state = w.handle.get_wm_state()
            if state is None or state.state not in (Xutil.NormalState, Xutil.IconicState):
                return None
            small = state.state == Xutil.IconicState
            if op in ("minimize", "restore"):
                return small == (op == "minimize")
            if op == "focus":
                return not small and w.handle.id in prop(root, "_NET_ACTIVE_WINDOW")
            now = prop(w.handle, "_NET_WM_STATE")
            return not small and atoms["_NET_WM_STATE_MAXIMIZED_VERT"] in now and atoms["_NET_WM_STATE_MAXIMIZED_HORZ"] in now

        def tell(w, kind, *data):
            event = ClientMessage(window=w.handle, client_type=atoms[kind], data=(32, [*data, 0, 0, 0, 0][:5]))
            root.send_event(event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            d.flush()

        def send(w):
            if op == "minimize":
                tell(w, "WM_CHANGE_STATE", Xutil.IconicState)
            elif op == "close":
                tell(w, "_NET_CLOSE_WINDOW", X.CurrentTime, 2)          # as its own X button: it may still ask you to save
            else:
                w.handle.map()
                if op == "maximize":
                    tell(w, "_NET_WM_STATE", 1, atoms["_NET_WM_STATE_MAXIMIZED_VERT"], atoms["_NET_WM_STATE_MAXIMIZED_HORZ"], 2)
                elif op == "focus":
                    tell(w, "_NET_ACTIVE_WINDOW", 2, X.CurrentTime)
                d.flush()
            return True

        return _change(name, windows, blocked, cancelled, valid, reached, send, op, first)
    finally:
        d.close()


def run(command: tuple[str, str], blocked: list[str], cancelled: Callable[[], bool], first: bool = False) -> ActionResult:
    op, name = command
    if op not in _PAST or (op != "minimize" and not name):
        return ActionResult(False, "Unsupported local window command.")
    return (_mac if sys.platform == "darwin" else _x11)(name, blocked, cancelled, op, first)


def show_desktop(blocked: list[str], cancelled: Callable[[], bool], limit: float = 2.0) -> ActionResult:
    """Everything out of the way, without a key or a click. On a Mac the programs are hidden, as with its own “Hide”."""
    from .window_commands import shown
    if sys.platform == "darwin":
        return _mac_desktop(blocked, cancelled, limit, shown)
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" and not os.environ.get("JESTER_VIRTUAL"):
        return ActionResult(False, "Wayland restricts window control. Local window control needs an X11 session.")
    from Xlib import X
    from Xlib.display import Display
    from Xlib.protocol.event import ClientMessage

    from . import launcher
    found = launcher._x_windows()
    if found is None or cancelled():
        return ActionResult(False, "This system doesn't tell which windows are open.")
    if blocked and any(any(n in w.app.casefold() for n in _BROWSER) or any(b.casefold() in f"{w.app} {w.title}".casefold() for b in blocked) for w in found):
        return ActionResult(False, "Nothing was minimized: a window belongs to your blocked apps, or can't be told apart from them.")
    d = Display()
    try:
        root, atom = d.screen().root, d.intern_atom("_NET_SHOWING_DESKTOP")

        def there():
            now = root.get_full_property(atom, X.AnyPropertyType)
            return now is not None and bool(now.value) and now.value[0] == 1
        if there():
            return shown(0, 0, 0)
        root.send_event(ClientMessage(window=root, client_type=atom, data=(32, [1, 0, 0, 0, 0])), event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        d.sync()
        end = time.monotonic() + limit
        while time.monotonic() < end and not cancelled():
            if there():
                return shown(len(found), 0, 0, "out of the way")
            time.sleep(0.02)
    finally:
        d.close()
    return ActionResult(False, "This desktop doesn't show itself when asked. Minimize the windows one by one, by the names jester_windows gives.")


def _mac_desktop(blocked, cancelled, limit, shown):
    from AppKit import NSWorkspace
    todo, kept = [], 0
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        label = str(app.localizedName() or "")
        if app.activationPolicy() != 0 or app.processIdentifier() == os.getpid() or app.isHidden():
            continue
        if blocked and (_NAMES.get(label.casefold(), label.casefold()) in _BROWSER or any(b.casefold() in label.casefold() for b in blocked)):
            kept += 1
            continue
        todo.append(app)
    if cancelled():
        return ActionResult(False, "Window command interrupted.")
    todo.sort(key=lambda a: str(a.bundleIdentifier() or "") == "com.apple.finder")      # the desktop itself is Finder's: last
    end, again = time.monotonic() + limit, 0.0
    while (left := [a for a in todo if not a.isHidden() and not a.isTerminated()]) and time.monotonic() < end and not cancelled():
        if time.monotonic() >= again:           # hiding the one in front brings up the next, which then shows itself again
            again = time.monotonic() + 0.3
            for app in left:
                app.hide()
        time.sleep(0.05)
    return shown(len(todo), len(left), kept, "hidden", "program")
