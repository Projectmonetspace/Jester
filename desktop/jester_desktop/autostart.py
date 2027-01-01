"""Start Jester when you sign in, so schedules and hands-free are there. Off until you turn it on.

Windows: a value under HKEY_CURRENT_USER\\...\\Run. macOS: a LaunchAgent. Linux: ~/.config/autostart.
Only for your own user; nothing needs administrator rights.
"""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

NAME = "Jester"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command() -> list[str]:
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        app = exe.with_name("Jester" + exe.suffix)      # not the terminal version, which would open a window
        return [str(app if app.exists() else exe), "app"]
    windowless = exe.with_name("pythonw.exe")
    return [str(windowless if windowless.exists() else exe), "-m", "jester_desktop.cli", "app"]


def _file() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "LaunchAgents" / "dev.jester.desktop.plist"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "jester.desktop"


def enabled() -> bool:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
                winreg.QueryValueEx(k, NAME)
            return True
        except OSError:
            return False
    return _file().exists()


def _quote(arg: str) -> str:
    """For Exec= in a .desktop file."""
    for ch in '\\"`$':
        arg = arg.replace(ch, "\\" + ch)
    return '"' + arg.replace("\\", "\\\\").replace("%", "%%") + '"'


def turn(on: bool) -> None:
    """Raises OSError if it couldn't be changed."""
    argv = command()
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            if on:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(argv))
            elif enabled():
                winreg.DeleteValue(k, NAME)
        return
    f = _file()
    if not on:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        f.write_bytes(plistlib.dumps({"Label": "dev.jester.desktop", "ProgramArguments": argv, "RunAtLoad": True}))
    else:
        f.write_text("[Desktop Entry]\nType=Application\nName=Jester\nComment=Does tasks on your screen when you ask\n"
                     f"Exec={' '.join(map(_quote, argv))}\nX-GNOME-Autostart-Delay=5\n", encoding="utf-8")


def once(argv: list[str] | None) -> None:
    """One program for the next time you sign in, if the computer goes down in the middle of an update. None: not needed any more.
    Raises OSError if it couldn't be changed."""
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN + "Once") as k:
            if argv:
                winreg.SetValueEx(k, "!JesterUpdate", 0, winreg.REG_SZ, subprocess.list2cmdline(argv))      # "!": taken off after it ran, not before
            else:
                try:
                    winreg.DeleteValue(k, "!JesterUpdate")
                except FileNotFoundError:
                    pass
        return
    f = _file().with_name("dev.jester.update.plist" if sys.platform == "darwin" else "jester-update.desktop")
    if not argv:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        f.write_bytes(plistlib.dumps({"Label": "dev.jester.update", "ProgramArguments": argv, "RunAtLoad": True}))
    else:
        f.write_text(f"[Desktop Entry]\nType=Application\nName=Jester update\nNoDisplay=true\nExec={' '.join(map(_quote, argv))}\n", encoding="utf-8")
