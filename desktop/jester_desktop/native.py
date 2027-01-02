"""A background task in a Windows program that is already open: "in the background, in Notepad, write the shopping list".

Buttons are pressed and fields are filled through UI Automation, the interface screen readers use, and the picture comes from the
window itself. So the mouse, the keyboard and the window in front stay yours, also when that program is behind others. What it
can't do: anything a program offers only to a mouse or keyboard (canvases, games, drag and drop, shortcuts) and programs that
run as administrator. Such a step fails with that reason, and the task can be done in front instead.
"""
from __future__ import annotations

import ctypes
import logging
import re
import sys
import time
from typing import Any

from jester_core.datatypes import ActionResult, Element, Observation

from . import a11y
from .a11y.uia import SLOW_MS
from .capture import Monitor, ScreenMap

log = logging.getLogger(__name__)

BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "chromium", "librewolf", "iexplore"}      # these have tabs
INVOKE, VALUE, SCROLL, EXPAND, ITEM, TOGGLE, LEGACY = 10000, 10002, 10004, 10005, 10010, 10015, 10018
RUNTIME_ID = 30000
UNSURE = "it didn't answer in time, so it isn't known whether this worked. Look before you try again"


def _friendly(app: str, title: str) -> set[str]:
    """What people call it: the program's file name, and the end of its title ("Untitled - Notepad")."""
    tail = re.split(r"\s[-–—]\s", title)[-1].strip()
    return {n.casefold() for n in (app, tail) if len(n) >= 3 and n.casefold() not in ("applicationframehost", "explorer")}


def called(app: str, title: str) -> str:
    """The name to tell others: for a Store program the one in its title ("Calculator"), not that of the frame it runs in. X11 has two
    for each window, most often the same one twice."""
    words = app.split()
    if (half := len(words) // 2) and [w.casefold() for w in words[:half]] == [w.casefold() for w in words[half:]]:
        return " ".join(words[half:])
    return re.split(r"\s[-–—]\s", title)[-1].strip() or app if app.casefold() == "applicationframehost" else app


def is_desktop(app: str, title: str) -> bool:
    """Windows calls it a window of its Explorer; on a Mac it is the Finder without a window."""
    return app.casefold() == "explorer" and title == "Program Manager" or sys.platform == "darwin" and app == "Finder" and not title


def pick(text: str, windows: list[tuple[int, str, str]]) -> tuple[int, str, str] | None:
    """(window, its name, the task) if the words start with an open program: "in Notepad, write …"."""
    m = re.match(r"^(?:in|with|using|on) (?:the |my )?(.+)$", text.strip(), re.I | re.S)
    if m is None:
        return None
    rest = m[1]
    names = sorted(((n, hwnd) for hwnd, app, title in windows if app.casefold() not in BROWSERS for n in _friendly(app, title)),
                   key=lambda x: -len(x[0]))          # the longest name first; windows come front to back
    for name, hwnd in names:
        if rest.casefold().startswith(name):
            after = re.match(r"^(?: app| window| program)?(?:\s*[,:]\s*|\s+)(\S.*)$", rest[len(name):], re.I | re.S)
            if after:
                return hwnd, rest[: len(name)], after[1].strip()
    return None


def wanted(text: str) -> tuple[int, str, str] | None:
    if sys.platform != "win32":
        return None
    try:
        return pick(text, windows())
    except Exception:  # noqa: BLE001 - then it is a task for the browser tab
        log.debug("couldn't list the windows", exc_info=True)
        return None


# ------------------------------------------------------------------------------ Windows itself

_dlls: Any = None


def _win() -> Any:
    from ctypes import wintypes as w

    global _dlls
    if _dlls is not None:
        return _dlls
    # Libraries of our own: what is said about their arguments here must not change what others in this program do with them.
    u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")  # type: ignore[attr-defined]
    H = ctypes.c_void_p
    for f, res, args in (
            (u.WindowFromPoint, H, [w.POINT]),
            (u.GetWindowDC, H, [H]), (u.ReleaseDC, ctypes.c_int, [H, H]), (u.PrintWindow, w.BOOL, [H, H, w.UINT]),
            (u.GetWindowRect, w.BOOL, [H, ctypes.POINTER(w.RECT)]), (u.IsWindow, w.BOOL, [H]), (u.IsWindowEnabled, w.BOOL, [H]), (u.IsIconic, w.BOOL, [H]),
            (u.ShowWindowAsync, w.BOOL, [H, ctypes.c_int]), (u.IsZoomed, w.BOOL, [H]),
            (u.IsWindowVisible, w.BOOL, [H]), (u.ShowWindow, w.BOOL, [H, ctypes.c_int]), (u.GetForegroundWindow, H, []),
            (u.SetForegroundWindow, w.BOOL, [H]), (u.GetWindow, H, [H, w.UINT]), (u.GetParent, H, [H]), (u.GetDlgCtrlID, ctypes.c_int, [H]), (u.GetWindowLongW, ctypes.c_long, [H, ctypes.c_int]), (u.GetClassNameW, ctypes.c_int, [H, w.LPWSTR, ctypes.c_int]),
            (u.SetWindowPos, w.BOOL, [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]),
            (u.GetWindowThreadProcessId, w.DWORD, [H, ctypes.POINTER(w.DWORD)]), (u.PostMessageW, w.BOOL, [H, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]),
            (u.SendMessageTimeoutW, ctypes.c_ssize_t, [H, w.UINT, ctypes.c_size_t, ctypes.c_void_p, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t)]),
            (g.CreateCompatibleDC, H, [H]), (g.CreateCompatibleBitmap, H, [H, ctypes.c_int, ctypes.c_int]), (g.SelectObject, H, [H, H]),
            (g.DeleteObject, w.BOOL, [H]), (g.DeleteDC, w.BOOL, [H]),
            (g.GetDIBits, ctypes.c_int, [H, H, w.UINT, w.UINT, H, H, w.UINT])):
        f.restype, f.argtypes = res, args
    _dlls = u, g
    return _dlls


def input_process(position: tuple[int, int] | None) -> int:
    """Route a key to the foreground process and a pointer event to the window under it."""
    from ctypes import wintypes as w
    u, _ = _win()
    hwnd = u.GetForegroundWindow() if position is None else u.WindowFromPoint(w.POINT(*position))
    return _pid(hwnd) if hwnd else 0


def _top_level() -> list[int]:
    from ctypes import wintypes as w

    u, _ = _win()
    out: list[int] = []
    PROC = ctypes.WINFUNCTYPE(w.BOOL, ctypes.c_void_p, ctypes.c_void_p)  # type: ignore[attr-defined]

    def one(h: int, _: Any) -> bool:
        if u.IsWindowVisible(h):
            out.append(int(h))
        return True
    u.EnumWindows(PROC(one), None)
    return out


def windows() -> list[tuple[int, str, str]]:
    """The open programs, front to back: (window, program, title)."""
    import os

    from .a11y.uia import _window_info
    out = []
    for h in _top_level():
        app, title = _window_info(h)
        if title and _pid(h) != os.getpid():
            out.append((h, app, title))
    return out


def named(hwnd: int) -> tuple[str, str]:
    from .a11y.uia import _window_info
    return _window_info(hwnd)


def _pid(hwnd: int) -> int:
    from ctypes import wintypes as w
    pid = w.DWORD()
    _win()[0].GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    _win()[0].GetClassNameW(hwnd, buf, 128)
    return buf.value


_asks: Any = None


def above(hwnd: int) -> bool:
    """Does it run with more rights than Jester (Task Manager, an installer)? Windows then shows it, and quietly drops every click, key and most
    requests Jester sends. Asked with a message of Jester's own that no program knows: Windows says whether it would arrive."""
    global _asks
    if sys.platform != "win32" or not hwnd:
        return False
    if _asks is None:
        from ctypes import wintypes as w
        u = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        u.PostMessageW.argtypes, u.PostMessageW.restype = [ctypes.c_void_p, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t], w.BOOL
        _asks = u, u.RegisterWindowMessageW("Jester.MayI")
    u, word = _asks
    return bool(word) and not u.PostMessageW(hwnd, word, 0, 0) and ctypes.get_last_error() == 5         # type: ignore[attr-defined]


def barred(at: tuple[float, float] | None = None) -> str:
    """Why a click at this place, or a key, would be lost. Empty: it would arrive."""
    if sys.platform != "win32":
        return ""
    from ctypes import wintypes as w
    u = _win()[0]
    for hwnd in (u.GetForegroundWindow(), *([u.WindowFromPoint(w.POINT(round(at[0]), round(at[1])))] if at is not None else [])):
        if above(hwnd):
            return f"{called(*named(hwnd)) or 'This program'} {ABOVE} The user has to do this step there themselves, or bring another window to the front first"
    return ""


ABOVE = "runs with administrator rights, and Windows doesn't let Jester click or type there."
RAISE = ("If the user wants Jester to work in such windows, only they can allow it: close Jester and open it with “Run as administrator”. "
         "Programs that Jester opens then have these rights too, so it is for this one job.")


def raised() -> bool:
    """Did you start Jester itself with administrator rights?"""
    try:
        return bool(ctypes.WinDLL("shell32").IsUserAnAdmin())  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return False


_SYSTEM = {3: 0xF030, 6: 0xF020, 7: 0xF020, 9: 0xF120}      # SC_MAXIMIZE, SC_MINIMIZE, SC_RESTORE


def show(hwnd: int, how: int) -> None:
    """ShowWindowAsync, and for a window with more rights what its own title bar sends: that is let through."""
    u = _win()[0]
    u.ShowWindowAsync(hwnd, how)
    if above(hwnd):
        u.PostMessageW(hwnd, 0x0112, _SYSTEM[how], 0)


def _rect(hwnd: int) -> tuple[int, int, int, int]:
    from ctypes import wintypes as w
    r = w.RECT()
    _win()[0].GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def picture(hwnd: int) -> Any:
    """What the window shows, also behind others. None if it can't be drawn."""
    from PIL import Image

    u, g = _win()
    x0, y0, x1, y1 = _rect(hwnd)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0 or w * h > 60_000_000:
        return None
    dc = u.GetWindowDC(hwnd)
    mem = g.CreateCompatibleDC(dc)
    bmp = g.CreateCompatibleBitmap(dc, w, h)
    old = g.SelectObject(mem, bmp)
    try:
        if not u.PrintWindow(hwnd, mem, 2):              # 2: also what the graphics card drew
            return None
        g.SelectObject(mem, old)
        head = ctypes.create_string_buffer(40)           # BITMAPINFOHEADER: 32 bits per pixel, top row first
        import struct
        struct.pack_into("<IiiHHIIiiII", head, 0, 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not g.GetDIBits(mem, bmp, 0, h, buf, head, 0):
            return None
        return Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1)
    finally:
        g.SelectObject(mem, old)
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        u.ReleaseDC(hwnd, dc)


class WindowDevice:
    """The loop's device for one program: its window, and the dialogs and menus it opens."""

    platform = "window"

    def __init__(self, hwnd: int, name: str, max_elements: int = 150) -> None:
        self.hwnd, self.name, self.max_elements = hwnd, name, max_elements
        self.pid = _pid(hwnd)
        self._input_epoch = self._observed_epoch = 0
        self._uia: Any = None
        self._els: dict[int, Element] = {}
        self._live: dict[str, Any] = {}                  # native id -> the control itself

    # ---------------------------------------------------------------- see

    def _owns_window(self) -> bool:
        return bool(self.pid and _win()[0].IsWindow(self.hwnd) and _pid(self.hwnd) == self.pid)

    def _reader(self) -> Any:
        if self._uia is None:
            from .a11y.uia import UiaBackend

            self._uia = UiaBackend(patient=False)
            self._uia._client()
            self._uia._cache.AddProperty(RUNTIME_ID)
        return self._uia

    def _windows(self) -> list[int]:
        """The program's window, then what it opened over it: dialogs (owned by it) and menus."""
        u, _ = _win()
        extra = []
        for h in _top_level():
            if h == self.hwnd or _pid(h) != self.pid:
                continue
            owner = u.GetWindow(h, 4)
            if _class(h) == "#32768" or (owner and int(owner) == self.hwnd) or (owner and int(owner) in extra):
                extra.append(h)
        if extra and not u.IsWindowEnabled(self.hwnd):   # a dialog that must be answered first: the rest doesn't even answer
            extra = [h for h in extra if u.IsWindowEnabled(h)][:1] or extra[:1]
            return extra
        return [self.hwnd, *reversed(extra)]             # the front one last

    def interrupt(self) -> None:
        self._input_epoch += 1

    def observe(self) -> Observation:
        self._observed_epoch = self._input_epoch
        from PIL import Image

        u, _ = _win()
        now = time.time()
        if not self._owns_window():
            self._els, self._live = {}, {}
            return Observation("window", 800, 600, [], now, self.name, f"({self.name} was closed)")
        if u.IsIconic(self.hwnd):                        # a minimised window shows nothing: open it behind the others
            u.ShowWindow(self.hwnd, 4)                   # without the keyboard
            u.SetWindowPos(self.hwnd, 1, 0, 0, 0, 0, 0x0013)
            time.sleep(0.3)
        wins = self._windows()
        rects = [_rect(h) for h in wins]
        left, top = min(r[0] for r in rects), min(r[1] for r in rects)
        w, h = max(r[2] for r in rects) - left, max(r[3] for r in rects) - top
        image = Image.new("RGB", (max(1, w), max(1, h)), (32, 32, 32))
        for win, r in zip(wins, rects):
            part = picture(win)
            if part is not None:
                image.paste(part, (r[0] - left, r[1] - top))
        smap = ScreenMap(Monitor(1, left, top, max(1, w), max(1, h)), max(1, w), max(1, h))
        nodes, self._live = [], {}
        from .a11y.uia import _window_info
        app, title = _window_info(wins[-1])
        try:
            reader = self._reader()
            for win in wins:
                found = reader._uia.ElementFromHandle(win).FindAllBuildCache(4, reader._cond, reader._cache)
                for i in range(min(found.Length, 1500)):
                    el = found.GetElement(i)
                    n = reader._node(el)
                    if n is None:
                        continue
                    n.native_id = "w:" + ".".join(map(str, el.GetCachedPropertyValue(RUNTIME_ID) or ()))
                    self._live[n.native_id] = el
                    nodes.append(n)
        except Exception as e:  # noqa: BLE001 - a program that hangs, or one that runs as administrator
            log.debug("couldn't read %s: %s", self.name, e)
            title = f"{title} (its buttons can't be read)"
        els = a11y.to_elements(a11y.Snapshot(nodes, app, title), smap, self.max_elements)
        self._els = {e.id: e for e in els}
        return Observation("window", image.width, image.height, els, now, app or self.name, title, a11y_available=bool(els), image=image)

    # ---------------------------------------------------------------- act

    def line_breaks(self, action: dict[str, Any]) -> str:
        return "text"                                    # put in as text, without any key

    def _target(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> Element | None:
        t = action.get("target")
        if isinstance(t, dict) and t.get("element") in self._els:
            return self._els[t["element"]]
        if "target" in points:
            x, y = points["target"]
            here = [e for e in self._els.values() if e.bounds[0] <= x < e.bounds[0] + e.bounds[2] and e.bounds[1] <= y < e.bounds[1] + e.bounds[3]]
            return min(here, key=lambda e: e.bounds[2] * e.bounds[3], default=None)
        return None

    def _pattern(self, el: Any, pid: int, kind: str) -> Any:
        try:
            p = el.GetCurrentPattern(pid)
            return p.QueryInterface(getattr(self._uia._mod, kind)) if p else None
        except Exception:  # noqa: BLE001 - it doesn't offer this
            return None

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        if not self._owns_window():
            return ActionResult(False, "The original window closed or changed owner.")
        name = action["action"]
        e = self._target(action, points)
        if e is None and name == "type":
            e = next((x for x in self._els.values() if x.focused and x.editable), None)
            if e is None:
                return ActionResult(False, "say which field to type in (target): the keyboard isn't used in the background")
        if e is None and name != "scroll":
            return ActionResult(False, "that isn't in the window now; look again")
        el = self._live.get(e.native_id) if e is not None else None
        if e is not None and el is None:
            return ActionResult(False, "that isn't in the window now; look again")
        u, _ = _win()
        front, wins = u.GetForegroundWindow(), self._windows()
        if self._observed_epoch != self._input_epoch:
            return ActionResult(False, "You used this program. Read the window again before acting.")
        t0 = time.monotonic()
        try:
            if name == "click":
                r = self._click(el, action)
            elif name == "type":
                r = self._type(el, action)
            elif name == "scroll":
                r = self._scroll(el, action)
            else:
                r = ActionResult(False, f"{name} doesn't work in the background")
        except Exception as x:  # noqa: BLE001 - COM errors have many faces
            log.debug("%s failed", name, exc_info=True)
            slow = time.monotonic() - t0 > SLOW_MS / 1000 * 0.8
            # A button that opens a question often answers only once the question is closed. It was pressed all the same.
            r = ActionResult(True) if self._windows() != wins else \
                ActionResult(False, UNSURE if slow else f"{self.name} refused it ({type(x).__name__})")
        now = u.GetForegroundWindow()
        if front and now and now != front and _pid(now) == self.pid:
            u.SetForegroundWindow(front)                 # it pushed itself to the front: that place is yours
        return r

    def _click(self, el: Any, action: dict[str, Any]) -> ActionResult:
        if action.get("button", "left") != "left" or int(action.get("count", 1) or 1) > 1:
            return ActionResult(False, "only plain clicks work in the background")
        if self._post_click(int(el.CurrentNativeWindowHandle or 0)):
            return ActionResult(True)
        if (p := self._pattern(el, INVOKE, "IUIAutomationInvokePattern")) is not None:
            p.Invoke()
        elif (p := self._pattern(el, TOGGLE, "IUIAutomationTogglePattern")) is not None:
            p.Toggle()
        elif (p := self._pattern(el, ITEM, "IUIAutomationSelectionItemPattern")) is not None:
            p.Select()
        elif (p := self._pattern(el, EXPAND, "IUIAutomationExpandCollapsePattern")) is not None:
            p.Collapse() if p.CurrentExpandCollapseState == 1 else p.Expand()
        elif (p := self._pattern(el, LEGACY, "IUIAutomationLegacyIAccessiblePattern")) is not None and p.CurrentDefaultAction:
            p.DoDefaultAction()
        else:
            return ActionResult(False, "this can only be pressed with the mouse, not in the background")
        return ActionResult(True)

    @staticmethod
    def _post_click(hwnd: int) -> bool:
        """A classic push button is told "you were pressed" by message, which returns at once. Through UI Automation a button that
        opens a question answers only when the question is closed, and until then the program can't be read either."""
        u, _ = _win()
        name = _class(hwnd).lower() if hwnd else ""
        if "button" not in name or u.GetWindowLongW(hwnd, -16) & 0x0F not in (0, 1, 0x0B):      # push, default, drawn by the program
            return False
        if name.startswith("windowsforms"):
            return bool(u.PostMessageW(hwnd, 0xF5, 0, 0))                                        # BM_CLICK: its own "click"
        parent = u.GetParent(hwnd)
        return bool(parent and u.PostMessageW(parent, 0x111, u.GetDlgCtrlID(hwnd) & 0xFFFF, hwnd))   # WM_COMMAND, BN_CLICKED

    def _type(self, el: Any, action: dict[str, Any]) -> ActionResult:
        text, clear = str(action.get("text") or ""), bool(action.get("clear"))
        hwnd = int(el.CurrentNativeWindowHandle or 0)
        if text or clear:
            p = self._pattern(el, VALUE, "IUIAutomationValuePattern")
            if "edit" in _class(hwnd).lower() if hwnd else False:
                self._edit(hwnd, text, clear)            # keeps the rest of a long text, and its formatting
            elif p is not None and not p.CurrentIsReadOnly:
                p.SetValue(text if clear else (p.CurrentValue or "") + text)
            else:
                return ActionResult(False, "this field only takes the keyboard, so not in the background")
        if action.get("submit"):
            if not hwnd:
                return ActionResult(False, "Enter can't be pressed here in the background" + (", but the text is in" if text else "")
                                    + ": press the button for it instead")
            u, _ = _win()
            u.PostMessageW(hwnd, 0x100, 0x0D, 0x1C0001)
            u.PostMessageW(hwnd, 0x101, 0x0D, -0x3FE3FFFF)
        return ActionResult(True)

    @staticmethod
    def _edit(hwnd: int, text: str, clear: bool) -> None:
        """A classic text box: select its end (or all of it) and put the text there."""
        u, _ = _win()
        got = ctypes.c_size_t()

        def send(msg: int, a: int, b: Any) -> None:
            if not u.SendMessageTimeoutW(hwnd, msg, a, b, 0x0002, SLOW_MS, ctypes.byref(got)):
                raise TimeoutError
        n = 0x7FFFFFFF
        send(0xB1, 0 if clear else n, ctypes.c_void_p(-1 if clear else n))                    # EM_SETSEL
        send(0xC2, 1, ctypes.cast(ctypes.c_wchar_p(re.sub(r"\r?\n", "\r\n", text)), ctypes.c_void_p))   # EM_REPLACESEL

    def _scroll(self, el: Any, action: dict[str, Any]) -> ActionResult:
        reader = self._reader()
        walker = reader._uia.ControlViewWalker
        p = None
        for _ in range(12):                              # the thing itself, or what it is in
            if el is None:
                break
            p = self._pattern(el, SCROLL, "IUIAutomationScrollPattern")
            if p is not None:
                break
            el = walker.GetParentElement(el)
        if p is None:
            root = reader._uia.ElementFromHandle(self._windows()[-1])
            found = root.FindFirst(4, reader._uia.CreatePropertyCondition(30034, True))      # something that can be scrolled
            p = self._pattern(found, SCROLL, "IUIAutomationScrollPattern") if found else None
        if p is None:
            return ActionResult(False, "nothing here can be scrolled in the background")
        way = action.get("direction", "down")
        across = way in ("left", "right")
        before = p.CurrentHorizontalScrollPercent if across else p.CurrentVerticalScrollPercent
        for _ in range(max(1, min(10, int(action.get("amount", 3) or 3)))):
            step = 4 if way in ("down", "right") else 1
            p.Scroll(step if across else 2, 2 if across else step)
        after = p.CurrentHorizontalScrollPercent if across else p.CurrentVerticalScrollPercent
        return ActionResult(True) if after != before else ActionResult(False, "it doesn't scroll any further")

    # ---------------------------------------------------------------- for you

    def show(self) -> None:
        """Bring it to the front (you pressed the button)."""
        if self._owns_window():
            _win()[0].SetForegroundWindow(self.hwnd)

    def close(self) -> None:
        """Let go of the program's controls, in the thread that asked for them: Windows wants that."""
        self._els, self._live, self._uia = {}, {}, None
