"""A thin wrapper over the `adb` command-line tool.

Nothing is installed on the phone: every call is a stock `adb` command (screencap, uiautomator, input, am,
monkey, getevent). `adb shell` hands the device ONE string to its shell, so every argument is quoted here;
text the model wants typed goes through the same quoting.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

Runner = Callable[..., subprocess.CompletedProcess]


class AdbError(RuntimeError):
    pass


def find_adb() -> str | None:
    """Locate adb: $JESTER_ADB, PATH, then the usual Android SDK folders."""
    env = os.environ.get("JESTER_ADB")
    if env and Path(env).is_file():
        return env
    found = shutil.which("adb")
    if found:
        return found
    exe = "adb.exe" if os.name == "nt" else "adb"
    roots = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")]
    home = Path.home()
    if sys.platform == "darwin":
        roots.append(str(home / "Library/Android/sdk"))
    elif os.name == "nt":
        roots.append(str(Path(os.environ.get("LOCALAPPDATA", home / "AppData/Local")) / "Android/Sdk"))
    else:
        roots += [str(home / "Android/Sdk"), "/opt/android-sdk"]
    for r in roots:
        if r and (Path(r) / "platform-tools" / exe).is_file():
            return str(Path(r) / "platform-tools" / exe)
    return None


@dataclass
class DeviceInfo:
    serial: str
    state: str  # device | unauthorized | offline | ...
    model: str = ""

    @property
    def ready(self) -> bool:
        return self.state == "device"


def parse_devices(text: str) -> list[DeviceInfo]:
    out = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2 or line.startswith("*"):
            continue
        model = next((p.split(":", 1)[1] for p in parts[2:] if p.startswith("model:")), "")
        out.append(DeviceInfo(parts[0], parts[1], model.replace("_", " ")))
    return out


def pick_device(devices: list[DeviceInfo], serial: str | None = None) -> tuple[str | None, str]:
    """(serial, "") for the phone to drive, or (None, what to tell the person)."""
    def listing() -> str:
        return "\n".join(f"  {d.serial:<22} {d.state:<13} {d.model}" for d in devices)

    if serial:
        d = next((d for d in devices if d.serial == serial), None)
        if d is None:
            return None, f"No device {serial}. Connected:\n{listing() or '  (none)'}"
        devices = [d]
    if not devices:
        return None, ("No Android device found. Turn on USB debugging (Settings > About phone > tap Build number "
                      "7 times, then Settings > System > Developer options), plug the phone in, and accept the "
                      "prompt on its screen. Check with:  adb devices")
    ready = [d for d in devices if d.ready]
    if len(ready) == 1:
        return ready[0].serial, ""
    if len(ready) > 1:
        return None, f"Several devices are connected; pick one with --serial:\n{listing()}"
    d = devices[0]
    if d.state == "unauthorized":
        return None, (f"{d.serial} hasn't allowed this computer yet. Unlock the phone and tap Allow on the "
                      "“Allow USB debugging?” prompt (unplug and replug if it doesn't appear).")
    return None, f"{d.serial} is {d.state}. Replug it, or run  adb kill-server  and try again."


def remote(*args: str) -> str:
    """One command line for the device's shell, each argument quoted."""
    return " ".join(shlex.quote(str(a)) for a in args)


class Adb:
    def __init__(self, serial: str | None = None, adb: str | None = None, runner: Runner = subprocess.run):
        path = adb or find_adb()
        if not path:
            raise AdbError("adb not found. Install Android platform-tools, or set JESTER_ADB to the adb binary.")
        self.path = path
        self.serial = serial
        self.run_ = runner
        # Emulators without hardware acceleration can be 10-20x slower than a phone: JESTER_ADB_SLOW=10.
        try:
            self.slow = max(1.0, float(os.environ.get("JESTER_ADB_SLOW") or 1))
        except ValueError:
            self.slow = 1.0

    def _base(self) -> list[str]:
        return [self.path] + (["-s", self.serial] if self.serial else [])

    def _run(self, args: Sequence[str], timeout: float, binary: bool = False) -> subprocess.CompletedProcess:
        timeout *= self.slow
        try:
            # stdin=DEVNULL: `adb shell` forwards its stdin to the phone, which would eat the person's keystrokes.
            return self.run_(self._base() + list(args), capture_output=True, timeout=timeout, text=not binary,
                             stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as e:
            raise AdbError(f"adb {args[0]} timed out after {timeout:.0f}s") from e
        except OSError as e:
            raise AdbError(f"could not run adb: {e}") from e

    # ------------------------------------------------------------------ host side

    def devices(self) -> list[DeviceInfo]:
        p = self.run_([self.path, "devices", "-l"], capture_output=True, timeout=15, text=True,
                      stdin=subprocess.DEVNULL)
        return parse_devices(p.stdout or "")

    # ------------------------------------------------------------------ device side

    def shell(self, *args: str, timeout: float = 20) -> str:
        """Run one command on the device. Arguments are quoted, so they reach the command unchanged."""
        return self.sh(remote(*args), timeout=timeout)

    def sh(self, line: str, timeout: float = 20) -> str:
        """Run a command line that is already quoted (use remote() to build one)."""
        p = self._run(["shell", line], timeout)
        if p.returncode != 0:
            raise AdbError((p.stderr or p.stdout or f"exit {p.returncode}").strip()[:300])
        return p.stdout or ""

    def exec_out(self, *args: str, timeout: float = 20) -> bytes:
        p = self._run(["exec-out", remote(*args)], timeout, binary=True)
        if p.returncode != 0:
            raise AdbError((p.stderr or b"").decode("utf-8", "replace").strip()[:300] or f"exit {p.returncode}")
        return p.stdout or b""

    def popen(self, *args: str) -> subprocess.Popen:
        """A long-running device command (getevent) whose output is read line by line."""
        return subprocess.Popen(self._base() + ["shell", remote(*args)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def screencap(self) -> bytes:
        data = self.exec_out("screencap", "-p", timeout=20)
        if not data.startswith(b"\x89PNG"):
            raise AdbError("screencap returned no image (is the screen on and unlocked?)")
        return data

    def dump_ui(self) -> str:
        """The accessibility hierarchy as uiautomator XML."""
        out = self.exec_out("uiautomator", "dump", "/dev/tty", timeout=25).decode("utf-8", "replace")
        if "<hierarchy" not in out:
            # Some builds can't write to /dev/tty: dump to a file instead.
            path = "/data/local/tmp/jester-ui.xml"
            out = self.sh(f"{remote('uiautomator', 'dump', path)} >/dev/null && {remote('cat', path)}", timeout=25)
        start, end = out.find("<?xml"), out.rfind("</hierarchy>")
        if start < 0:
            start = out.find("<hierarchy")
        if start < 0 or end < 0:
            raise AdbError("uiautomator returned no hierarchy (the screen may be animating)")
        return out[start:end + len("</hierarchy>")]

    def prop(self, name: str) -> str:
        return self.shell("getprop", name, timeout=10).strip()
