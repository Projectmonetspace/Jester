"""open_app: switch to a running app or start it, by name. Never goes through a shell."""
from __future__ import annotations

import configparser
import ctypes
import logging
import os
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

log = logging.getLogger(__name__)


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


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
    return [d for d in dirs if d.is_dir()]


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
            argv = [a for a in shlex.split(e.get("Exec", "")) if not (a.startswith("%") and len(a) == 2)]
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


def windows(go_to: str | None = None) -> list[str]:
    """Titles of the open windows (X11), front first, minimised ones too. With `go_to` (a title or an app, or part of
    one) the first that fits comes to the front, and only its title is returned."""
    try:
        from Xlib import X
        from Xlib.display import Display
        from Xlib.protocol.event import ClientMessage
        d = Display()
    except Exception:
        return []
    try:
        root, any_type = d.screen().root, X.AnyPropertyType
        ids = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST_STACKING"), any_type)
        found: list[tuple[int, str, str]] = []
        for wid in reversed(ids.value if ids is not None else []):
            w = d.create_resource_object("window", int(wid))
            try:
                pid = w.get_full_property(d.intern_atom("_NET_WM_PID"), any_type)
                name = w.get_full_property(d.intern_atom("_NET_WM_NAME"), any_type)
                title = name.value.decode("utf-8", "replace") if name is not None else str(w.get_wm_name() or "")
                app = " ".join(w.get_wm_class() or ())
            except Exception:
                continue  # it just closed
            if title and not (pid is not None and pid.value[0] == os.getpid()):  # not Jester's own
                found.append((int(wid), title, app))
        if go_to is None:
            return [t for _, t, _ in found]
        want = _norm(go_to)
        apps = _BROWSERS if want in ("browser", "webbrowser", "internetbrowser") else (want,)
        for fits in (lambda t, a: want in _norm(t), lambda t, a: any(x in _norm(a) for x in apps)):
            for wid, title, app in found:
                if want and fits(title, app):
                    w = d.create_resource_object("window", wid)
                    msg = ClientMessage(window=w, client_type=d.intern_atom("_NET_ACTIVE_WINDOW"),
                                        data=(32, [2, X.CurrentTime, 0, 0, 0]))  # 2: as a taskbar would ask
                    root.send_event(msg, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
                    d.sync()
                    return [title]
        return []
    except Exception:
        log.debug("couldn't list the windows", exc_info=True)
        return []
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


def _open_linux(name: str) -> tuple[bool, str]:
    if windows(go_to=name):
        return True, "switched"
    entry = find_desktop_entry(name)
    if entry:
        did, argv = entry
        if shutil.which("gtk-launch") and not os.environ.get("JESTER_VIRTUAL"):
            _popen(["gtk-launch", did])
        else:
            _popen(_own_profile(argv))
        return True, f"started {did}"
    exe = shutil.which(name.lower()) or shutil.which(name)
    if exe:
        _popen(_own_profile([exe]))
        return True, f"started {Path(exe).name}"
    have, open_now = ", ".join(installed()), ", ".join(f"“{t[:60]}”" for t in windows()[:12])
    return False, (f"no app called “{name}” found" + (f". Open windows: {open_now}" if open_now else "")
                   + (f". Installed: {have}" if have else ""))


# ------------------------------------------------------------------ macOS

def _open_mac(name: str, driver: object | None) -> tuple[bool, str]:
    r = subprocess.run(["open", "-a", name], capture_output=True, timeout=5)
    if r.returncode == 0:
        return True, "opened"
    if driver is not None:  # Spotlight
        driver.hotkey(["cmd", "space"])  # type: ignore[attr-defined]
        time.sleep(0.4)
        driver.type_text(name, submit=True)  # type: ignore[attr-defined]
        return True, "opened via Spotlight"
    return False, f"no app called “{name}” found"


# ------------------------------------------------------------------ Windows

def _switch_windows(name: str) -> bool:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    want = name.lower()
    found: list[int] = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd: int, _l: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if want in buf.value.lower():
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(proto(cb), 0)
    if not found:
        return False
    hwnd = found[0]
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    return bool(user32.SetForegroundWindow(hwnd))


def _open_windows(name: str, driver: object | None) -> tuple[bool, str]:
    try:
        if _switch_windows(name):
            return True, "switched"
    except Exception:
        log.debug("window switch failed", exc_info=True)
    if driver is not None:  # Start menu search
        driver.hotkey(["cmd"])  # type: ignore[attr-defined]
        time.sleep(0.5)
        driver.type_text(name)  # type: ignore[attr-defined]
        time.sleep(0.7)
        driver.hotkey(["enter"])  # type: ignore[attr-defined]
        return True, "opened via Start"
    return False, f"no app called “{name}” found"


def open_app(name: str, driver: object | None = None) -> tuple[bool, str]:
    name = " ".join((name or "").split())  # it may be typed in the Start menu: a line break would press Enter there
    if not name:
        return False, "no app name"
    try:
        if sys.platform == "darwin":
            return _open_mac(name, driver)
        if sys.platform == "win32":
            return _open_windows(name, driver)
        return _open_linux(name)
    except Exception as e:
        log.debug("open_app failed", exc_info=True)
        return False, str(e)[:200]
