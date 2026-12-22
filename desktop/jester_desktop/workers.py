"""Workers: another screen Jester can use, so a task there leaves yours alone.

A worker is a small program, `jester worker`, that looks at one screen and uses its mouse and keyboard when told to.
Jester starts it with a command and talks to it over its input and output, one line of JSON each way:

    [workers.box]
    command = "ssh me@box jester worker --virtual"

- `--virtual` (Linux) makes a screen nobody sees, with its own window manager and its own browser profile, and takes
  it away at the end. On Linux with Xvfb installed, a worker called "virtual" on this computer is there already.
- Without it the worker uses the screen of the computer it runs on. Moving its mouse makes Jester wait, and Esc twice
  there stops the task.
- Only looking and acting happen in the worker. The models, your keys, the approvals, the spending limits and the log
  stay on this computer. There is no port to open and nothing to log in to besides what your command needs (ssh).

Over ssh, Windows and macOS don't let a program see the desktop, so a worker on another computer has to be Linux.
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import logging
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from jester_core.config import Config
from jester_core.datatypes import ActionResult, DeviceLost, Element, Observation

log = logging.getLogger(__name__)
PROTOCOL = 2                # 2: line breaks as Shift+Enter, Enter on its own
START_S = 40.0            # ssh, then a screen of its own
ANSWER_S = 45.0           # the worker may wait 20 s for someone to let go of its mouse
MAX_LINE = 60_000_000
VIRTUAL = "virtual"


# ------------------------------------------------------------------------------ the worker's side

class Virtual:
    """A screen of its own: Xvfb, a D-Bus session, a window manager. close() ends them, and every app on them."""

    def __init__(self, size: str = "1280x800") -> None:
        if not re.fullmatch(r"\d{3,4}x\d{3,4}", size):
            raise RuntimeError("the size looks like 1280x800")
        if not shutil.which("Xvfb"):
            raise RuntimeError("a virtual screen needs Xvfb (sudo apt install xvfb openbox)")
        self._procs: list[subprocess.Popen[Any]] = []
        self.profile = Path(tempfile.mkdtemp(prefix="jester-worker-"))
        try:
            self._start(size)
        except BaseException:
            self.close()
            raise

    def _spawn(self, argv: list[str], **kw: Any) -> subprocess.Popen[Any]:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, **kw)
        self._procs.append(p)
        return p

    def _start(self, size: str) -> None:
        r, w = os.pipe()
        try:
            self._spawn(["Xvfb", "-displayfd", str(w), "-screen", "0", f"{size}x24", "-nolisten", "tcp"],
                        stdout=subprocess.DEVNULL, pass_fds=(w,))
        finally:
            os.close(w)
        with os.fdopen(r) as f:
            number = f.readline().strip()       # Xvfb writes it once it is ready; nothing if it couldn't start
        if not number.isdigit():
            raise RuntimeError("the virtual screen didn't start")
        env = os.environ
        for k in ("WAYLAND_DISPLAY", "AT_SPI_BUS_ADDRESS", "DESKTOP_STARTUP_ID", "XAUTHORITY"):
            env.pop(k, None)
        env.update(DISPLAY=f":{number}", XDG_SESSION_TYPE="x11", GDK_BACKEND="x11", QT_QPA_PLATFORM="xcb",
                   QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1", JESTER_VIRTUAL=str(self.profile))
        if shutil.which("dbus-daemon"):         # apps opened here must not hand over to the ones on your own screen
            bus = self._spawn(["dbus-daemon", "--session", "--nofork", "--print-address=1"], stdout=subprocess.PIPE)
            env["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().decode().strip()  # type: ignore[union-attr]
            self._readable()
        wm = next((x for x in ("openbox", "xfwm4", "metacity", "marco", "icewm", "fluxbox", "matchbox-window-manager")
                   if shutil.which(x)), None)
        if wm:
            self._spawn([wm], stdout=subprocess.DEVNULL)
            time.sleep(0.4)
        else:
            log.warning("no window manager found (sudo apt install openbox): some apps may not get the keyboard")

    @staticmethod
    def _readable() -> None:
        """Tell apps on this screen that something reads them, as a screen reader would (browsers wait for that)."""
        try:
            from jeepney import DBusAddress, new_method_call
            from jeepney.io.blocking import open_dbus_connection
            with open_dbus_connection("SESSION") as bus:
                at = DBusAddress("/org/a11y/bus", bus_name="org.a11y.Bus", interface="org.freedesktop.DBus.Properties")
                for what in ("IsEnabled", "ScreenReaderEnabled"):
                    bus.send_and_get_reply(new_method_call(at, "Set", "ssv", ("org.a11y.Status", what, ("b", True))), timeout=5)
        except Exception as e:  # noqa: BLE001 - then it works from what it sees
            log.warning("apps on the virtual screen may not be readable: %s", e)

    def close(self) -> None:
        for p in reversed(self._procs):
            with contextlib.suppress(OSError):
                p.terminate()
        for p in self._procs:
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
        time.sleep(0.2)
        shutil.rmtree(self.profile, ignore_errors=True)


def _own_stdout() -> BinaryIO:
    """The pipe to Jester. Everything else that prints goes to the error output instead."""
    out = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return out  # type: ignore[return-value]


def serve(virtual: bool = False, size: str = "1280x800", max_elements: int = 150, device: Any = None,
          stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    """`jester worker`: do what comes in, until the other side hangs up."""
    out = stdout or _own_stdout()
    inp = stdin or sys.stdin.buffer
    lock = threading.Lock()

    def say(doc: dict[str, Any]) -> None:
        with lock, contextlib.suppress(OSError):
            out.write(json.dumps(doc).encode() + b"\n")

    def ended(*_: Any) -> None:
        raise SystemExit(0)             # so the virtual screen is taken away too

    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGHUP"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), ended)
    screen: Virtual | None = None
    guard = None
    try:
        try:
            if virtual:
                screen = Virtual(size)
            if device is None:
                from .device import DesktopDevice
                device = DesktopDevice({"pointer": "stay" if virtual else "share", "monitor": 1 if virtual else "active"},
                                       max_elements=max_elements)
                if not virtual:
                    from .guard import Guard, GuardCallbacks
                    guard = Guard(device.injected, GuardCallbacks(stop=lambda: say({"event": "stop"})))
                    guard.start()
            device.begin_task()
        except Exception as e:  # noqa: BLE001 - the other side shows it
            say({"jester": "worker", "protocol": PROTOCOL, "error": f"{e}"[:300] or type(e).__name__})
            return 1
        say({"jester": "worker", "protocol": PROTOCOL, "virtual": virtual})
        last = ""
        for line in iter(lambda: inp.readline(MAX_LINE), b""):
            try:
                msg = json.loads(line)
                do, mid = msg["do"], msg["id"]
            except (ValueError, KeyError, TypeError):
                continue
            try:
                if do == "observe":
                    obs = device.observe()
                    buf = io.BytesIO()
                    obs.image.convert("RGB").save(buf, "JPEG", quality=88)
                    picture = base64.b64encode(buf.getvalue()).decode()
                    data: dict[str, Any] = {"obs": obs.to_dict()}
                    if picture == last:
                        data["same"] = True
                    else:
                        data["image"] = last = picture
                elif do == "perform":
                    r = device.perform(msg["action"], {k: (int(p[0]), int(p[1])) for k, p in msg["points"].items()})
                    data = {"ok": r.ok, "error": r.error}
                else:
                    raise ValueError(f"unknown request {do!r}")
                say({"id": mid, "ok": True, "data": data})
            except Exception as e:  # noqa: BLE001
                log.exception("worker: %s failed", do)
                say({"id": mid, "ok": False, "error": f"{type(e).__name__}: {e}"[:300]})
        return 0
    finally:
        with contextlib.suppress(Exception):
            if device is not None:
                device.end_task()
        if guard is not None:
            guard.stop_listening()
        if screen is not None:
            screen.close()


# ------------------------------------------------------------------------------ Jester's side

class WorkerDevice:
    """A screen somewhere else, behind the same interface as your own."""

    platform = "desktop"

    def __init__(self, name: str, command: str | list[str], stop: Callable[[], None] = lambda: None) -> None:
        self.name = name
        self._stop = stop               # someone pressed Esc twice at the worker
        self._id = 0
        self._image: Any = None
        self._answers: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._said: deque[str] = deque(maxlen=6)
        argv: Any = command if isinstance(command, list) or os.name == "nt" else shlex.split(command)
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        try:
            self._p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       **flags)  # type: ignore[call-overload]
        except (OSError, ValueError) as e:
            raise DeviceLost(f"couldn't start the worker {name}: {e}") from None
        threading.Thread(target=self._read, name="jester-worker-out", daemon=True).start()
        threading.Thread(target=self._errors, name="jester-worker-err", daemon=True).start()
        try:
            hello = self._next(time.monotonic() + START_S)
            if hello.get("error"):
                raise DeviceLost(f"the worker {name} can't start: {hello['error']}")
            if hello.get("protocol") != PROTOCOL:
                raise DeviceLost(f"the worker {name} runs another version of Jester; update both to the same one")
        except BaseException:
            self.close()
            raise
        self.virtual = bool(hello.get("virtual"))

    def _read(self) -> None:
        for line in iter(lambda: self._p.stdout.readline(MAX_LINE), b""):  # type: ignore[union-attr]
            try:
                doc = json.loads(line)
            except ValueError:
                continue                # a login message, say
            if not isinstance(doc, dict):
                continue
            if doc.get("event") == "stop":
                self._stop()
            elif "id" in doc or doc.get("jester") == "worker":
                self._answers.put(doc)
        self._answers.put(None)

    def _errors(self) -> None:
        for line in iter(self._p.stderr.readline, b""):  # type: ignore[union-attr]
            text = line.decode("utf-8", "replace").strip()
            if text:
                self._said.append(text[:200])

    def _next(self, end: float) -> dict[str, Any]:
        try:
            doc = self._answers.get(timeout=max(0.1, end - time.monotonic()))
        except queue.Empty:
            raise DeviceLost(f"the worker {self.name} didn't answer in time") from None
        if doc is None:
            self._answers.put(None)
            time.sleep(0.1)             # its last words are still on their way
            why = f": {self._said[-1]}" if self._said else ""
            raise DeviceLost(f"the worker {self.name} is gone{why}")
        return doc

    def _ask(self, do: str, **args: Any) -> dict[str, Any]:
        self._id += 1
        try:
            self._p.stdin.write(json.dumps({"id": self._id, "do": do, **args}).encode() + b"\n")  # type: ignore[union-attr]
            self._p.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError):
            pass                        # _next says why it is gone
        end = time.monotonic() + ANSWER_S
        while True:
            doc = self._next(end)
            if doc.get("id") == self._id:
                break
        if not doc.get("ok"):
            raise RuntimeError(str(doc.get("error") or "it failed")[:300])
        return doc["data"]

    def observe(self) -> Observation:
        from PIL import Image

        data = self._ask("observe")
        if not data.get("same") or self._image is None:
            img = Image.open(io.BytesIO(base64.b64decode(data["image"])), formats=["JPEG"])
            img.load()
            self._image = img
        d = data["obs"]
        return Observation("desktop", self._image.width, self._image.height,
                           [Element.from_dict(e) for e in list(d["elements"])[:1000]], time.time(),
                           str(d.get("app") or ""), str(d.get("window_title") or ""),
                           bool(d.get("a11y_available", True)), self._image)

    def line_breaks(self, action: dict[str, Any]) -> str:
        return "shift"

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        try:
            r = self._ask("perform", action=action, points={k: list(v) for k, v in points.items()})
        except DeviceLost as e:
            return ActionResult(False, str(e))
        return ActionResult(bool(r["ok"]), str(r.get("error") or ""))

    def close(self) -> None:
        """Hang up: the worker lets go of its keys, takes a virtual screen away and ends."""
        with contextlib.suppress(OSError):
            self._p.stdin.close()  # type: ignore[union-attr]
        try:
            self._p.wait(8)
        except subprocess.TimeoutExpired:
            self._p.terminate()
            try:
                self._p.wait(3)
            except subprocess.TimeoutExpired:
                self._p.kill()
                self._p.wait()


# ------------------------------------------------------------------------------ which ones there are

def _self_command() -> list[str]:
    return [sys.executable, "worker"] if getattr(sys, "frozen", False) else \
        [sys.executable, "-m", "jester_desktop.cli", "worker"]


def available(cfg: Config) -> dict[str, str | list[str]]:
    """{name: command}: the ones in config.toml, and a virtual screen here where that can work."""
    out: dict[str, str | list[str]] = {}
    if sys.platform.startswith("linux") and shutil.which("Xvfb"):
        out[VIRTUAL] = [*_self_command(), "--virtual"]
    out.update({str(k).lower(): v["command"] for k, v in (cfg.workers or {}).items() if v.get("command")})
    return out


def wanted(text: str, cfg: Config) -> tuple[str, str] | None:
    """ "On box, …" / "on the virtual screen, …" → (worker, task)."""
    names = available(cfg)
    if not names:
        return None
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    m = re.match(rf"^(?:(?:hey |ok )?jester,? )?(?:please )?(?:on|use|using) (?:the |my )?({alt})"
                 r"(?: (?:screen|worker|computer|machine|server|display))?(?:,| to\b|:)? (?:please )?(.+)$", text.strip(), re.I)
    return (m[1].lower(), m[2].strip()) if m else None
