"""Windows accessibility through UI Automation (comtypes, MIT).

One FindAllBuildCache call fetches every on-screen control of the foreground window with the
properties we need, so the whole snapshot is a single cross-process round trip.
Bounding rectangles are physical pixels, the same space mss and pynput use (Jester is
per-monitor DPI aware).
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from typing import Any

from . import Node, Snapshot, Timer

log = logging.getLogger(__name__)

P_BOUNDS, P_CTYPE, P_NAME, P_FOCUS, P_ENABLED, P_AUTOID = 30001, 30003, 30005, 30008, 30010, 30011
P_HELP, P_PASSWORD, P_OFFSCREEN, P_VALUE, P_SELECTED, P_TOGGLE = 30013, 30019, 30022, 30045, 30079, 30086
P_VALUE_READONLY = 30046

CTYPE = {
    50000: "button", 50002: "checkbox", 50003: "combo_box", 50004: "text_field", 50005: "link",
    50006: "image", 50007: "list_item", 50011: "menu_item", 50013: "radio", 50015: "slider",
    50016: "text_field", 50019: "tab", 50020: "text", 50024: "list_item", 50029: "list_item",
    50031: "button", 50035: "button",
}
EDIT = 50004
PROPS = (P_BOUNDS, P_CTYPE, P_NAME, P_FOCUS, P_ENABLED, P_AUTOID, P_HELP, P_PASSWORD, P_VALUE, P_SELECTED,
         P_TOGGLE, P_VALUE_READONLY)


def _window_info(hwnd: int) -> tuple[str, str]:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    app = ""
    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    h = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        try:
            size = wintypes.DWORD(1024)
            path = ctypes.create_unicode_buffer(1024)
            if k32.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size)):
                app = path.value.rsplit("\\", 1)[-1].removesuffix(".exe").removesuffix(".EXE")
        finally:
            k32.CloseHandle(h)
    return app, buf.value


def _behind(hwnd: int) -> int:
    """The window that a small box in front belongs to, if you can still use it: Chrome's "Restore pages?" takes the keyboard, and
    without this the whole browser would seem to be gone. 0: none, or it waits for the box (a real dialog)."""
    u = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
    u.GetWindow.restype, u.GetWindow.argtypes = ctypes.c_void_p, [ctypes.c_void_p, wintypes.UINT]
    for f in (u.IsWindowVisible, u.IsWindowEnabled, u.IsIconic):
        f.argtypes = [ctypes.c_void_p]
    owner = u.GetWindow(hwnd, 4)                              # GW_OWNER
    return owner if owner and u.IsWindowVisible(owner) and u.IsWindowEnabled(owner) and not u.IsIconic(owner) else 0


def uncovered(nodes: list[Node], box: tuple[float, float, float, float]) -> list[Node]:
    """Without what the box in front covers: a click there would hit the box."""
    x, y, w, h = box
    return [n for n in nodes if not (x <= n.bounds[0] + n.bounds[2] / 2 < x + w and y <= n.bounds[1] + n.bounds[3] / 2 < y + h)]


SLOW_MS = 6000           # with patient=False, a program that doesn't answer in this time isn't waited for


class UiaBackend:
    name = "uia"

    def __init__(self, patient: bool = True) -> None:
        self._patient = patient
        import comtypes.client  # noqa: F401
        self._uia: Any = None
        self._mod: Any = None

    def _client(self) -> Any:
        if self._uia is None:
            import comtypes
            import comtypes.client
            comtypes.CoInitialize()
            self._mod = comtypes.client.GetModule("UIAutomationCore.dll")
            if not self._patient:
                try:                              # CUIAutomation8 (Windows 8 and later) has a time limit you can set
                    two = comtypes.client.CreateObject("{e22ad333-b25f-460c-83d0-0581107395c9}", interface=self._mod.IUIAutomation2)
                    two.ConnectionTimeout = two.TransactionTimeout = SLOW_MS
                    self._uia = two
                except Exception:  # noqa: BLE001 - then its own limit holds, 20 s
                    log.debug("no time limit for UI Automation", exc_info=True)
            if self._uia is None:
                self._uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}",
                                                         interface=self._mod.IUIAutomation)
            self._cache = self._uia.CreateCacheRequest()
            for p in PROPS:
                self._cache.AddProperty(p)
            onscreen = self._uia.CreatePropertyCondition(P_OFFSCREEN, False)
            self._cond = self._uia.CreateAndCondition(onscreen, self._uia.ControlViewCondition)
        return self._uia

    def snapshot(self, max_nodes: int = 3000, budget_s: float = 0.8) -> Snapshot | None:
        timer = Timer(budget_s)
        try:
            uia = self._client()
            hwnd = ctypes.windll.user32.GetForegroundWindow()  # type: ignore[attr-defined]
            if not hwnd:
                return Snapshot(ms=timer.ms)
            owner = _behind(hwnd)
            app, title = _window_info(owner or hwnd)
            root = uia.ElementFromHandle(hwnd)
            nodes = self._read(root, timer, max_nodes)
            if owner:
                r = root.CurrentBoundingRectangle
                nodes += uncovered(self._read(uia.ElementFromHandle(owner), timer, max_nodes),
                                   (r.left, r.top, r.right - r.left, r.bottom - r.top))
        except Exception as e:
            log.debug("UIA snapshot failed: %s", e)
            return None
        return Snapshot(nodes, app, title, timer.ms)

    def _read(self, root: Any, timer: Timer, max_nodes: int) -> list[Node]:
        found = root.FindAllBuildCache(4, self._cond, self._cache)  # TreeScope_Descendants
        nodes: list[Node] = []
        for i in range(min(found.Length, max_nodes)):
            if timer.over:
                break
            try:
                n = self._node(found.GetElement(i))
            except Exception:
                continue
            if n:
                nodes.append(n)
        return nodes

    def _node(self, el: Any) -> Node | None:
        def get(pid: int) -> Any:
            return el.GetCachedPropertyValue(pid)

        ctype = int(get(P_CTYPE) or 0)
        role = CTYPE.get(ctype)
        if role is None:
            return None
        rect = get(P_BOUNDS)  # (left, top, width, height)
        if not rect or len(rect) < 4 or rect[2] <= 0 or rect[3] <= 0:
            return None
        password = bool(get(P_PASSWORD))
        value = "" if password else str(get(P_VALUE) or "")
        toggle = get(P_TOGGLE)
        checked = None if role not in ("checkbox", "radio", "switch") and toggle in (None, 2) else toggle == 1
        if role == "radio":
            checked = bool(get(P_SELECTED))
        editable = ctype == EDIT and not bool(get(P_VALUE_READONLY))
        return Node(role=role, bounds=(float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])),
                    name=str(get(P_NAME) or ""), value=value, description=str(get(P_HELP) or ""),
                    enabled=bool(get(P_ENABLED)), focused=bool(get(P_FOCUS)), editable=editable or role == "text_field",
                    checked=checked, password=password, selected=bool(get(P_SELECTED)),
                    native_id=str(get(P_AUTOID) or ""))
