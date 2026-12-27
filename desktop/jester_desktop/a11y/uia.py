"""Windows accessibility through UI Automation (comtypes, MIT).

One ElementFromHandleBuildCache call fetches every on-screen control of the foreground window with the
properties we need, so the whole snapshot is a single cross-process round trip.
Bounding rectangles are physical pixels, the same space mss and pynput use (Jester is
per-monitor DPI aware).
"""
from __future__ import annotations

import ctypes
import logging
import threading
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
_making = threading.Lock()                       # comtypes writes the wrappers for UI Automation the first time: one thread at a time


def warm() -> None:
    """Load UI Automation now, so the first task doesn't wait for it. No window is read. Any thread; its client is thrown away."""
    import comtypes
    try:
        UiaBackend()._client()
    except Exception:  # noqa: BLE001 - then the first look does it, as before
        log.debug("couldn't load UI Automation early", exc_info=True)
    finally:
        comtypes.CoUninitialize()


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
            with _making:
                self._mod = comtypes.client.GetModule("UIAutomationCore.dll")
            try:                                  # CUIAutomation8 (Windows 8 and later) reads the same window in less time
                two = comtypes.client.CreateObject("{e22ad333-b25f-460c-83d0-0581107395c9}", interface=self._mod.IUIAutomation2)
                if not self._patient:             # and has a time limit you can set; its own is 20 s
                    two.ConnectionTimeout = two.TransactionTimeout = SLOW_MS
                self._uia = two
            except Exception:  # noqa: BLE001
                log.debug("no CUIAutomation8, using the first one", exc_info=True)
                self._uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}",
                                                         interface=self._mod.IUIAutomation)
            self._cache = self._uia.CreateCacheRequest()
            for p in PROPS:
                self._cache.AddProperty(p)
            onscreen = self._uia.CreatePropertyCondition(P_OFFSCREEN, False)
            self._cond = self._uia.CreateAndCondition(onscreen, self._uia.ControlViewCondition)
            self._tree = self._cache.Clone()
            self._tree.TreeScope, self._tree.TreeFilter = 7, self._cond      # the window and everything in it that is on screen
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
            nodes, root = self._read(uia, hwnd, budget_s, max_nodes)
            if owner:
                r = root.CurrentBoundingRectangle
                nodes += uncovered(self._read(uia, owner, budget_s, max_nodes)[0], (r.left, r.top, r.right - r.left, r.bottom - r.top))
        except Exception as e:
            log.debug("UIA snapshot failed: %s", e)
            return None
        return Snapshot(nodes, app, title, timer.ms)

    def _all(self, uia: Any, hwnd: int, max_nodes: int) -> tuple[list[Any], Any]:
        """(up to max_nodes on-screen controls in the window, parents before children; the window), in one round trip."""
        try:
            root = uia.ElementFromHandleBuildCache(hwnd, self._tree)
            out: list[Any] = []

            def below(parent: Any) -> None:
                if len(out) >= max_nodes:
                    return
                kids = parent.GetCachedChildren()
                for i in range(kids.Length if kids else 0):
                    kid = kids.GetElement(i)
                    out.append(kid)
                    below(kid)
                    if len(out) >= max_nodes:
                        return
            below(root)
            if out or max_nodes <= 0:
                return out, root
        except Exception:  # noqa: BLE001 - some window can't be handed over whole: ask for its controls one level down
            log.debug("couldn't read the window as a tree", exc_info=True)
        root = uia.ElementFromHandle(hwnd)
        found = root.FindAllBuildCache(4, self._cond, self._cache)  # TreeScope_Descendants
        return [found.GetElement(i) for i in range(min(found.Length, max_nodes))], root

    def _read(self, uia: Any, hwnd: int, budget_s: float, max_nodes: int) -> tuple[list[Node], Any]:
        found, root = self._all(uia, hwnd, max_nodes)
        # The limit is for reading what has arrived. Counted from before the call, a window that took longer than the limit
        # to answer (the first look on a slow computer) gave no controls at all, after all that waiting.
        timer = Timer(budget_s)
        nodes: list[Node] = []
        for el in found:
            if timer.over:
                break
            try:
                n = self._node(el)
            except Exception:
                continue
            if n:
                nodes.append(n)
        return nodes, root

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
