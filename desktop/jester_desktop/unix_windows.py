"""Minimize or unminimize an existing window. Never launch an app."""
from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from jester_core.datatypes import ActionResult

from .native import BROWSERS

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
    return name == app or (name == "explorer" and app in _FILES)


def _change(name, windows, blocked, cancelled, valid, iconic, send, restore) -> ActionResult:
    active = next((w for w in windows if w.active), None)
    matches = [w for w in windows if _matches(name, w.name)] if name else ([active] if active else [])
    if not matches:
        return ActionResult(False, f"No open {name or 'active'} window found.")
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
    state = iconic(target)
    if state is None or not valid(target) or (blocked and target is not active and not valid(active)) or cancelled():
        return ActionResult(False, "Window unavailable or task changed. No action taken.")
    desired_minimized = not restore
    if bool(state) == desired_minimized:
        detail = "is not minimized" if restore else "is already minimized"
        return ActionResult(True, data={"summary": f"{target.app} {detail}.", "already": True})
    if send(target):
        deadline = time.monotonic() + 0.6
        while not cancelled():
            observed = iconic(target)
            if observed is not None and bool(observed) == desired_minimized:
                verb = "Restored" if restore else "Minimized"
                return ActionResult(True, data={"summary": f"{verb} {target.app}."})
            if time.monotonic() >= deadline:
                break
            time.sleep(0.01)
    op = "restore" if restore else "minimize"
    return ActionResult(False, f"Couldn't confirm {op} for {target.app}.")


def _mac(name, blocked, cancelled, restore=False):
    import ApplicationServices as ax
    from AppKit import NSWorkspace

    if not ax.AXIsProcessTrusted():
        return ActionResult(False, "Allow Jester in System Settings → Privacy & Security → Accessibility.")
    ws = NSWorkspace.sharedWorkspace()

    def read(obj, attr):
        err, value = ax.AXUIElementCopyAttributeValue(obj, attr, None)
        return None if err else value

    front = ws.frontmostApplication()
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
        if ws.frontmostApplication() != front:
            return False
        if w.active and read(ax.AXUIElementCreateApplication(front.processIdentifier()), "AXFocusedWindow") != w.handle:
            return False
        return not blocked or str(read(w.handle, "AXTitle") or "") == w.title

    return _change(name, windows, blocked, cancelled, valid,
                     lambda w: read(w.handle, "AXMinimized"),
                     lambda w: ax.AXUIElementSetAttributeValue(w.handle, "AXMinimized", not restore) == 0, restore)


def _x11(name, blocked, cancelled, restore=False):
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" and not os.environ.get("JESTER_VIRTUAL"):
        return ActionResult(False, "Wayland restricts window control. Local window control needs an X11 session.")
    from Xlib import X, Xutil
    from Xlib.display import Display
    from Xlib.protocol.event import ClientMessage

    d = Display()
    try:
        root = d.screen().root
        atoms = {key: d.intern_atom(key) for key in ("_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING",
                                                     "_NET_WM_PID", "_NET_WM_NAME", "WM_CHANGE_STATE")}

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

        def iconic(w):
            state = w.handle.get_wm_state()
            if state is None or state.state not in (Xutil.NormalState, Xutil.IconicState):
                return None
            return state.state == Xutil.IconicState

        def send(w):
            if restore:
                w.handle.map()
                d.flush()
                return True
            event = ClientMessage(window=w.handle, client_type=atoms["WM_CHANGE_STATE"],
                                  data=(32, [Xutil.IconicState, 0, 0, 0, 0]))
            root.send_event(event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            d.flush()
            return True

        return _change(name, windows, blocked, cancelled, valid, iconic, send, restore)
    finally:
        d.close()


def run(command: tuple[str, str], blocked: list[str], cancelled: Callable[[], bool]) -> ActionResult:
    op, name = command
    if op != "minimize" and not (op == "restore" and name):
        return ActionResult(False, "Unsupported local window command.")
    return (_mac if sys.platform == "darwin" else _x11)(name, blocked, cancelled, restore=op == "restore")
