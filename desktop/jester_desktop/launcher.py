"""open_app: switch to a running app or start it, by name. Never goes through a shell.

The list of installed apps is read once at the start (warm()), so an app starts at once instead of being typed into the Start
menu or Spotlight; those stay as a last resort. Which one is meant: jester_core.apps. An app comes before a window that
merely has the word in its title ("How to use Chrome - Firefox"). It returns when the app's window is there, or after WINDOW_S."""
from __future__ import annotations

import configparser
import ctypes
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from jester_core import apps

log = logging.getLogger(__name__)

WINDOW_S = 4.0       # so long an app may take to show its window; then the next look finds out
BLIND_S = 0.8        # where the windows can't be listed
STRANGER_S = 0.3     # a new window that doesn't say it is this app's counts after this long
STALE_S = 30.0       # an app that isn't on a list older than this: it may be new


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


class Window(NamedTuple):
    id: int
    title: str
    app: str       # what the system calls the program: "chrome", "google-chrome Google-chrome"


@dataclass(frozen=True)
class App:
    name: str
    start: Callable[[], None]
    id: str = ""   # the name it has for the system


def _tail(title: str) -> str:
    """The app's name at the end of a title: "Untitled - Notepad"."""
    return re.split(r"\s[-–—|]\s", title)[-1]


def _belongs(w: Window, name: str, app: App | None) -> bool:
    """Is this a window of the app itself, not one that only talks about it?"""
    want = _norm(name)
    names = {want, *((_norm(app.name), _norm(app.id)) if app is not None else ())} - {""}
    programs = {_norm(p) for p in w.app.split()} | {_norm(p) for p in re.split(r"[\s.\-_]+", w.app)}
    if want in ("browser", "webbrowser", "internetbrowser"):
        return any(b in _norm(w.app) for b in _BROWSERS)
    return bool(names & programs) or _norm(_tail(w.title)) in names or _norm(w.title) == want


def _titled(name: str, open_now: list[Window], part: bool) -> Window | None:
    """A window that is called that: "Budget" in "Budget - Excel". part: the word is somewhere in its title or program."""
    want = _norm(name)
    for w in open_now:
        if want and any(want == _norm(p) for p in re.split(r"\s[-–—|]\s", w.title)):
            return w
    return next((w for w in open_now if want and (want in _norm(w.title) or want in _norm(w.app))), None) if part else None


class _Installed:
    """The installed apps. Reading them takes a moment (the Start menu has a few hundred), so it is done ahead."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._apps: list[App] = []
        self._at = -1e9
        self._from: Any = None

    def get(self, fresh: bool = False) -> list[App]:
        with self._lock:
            now, source = time.monotonic(), _source()
            if source != self._from or self._at < 0 or (fresh and now - self._at > STALE_S):
                try:
                    self._apps = _read_apps()
                except Exception:  # noqa: BLE001 - the Start menu's own search is still there
                    log.warning("couldn't list the installed apps", exc_info=True)
                self._at, self._from = time.monotonic(), source
            return self._apps

    def find(self, name: str) -> tuple[App, bool] | None:
        """(the app, is that its whole name?), if exactly one fits."""
        for fresh in (False, True):
            have = self.get(fresh)
            if (got := apps.choose(name, [a.name for a in have])) is not None:
                return have[got[0]], got[1]
        return None


_installed = _Installed()


def warm() -> None:
    """Read the installed apps now, in the background."""
    threading.Thread(target=_installed.get, name="jester-apps", daemon=True).start()


def installed_apps() -> list[App]:
    return _installed.get()


def find_app(name: str) -> tuple[App, bool] | None:
    return _installed.find(name)


def _source() -> Any:
    """Changes when apps come or go, where that is cheap to tell."""
    if sys.platform == "win32":
        return None
    dirs = _mac_dirs() if sys.platform == "darwin" else _desktop_dirs()
    return tuple((str(d), d.stat().st_mtime) for d in dirs)


def _read_apps() -> list[App]:
    if sys.platform == "win32":
        return _apps_windows()
    if sys.platform == "darwin":
        return [App(p.stem, lambda p=p: _open_path_mac(p), p.stem) for d in _mac_dirs() for p in sorted(d.glob("*.app"))]
    return _apps_linux()


def _popen(argv: list[str]) -> None:
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)


# ------------------------------------------------------------------ Linux

def _desktop_dirs() -> list[Path]:
    data = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    home = os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))
    dirs = [Path(home) / "applications"] + [Path(d) / "applications" for d in data]
    dirs.append(Path("/var/lib/flatpak/exports/share/applications"))
    dirs.append(Path.home() / ".local/share/flatpak/exports/share/applications")
    return [d for d in dirs if os.access(d, os.R_OK | os.X_OK) and os.path.isdir(d)]      # Path.is_dir fails on one that is somebody else's


def _entries() -> Iterator[tuple[Path, configparser.SectionProxy]]:
    """The apps in the menu."""
    for d in _desktop_dirs():
        for f in d.glob("*.desktop"):
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                e = cp["Desktop Entry"]
            except Exception:
                continue
            if e.get("NoDisplay", "false").lower() == "true" or e.get("Type", "Application") != "Application":
                continue
            yield f, e


def _argv(e: configparser.SectionProxy) -> list[str]:
    try:
        return [a for a in shlex.split(e.get("Exec", "")) if not (a.startswith("%") and len(a) == 2)]
    except ValueError:
        return []       # a quote without its end


def find_desktop_entry(name: str) -> tuple[str, list[str]] | None:
    """Best .desktop match for ``name``: (desktop id, Exec argv)."""
    want = _norm(name)
    best: tuple[int, str, list[str]] | None = None
    for f, e in _entries():
        score = 0
        for n in (e.get("Name", ""), e.get("GenericName", ""), f.stem):
            nn = _norm(n)
            if not nn:
                continue
            if nn == want:
                score = max(score, 3)
            elif nn.startswith(want) or want in nn:
                score = max(score, 2)
        if score and (best is None or score > best[0]):
            argv = _argv(e)
            if argv:
                best = (score, f.stem, argv)
    return (best[1], best[2]) if best else None


def installed(limit: int = 40) -> list[str]:
    """Names to choose from when the one asked for isn't there ("Calculator" may be called Galculator). No terminals:
    not finding an app is no reason to open one."""
    names = {e.get("Name", "").strip() for _, e in _entries()
             if "TerminalEmulator" not in e.get("Categories", "") and e.get("Terminal", "false").lower() != "true"}
    return sorted(names - {""}, key=str.lower)[:limit]


_BROWSERS = ("chrom", "firefox", "brave", "edge", "vivaldi", "opera", "librewolf", "epiphany", "falkon")


def _x_windows(front: int | None = None) -> list[Window] | None:
    """The open windows (X11), front first, minimised ones too, without Jester's own. front: bring this one to the front.
    None where they can't be listed (Wayland keeps them to itself; no window manager)."""
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" and not os.environ.get("JESTER_VIRTUAL"):
        return None
    try:
        from Xlib import X
        from Xlib.display import Display
        from Xlib.protocol.event import ClientMessage
        d = Display()
    except Exception:
        return None
    try:
        root, any_type = d.screen().root, X.AnyPropertyType
        if front is not None:
            msg = ClientMessage(window=d.create_resource_object("window", front), client_type=d.intern_atom("_NET_ACTIVE_WINDOW"),
                                data=(32, [2, X.CurrentTime, 0, 0, 0]))  # 2: as a taskbar would ask
            root.send_event(msg, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            d.sync()
        ids = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST_STACKING"), any_type)
        if ids is None:
            return None
        found: list[Window] = []
        for wid in reversed(ids.value):
            w = d.create_resource_object("window", int(wid))
            try:
                pid = w.get_full_property(d.intern_atom("_NET_WM_PID"), any_type)
                name = w.get_full_property(d.intern_atom("_NET_WM_NAME"), any_type)
                title = name.value.decode("utf-8", "replace") if name is not None else str(w.get_wm_name() or "")
                app = " ".join(w.get_wm_class() or ())
            except Exception:
                continue  # it just closed
            if title and not (pid is not None and pid.value[0] == os.getpid()):  # not Jester's own
                found.append(Window(int(wid), title, app))
        return found
    except Exception:
        log.debug("couldn't list the windows", exc_info=True)
        return None
    finally:
        d.close()


def _own_profile(argv: list[str]) -> list[str]:
    """On a worker's virtual screen a browser needs a profile of its own: with yours it would open a window on your
    screen, in the browser that is already running there."""
    base = os.environ.get("JESTER_VIRTUAL")
    if not base:
        return argv
    what = " ".join(argv).lower()
    if any(b in what for b in ("chrom", "brave", "edge", "vivaldi", "opera")):
        return [*argv, f"--user-data-dir={base}/chromium", "--no-first-run", "--no-default-browser-check",
                "--force-renderer-accessibility"]
    if "firefox" in what or "librewolf" in what:
        Path(base, "firefox").mkdir(exist_ok=True)
        return [*argv, "--no-remote", "--profile", f"{base}/firefox"]
    return argv


def _apps_linux() -> list[App]:
    out = []
    for f, e in _entries():
        argv = _argv(e)
        if argv and e.get("Name", "").strip():
            out.append(App(e["Name"].strip(), lambda did=f.stem, argv=argv: _start_linux(did, argv), e.get("StartupWMClass") or f.stem))
    return out


def _start_linux(did: str, argv: list[str]) -> None:
    if shutil.which("gtk-launch") and not os.environ.get("JESTER_VIRTUAL"):
        _popen(["gtk-launch", did])
    else:
        _popen(_own_profile(argv))


def _otherwise_linux(name: str, driver: Any) -> tuple[bool, str]:
    entry = find_desktop_entry(name)
    if entry:
        _start_linux(*entry)
        return True, f"started {entry[0]}"
    exe = shutil.which(name.lower()) or shutil.which(name)
    if exe:
        _popen(_own_profile([exe]))
        return True, f"started {Path(exe).name}"
    have, open_now = ", ".join(installed()), ", ".join(f"“{t[:60]}”" for t in windows()[:12])
    return False, (f"no app called “{name}” found" + (f". Open windows: {open_now}" if open_now else "")
                   + (f". Installed: {have}" if have else ""))


# ------------------------------------------------------------------ macOS

def _mac_dirs() -> list[Path]:
    dirs = [Path("/Applications"), Path("/System/Applications"), Path("/System/Applications/Utilities"), Path("/Applications/Utilities"),
            Path.home() / "Applications"]
    return [d for d in dirs if d.is_dir()]


def _open_path_mac(path: Path) -> None:
    subprocess.run(["open", str(path)], capture_output=True, timeout=5, check=True)


def _mac_windows() -> list[Window] | None:
    """Titles need a permission; the program and that there is a window do not."""
    try:
        import Quartz
        got = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0)
    except Exception:
        return None
    if got is None:
        return None
    return [Window(int(w["kCGWindowNumber"]), str(w.get("kCGWindowName") or w.get("kCGWindowOwnerName") or ""), str(w.get("kCGWindowOwnerName") or ""))
            for w in got if w.get("kCGWindowLayer") == 0 and w.get("kCGWindowOwnerPID") != os.getpid()]


def _otherwise_mac(name: str, driver: Any) -> tuple[bool, str]:
    r = subprocess.run(["open", "-a", name], capture_output=True, timeout=5)
    if r.returncode == 0:
        return True, "opened"
    if driver is not None:  # Spotlight
        driver.hotkey(["cmd", "space"])
        time.sleep(0.4)
        driver.type_text(name, submit=True)
        return True, "opened via Spotlight"
    return False, f"no app called “{name}” found"


# ------------------------------------------------------------------ Windows

_APPS_FOLDER = "shell:::{4234d49b-0245-4df3-b780-3893943456e1}"      # every app of the Start menu, Store apps too


def _apps_windows() -> list[App]:
    try:
        found = [App(n, lambda i=i: os.startfile("shell:AppsFolder\\" + i), Path(i).stem if i.lower().endswith(".exe") else "")  # type: ignore[attr-defined]
                 for n, i in _start_menu() if not re.match(r"(?i)https?:", i)]
        if found:
            return found
    except Exception:  # noqa: BLE001 - the shortcuts are most of it
        log.warning("couldn't read the list of apps, using the shortcuts", exc_info=True)
    roots = [Path(os.environ[v]) / r"Microsoft\Windows\Start Menu\Programs" for v in ("ProgramData", "APPDATA") if os.environ.get(v)]
    return [App(p.stem, lambda p=p: os.startfile(str(p))) for r in roots for p in sorted(r.rglob("*.lnk"))]  # type: ignore[attr-defined]


def _start_menu() -> list[tuple[str, str]]:
    """(name, id) of every app, through the shell's own list."""
    from ctypes import POINTER, byref, c_ulong, c_void_p, c_wchar_p

    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    comtypes.CoInitialize()

    class IShellItem(IUnknown):
        _iid_ = GUID("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")

    IShellItem._methods_ = [
        COMMETHOD([], HRESULT, "BindToHandler", (["in"], c_void_p, "ctx"), (["in"], POINTER(GUID), "handler"),
                  (["in"], POINTER(GUID), "iid"), (["in"], POINTER(c_void_p), "out")),
        COMMETHOD([], HRESULT, "GetParent", (["in"], POINTER(c_void_p), "out")),
        COMMETHOD([], HRESULT, "GetDisplayName", (["in"], c_ulong, "kind"), (["in"], POINTER(c_void_p), "out")),
        COMMETHOD([], HRESULT, "GetAttributes", (["in"], c_ulong, "mask"), (["in"], POINTER(c_ulong), "out")),
        COMMETHOD([], HRESULT, "Compare", (["in"], c_void_p, "other"), (["in"], c_ulong, "hint"), (["in"], c_void_p, "out"))]

    class IEnumShellItems(IUnknown):
        _iid_ = GUID("{70629033-E363-4A28-A567-0DB78006E6D7}")
        _methods_ = [COMMETHOD([], HRESULT, "Next", (["in"], c_ulong, "count"), (["in"], POINTER(POINTER(IShellItem)), "out"),
                               (["in"], POINTER(c_ulong), "fetched"))]

    ole = ctypes.WinDLL("ole32")  # type: ignore[attr-defined]
    ole.CoTaskMemFree.argtypes, ole.CoTaskMemFree.restype = [c_void_p], None

    def called(item: Any, kind: int) -> str:
        p = c_void_p()
        item.GetDisplayName(kind, byref(p))
        try:
            return ctypes.cast(p, c_wchar_p).value or ""
        finally:
            ole.CoTaskMemFree(p)

    folder = POINTER(IShellItem)()
    create = ctypes.WinDLL("shell32").SHCreateItemFromParsingName  # type: ignore[attr-defined]
    create.argtypes, create.restype = [c_wchar_p, c_void_p, POINTER(GUID), c_void_p], HRESULT
    create(_APPS_FOLDER, None, byref(IShellItem._iid_), byref(folder))
    items = POINTER(IEnumShellItems)()
    folder.BindToHandler(None, byref(GUID("{94F60519-2850-4924-AA5A-D15E84868039}")), byref(IEnumShellItems._iid_),
                         ctypes.cast(byref(items), POINTER(c_void_p)))
    out = []
    while True:
        item, n = POINTER(IShellItem)(), c_ulong()
        items.Next(1, byref(item), byref(n))
        if not n.value:
            return out
        try:
            out.append((called(item, 0), called(item, 0x80018001)))       # as shown, and as the folder knows it
        except OSError:
            continue


def _asleep(hwnd: int) -> bool:
    """Store apps keep a window that nobody can see after they are closed."""
    hidden = ctypes.c_int(0)
    ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 14, ctypes.byref(hidden), 4)  # type: ignore[attr-defined]
    return bool(hidden.value)


def _win_windows() -> list[Window] | None:
    from . import native
    try:
        return [Window(h, title, app) for h, app, title in native.windows() if not _asleep(h)]
    except Exception:
        log.debug("couldn't list the windows", exc_info=True)
        return None


def _front_windows(hwnd: int) -> None:
    """Bring it to the front. Windows lets only the program in front do that, or the one that had the last input. So this asks on the
    first one's behalf, and if that wasn't enough, after a key that no keyboard has and no program knows."""
    from . import native
    u, _ = native._win()

    def there(limit: float) -> bool:
        end = time.monotonic() + limit
        while u.GetForegroundWindow() != hwnd or u.IsIconic(hwnd):      # minimized, it can have the keyboard and still show nothing
            if time.monotonic() > end:
                return False
            time.sleep(0.01)
        return True
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)        # SW_RESTORE; a window that fills the screen stays that way
        if u.IsIconic(hwnd):
            native.show(hwnd, 9)     # one with administrator rights
            there(0.6)
    if u.GetForegroundWindow() == hwnd or u.SetForegroundWindow(hwnd) and there(0.1):
        return
    k = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    me, other = k.GetCurrentThreadId(), u.GetWindowThreadProcessId(u.GetForegroundWindow(), None)
    if other and other != me and u.AttachThreadInput(me, other, True):
        try:
            u.SetForegroundWindow(hwnd)
        finally:
            u.AttachThreadInput(me, other, False)
    if there(0.05):
        return
    for up in (0, 2):
        u.keybd_event(0xE8, 0, up, 0)            # an unassigned key, marked as not from your keyboard
    u.SetForegroundWindow(hwnd)
    log.info("the window in front didn't give its place away at first; now: %s", there(0.1))


def _otherwise_windows(name: str, driver: Any) -> tuple[bool, str]:
    if driver is not None:  # Start menu search
        driver.hotkey(["cmd"])
        time.sleep(0.5)
        driver.type_text(name)
        time.sleep(0.7)
        driver.hotkey(["enter"])
        return True, "opened via Start"
    return False, f"no app called “{name}” found"


# ------------------------------------------------------------------ all of them

def _list() -> list[Window] | None:
    """The open windows, front first; None where they can't be listed."""
    return _win_windows() if sys.platform == "win32" else _mac_windows() if sys.platform == "darwin" else _x_windows()


def bounds(ids: list[int]) -> dict[int, tuple[float, float, float, float]]:
    """Where these windows are (x, y, width, height, as the mouse counts). One that isn't to be seen now, or that can't be told, is left out."""
    try:
        return (_win_bounds if sys.platform == "win32" else _mac_bounds if sys.platform == "darwin" else _x_bounds)(ids)
    except Exception:
        log.debug("couldn't tell where the windows are", exc_info=True)
        return {}


def _win_bounds(ids: list[int]) -> dict[int, tuple[float, float, float, float]]:
    import ctypes

    from . import native
    dwm, out = ctypes.WinDLL("dwmapi"), {}  # type: ignore[attr-defined]
    for hwnd in ids:
        if native._win()[0].IsIconic(hwnd):
            continue
        r = (ctypes.c_long * 4)()           # without the invisible border for resizing, in which another window shows
        if dwm.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 9, ctypes.byref(r), 16):
            r = native._rect(hwnd)
        if r[2] > r[0] and r[3] > r[1]:
            out[hwnd] = (float(r[0]), float(r[1]), float(r[2] - r[0]), float(r[3] - r[1]))
    return out


def _mac_bounds(ids: list[int]) -> dict[int, tuple[float, float, float, float]]:
    import Quartz
    got = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0) or []
    return {int(w["kCGWindowNumber"]): (float(b["X"]), float(b["Y"]), float(b["Width"]), float(b["Height"]))
            for w in got if int(w["kCGWindowNumber"]) in ids and (b := w.get("kCGWindowBounds"))}


def _x_bounds(ids: list[int]) -> dict[int, tuple[float, float, float, float]]:
    from Xlib import X
    from Xlib.display import Display
    from Xlib.error import XError
    d, out = Display(), {}
    try:
        root, extents = d.screen().root, d.intern_atom("_NET_FRAME_EXTENTS")
        for wid in ids:
            try:
                w = d.create_resource_object("window", wid)
                if w.get_attributes().map_state != X.IsViewable:
                    continue
                g, at = w.get_geometry(), w.translate_coords(root, 0, 0)
                edge = w.get_full_property(extents, X.AnyPropertyType)
                left, right, top, bottom = edge.value[:4] if edge is not None and len(edge.value) >= 4 else (0, 0, 0, 0)
                # translate_coords gives the root's origin as the window sees it
                out[wid] = (float(-at.x - left), float(-at.y - top), float(g.width + left + right), float(g.height + top + bottom))
            except XError:
                continue                    # it just closed
    finally:
        d.close()
    return out


def _front_mac(w: Window) -> None:
    """Give this program the keyboard. `open` alone raises its window, but while Jester itself is the active program it may stay that."""
    import Quartz
    from AppKit import NSRunningApplication
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue

    from .a11y.ax import front_app
    got = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, w.id) or []
    pid = next((int(x["kCGWindowOwnerPID"]) for x in got), 0)
    if not pid:
        return

    def there(limit: float) -> bool:
        end = time.monotonic() + limit
        while (now := front_app()) is None or now.processIdentifier() != pid:
            if time.monotonic() > end:
                return False
            time.sleep(0.02)
        return True
    end = time.monotonic() + 2
    while not there(0.1):                  # one that has only just started doesn't take it yet
        if time.monotonic() > end:
            log.info("the program in front didn't give its place away")
            return
        AXUIElementSetAttributeValue(AXUIElementCreateApplication(pid), "AXFrontmost", True)
        if not there(0.15) and (app := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)) is not None:
            app.activateWithOptions_(2)


def _to_front(w: Window) -> None:
    if sys.platform == "win32":
        _front_windows(w.id)
    elif sys.platform == "darwin":
        _front_mac(w)
    else:
        _x_windows(front=w.id)


def in_front() -> Window | None:
    """The window in front, without Jester's own. One without a name if none is open, None if they can't be listed."""
    now = _list()
    return None if now is None else now[0] if now else Window(0, "", "")


def with_keyboard() -> Window | None:
    """The window that gets what is typed now. in_front() is not that: it leaves out Jester's own and can be a minimised one.
    One without a name where Jester itself or nothing has the keyboard, None where that can't be told."""
    nobody = Window(0, "", "")
    if sys.platform == "win32":
        from . import native
        from .a11y.uia import _window_info
        hwnd = native._win()[0].GetForegroundWindow()
        if not hwnd or native._pid(hwnd) == os.getpid():
            return nobody
        app, title = _window_info(hwnd)
        return Window(hwnd, title, app)
    if sys.platform == "darwin":
        from .a11y.ax import front_app
        front = front_app()
        if front is None or front.processIdentifier() == os.getpid():
            return nobody
        return Window(0, "", str(front.localizedName() or ""))
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" and not os.environ.get("JESTER_VIRTUAL"):
        return None
    from Xlib import X
    from Xlib.display import Display
    from Xlib.error import ConnectionClosedError, DisplayError, XError
    try:
        d = Display()
    except (DisplayError, ConnectionClosedError):
        return None                       # the screen's server is starting again or gone
    try:
        got = d.screen().root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType)
        if got is None:
            return None                   # no window manager that says
        if not got.value or not got.value[0]:
            return nobody
        w = d.create_resource_object("window", int(got.value[0]))
        pid = w.get_full_property(d.intern_atom("_NET_WM_PID"), X.AnyPropertyType)
        if pid is not None and pid.value[0] == os.getpid():
            return nobody
        name = w.get_full_property(d.intern_atom("_NET_WM_NAME"), X.AnyPropertyType)
        title = name.value.decode("utf-8", "replace") if name is not None else str(w.get_wm_name() or "")
        return Window(int(got.value[0]), title, " ".join(w.get_wm_class() or ()))
    except XError:
        return nobody                     # it just closed
    finally:
        d.close()


def mine_at(x: float, y: float) -> bool:
    """Would a click there land on one of Jester's own windows: a question to you, a setting, a report? False too where that can't be told."""
    try:
        if sys.platform == "win32":
            from ctypes import wintypes as w

            from . import native
            return bool(native._pid(native._win()[0].WindowFromPoint(w.POINT(round(x), round(y)))) == os.getpid())
        if sys.platform == "darwin":
            import Quartz
            for got in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0) or ():
                b = got.get("kCGWindowBounds") or {}
                # Layers from 20 on are the menu bar, the Dock and Jester's bar, which makes room by itself.
                if got.get("kCGWindowLayer", 0) < 20 and 0 <= x - b.get("X", 0) < b.get("Width", 0) and 0 <= y - b.get("Y", 0) < b.get("Height", 0):
                    return bool(got.get("kCGWindowOwnerPID") == os.getpid())
            return False
        from Xlib import X
        from Xlib.display import Display
        d = Display()
        try:
            root, pid = d.screen().root, d.intern_atom("_NET_WM_PID")
            w = root
            while w := w.translate_coords(root, round(x), round(y)).child:       # the window manager's frame, then what is in it
                got = w.get_full_property(pid, X.AnyPropertyType)
                if got is not None:
                    return bool(got.value[0] == os.getpid())
            return False
        finally:
            d.close()
    except Exception:
        log.debug("couldn't see whose window is there", exc_info=True)
        return False


def windows(go_to: str | None = None) -> list[str]:
    """Titles of the open windows, front first, minimised ones too. With `go_to` (a title or an app, or part of one) the
    first that fits comes to the front, and only its title is returned."""
    now = _list() or []
    if go_to is None:
        return [w.title for w in now]
    w = next((w for w in now if _belongs(w, go_to, None)), None) or _titled(go_to, now, part=True)
    if w is None:
        return []
    _to_front(w)
    return [w.title]


def _choose(name: str, open_now: list[Window]) -> Window | App | None:
    """The app's own window, the app by its whole name, a window that is called that, an app by part of its name, and last
    a window with the word somewhere in its title."""
    found = find_app(name)
    app = found[0] if found else None
    if w := next((w for w in open_now if _belongs(w, name, app)), None):
        return w
    if found and found[1]:
        return app
    return _titled(name, open_now, part=False) or app or _titled(name, open_now, part=True)


def _wait(name: str, app: App | None, before: list[Window] | None, cancelled: Callable[[], bool], limit: float) -> bool:
    """Until its window is there: a new one, or one it already had that came to the front."""
    if before is None:
        time.sleep(min(BLIND_S, limit))
        return False
    had, first, end = {w.id for w in before}, before[0].id if before else 0, time.monotonic() + limit
    strange: dict[int, float] = {}
    while time.monotonic() < end and not cancelled():
        now = _list() or []
        new = [w for w in now if w.id not in had]
        came = now[:1] if now and now[0].id != first else []
        at = time.monotonic()
        w = next((w for w in (*new, *came) if _belongs(w, name, app)), None) or \
            next((w for w in new if at - strange.setdefault(w.id, at) >= STRANGER_S), None)
        if w is not None:
            if sys.platform in ("win32", "darwin"):
                _to_front(w)               # it was started from behind the window you were in
            return True
        time.sleep(0.03)
    return False


def open_app(name: str, driver: Any = None, limit: float = WINDOW_S) -> tuple[bool, str]:
    """Open it, and return when its window is there. driver: the keyboard, for the Start menu or Spotlight as a last resort."""
    name = " ".join((name or "").split())  # it may be typed in the Start menu: a line break would press Enter there
    if not name:
        return False, "no app name"
    cancelled = getattr(driver, "cancelled", None) or (lambda: False)
    try:
        before = _list()
        got = _choose(name, before or [])
        if isinstance(got, Window):
            _to_front(got)
            end = time.monotonic() + 0.4
            while time.monotonic() < end and (now := _list()) and now[0].id != got.id:
                time.sleep(0.03)
            return True, "switched"
        if got is not None:
            try:
                got.start()
                there = _wait(name, got, before, cancelled, limit)
                return True, f"started {got.name}" + ("" if there or before is None else ", but its window isn't there yet")
            except (OSError, subprocess.SubprocessError):
                log.warning("couldn't start %s directly", got.name, exc_info=True)
        otherwise = {"win32": _otherwise_windows, "darwin": _otherwise_mac}.get(sys.platform, _otherwise_linux)
        ok, msg = otherwise(name, driver)
        if ok:
            _wait(name, None, before, cancelled, limit)
        return ok, msg
    except Exception as e:
        log.debug("open_app failed", exc_info=True)
        return False, str(e)[:200]


# ------------------------------------------------------------------ opened too soon

UNDO_S = 30.0        # later than this it is yours


class Opening(NamedTuple):
    """What an early open_app changed, to put it back."""

    front: Window | None     # what you were in
    came: Window | None      # the app's new window; None: it had one, which came to the front
    at: float


def open_for_now(name: str) -> tuple[bool, str, Opening | None]:
    """open_app, and how to undo it. None: that can't be told, so it stays."""
    before = _list() if sys.platform != "darwin" else None
    ok, msg = open_app(name)
    if not ok or before is None:
        return ok, msg, None
    now, had = _list() or [], {w.id for w in before}
    new = [w for w in now if w.id not in had]
    if len(new) > 1 or (new and now[0].id != new[0].id):
        return ok, msg, None                 # which of them is it? Better leave them all
    return ok, msg, Opening(before[0] if before else None, new[0] if new else None, time.monotonic())


def put_back(o: Opening) -> str:
    """"closed": its new window is gone again. "back": you are in the window you were in. "": it was left alone, because you
    went on in another window, or it wants to ask you something first."""
    now = _list() or []
    if not now or time.monotonic() - o.at > UNDO_S:
        return ""
    if o.came is None:
        if o.front is None or not any(w.id == o.front.id and w.app == o.front.app for w in now):
            return ""
        if now[0].id != o.front.id:
            _to_front(o.front)
        return "back"
    if now[0].id != o.came.id or now[0].app != o.came.app:
        return ""
    _ask_to_close(o.came)
    end = time.monotonic() + 2.0
    while time.monotonic() < end:
        if not any(w.id == o.came.id for w in _list() or []):
            return "closed"
        time.sleep(0.05)
    return ""


def _ask_to_close(w: Window) -> None:
    """As its own X button would: the program may still ask you to save."""
    if sys.platform == "win32":
        from . import native
        native._win()[0].PostMessageW(w.id, 0x0010, 0, 0)         # WM_CLOSE
        return
    from Xlib import X
    from Xlib.display import Display
    from Xlib.protocol.event import ClientMessage
    d = Display()
    try:
        msg = ClientMessage(window=d.create_resource_object("window", w.id), client_type=d.intern_atom("_NET_CLOSE_WINDOW"),
                            data=(32, [X.CurrentTime, 2, 0, 0, 0]))
        d.screen().root.send_event(msg, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        d.sync()
    finally:
        d.close()


# ------------------------------------------------------------------ a search, handed to the browser

# What a browser is called -> its program on Windows. There all but Firefox take "? words" as a search with your own search engine.
_PROGRAMS = {"chrome": "chrome.exe", "chromium": "chromium.exe", "edge": "msedge.exe", "msedge": "msedge.exe", "brave": "brave.exe",
             "vivaldi": "vivaldi.exe", "firefox": "firefox.exe", "librewolf": "librewolf.exe"}


def _search_argv(name: str, open_now: list[Window]) -> tuple[str, list[str]] | None:
    """(which browser, how to start it), by its name, or "browser": the one that is open, else your default one."""
    known = [k for k in _PROGRAMS if k in apps.words(name)]
    if not known and not {"browser", "sbrowser"}.isdisjoint(apps.words(name)):
        known = [k for w in open_now for k in _PROGRAMS if k in _norm(w.app)][:1] or _default_browser()
    if len(known) != 1:
        return None
    if sys.platform == "win32":
        exe = _program(_PROGRAMS[known[0]])
        return (known[0], [exe]) if exe else None
    if sys.platform == "darwin" or known[0] not in ("firefox", "librewolf"):        # Chrome's "? words" is for Windows alone
        return None
    entry = find_desktop_entry(name if known[0] in apps.words(name) else known[0])
    return (known[0], _own_profile(entry[1])) if entry and known[0] in _norm(entry[0] + entry[1][0]) else None


def _program(exe: str) -> str | None:
    """Where Windows says this program is."""
    import winreg  # type: ignore[import-not-found,unused-ignore]

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):  # type: ignore[attr-defined]
        try:
            path = str(winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}")).strip('" ')  # type: ignore[attr-defined]
        except OSError:
            continue
        if path and Path(path).name.lower() == exe and Path(path).is_file():
            return path
    return None


def _default_browser() -> list[str]:
    if sys.platform != "win32":
        return []
    import winreg  # type: ignore[import-not-found,unused-ignore]

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:  # type: ignore[attr-defined]
            which = str(winreg.QueryValueEx(k, "ProgId")[0]).lower()  # type: ignore[attr-defined]
    except OSError:
        return []
    return [k for k in ("chrome", "msedge", "brave", "vivaldi", "firefox", "librewolf") if which.startswith(k)]


def search(name: str, query: str, cancelled: Callable[[], bool] = lambda: False, limit: float = WINDOW_S) -> tuple[bool, str] | None:
    """Open the results for these words in this browser, as if you had typed them into its address bar: it starts if it has to, and
    nothing in front of the bar is in the way. (is its window in front?, its name). None: not possible here; nothing was done."""
    query = " ".join(query.split())
    before = _list()
    how = _search_argv(name, before or []) if query else None
    if how is None or before is None:
        return None
    which, argv = how
    # One argument, never read as an option: it begins with "?", or comes right after --search.
    _popen([*argv, "--search", query] if which in ("firefox", "librewolf") else [*argv, f"? {query}"])
    return _comes_to_front(which, cancelled, limit), which


_MAC_BROWSERS = {"chrome": "Google Chrome", "chromium": "Chromium", "edge": "Microsoft Edge", "msedge": "Microsoft Edge", "brave": "Brave Browser",
                 "vivaldi": "Vivaldi", "firefox": "Firefox", "safari": "Safari"}


def open_url(url: str, name: str = "", cancelled: Callable[[], bool] = lambda: False, limit: float = WINDOW_S) -> tuple[bool, str] | None:
    """Open this http(s) address in the browser of that name, or in the one you use. (is a browser in front?, its name). None: nothing
    was done. The address is one argument and begins with http, so no program takes it for an option."""
    if not url.lower().startswith(("http://", "https://")):
        return None
    known = [k for k in _MAC_BROWSERS if k in apps.words(name)]
    if name and len(known) != 1 or len(known) > 1:
        return None
    which = known[0] if known else ""
    if sys.platform == "win32":
        if which:
            exe = _program(_PROGRAMS.get(which, ""))
            if exe is None:
                return None
            _popen([exe, url])
        else:
            os.startfile(url)  # type: ignore[attr-defined]  # noqa: S606
    elif sys.platform == "darwin":
        _popen(["open", *(["-a", _MAC_BROWSERS[which]] if which else []), url])
    elif which:
        entry = find_desktop_entry(name)
        if entry is None or which not in _norm(entry[0] + entry[1][0]):
            return None
        _popen([*_own_profile(entry[1]), url])
    else:
        opener = shutil.which("xdg-open")
        if opener is None:
            return None
        _popen([opener, url])
    if _list() is None:
        return True, which
    return _comes_to_front(which, cancelled, limit), which


def _comes_to_front(which: str, cancelled: Callable[[], bool], limit: float) -> bool:
    """Wait for that browser's window ("": any browser's), and bring it forward when it is there behind another."""
    def fits(w: Window) -> bool:
        return which in _norm(w.app) if which else any(k in _norm(w.app) for k in _MAC_BROWSERS)
    end, seen = time.monotonic() + limit, None
    while time.monotonic() < end and not cancelled():
        now = _list() or []
        if now and fits(now[0]):
            return True
        mine = next((w for w in now if fits(w)), None)
        if mine is not None:
            seen = seen or time.monotonic()
            if time.monotonic() - seen > STRANGER_S:      # it is there, behind another window
                _to_front(mine)
        time.sleep(0.03)
    return False
