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


def find_desktop_entry(name: str) -> tuple[str, list[str]] | None:
    """Best .desktop match for ``name``: (desktop id, Exec argv)."""
    want = _norm(name)
    best: tuple[int, str, list[str]] | None = None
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
            names = [e.get("Name", ""), e.get("GenericName", ""), f.stem]
            score = 0
            for n in names:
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
    if shutil.which("wmctrl"):
        r = subprocess.run(["wmctrl", "-a", name], capture_output=True, timeout=3)
        if r.returncode == 0:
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
    return False, f"no app called “{name}” found"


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
    name = (name or "").strip()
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
