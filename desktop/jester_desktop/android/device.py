"""AdbDevice: an Android phone as a Device for the core loop, driven over plain adb.

The same actions as the Jester app's accessibility service, with the same meanings: tap, long_press, swipe
(a direction moves the finger 35% of the screen; from/to is a slow drag), type (appends unless clear, then
optional Enter), back, home, recents and open_app.
"""
from __future__ import annotations

import io
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from jester_core.datatypes import ActionResult, Element, Observation
from PIL import Image

from . import tree as uitree
from .adb import Adb, AdbError, remote

log = logging.getLogger("jester.android")

KEY = {"back": 4, "home": 3, "recents": 187, "enter": 66, "del": 67, "space": 62, "move_end": 123, "tab": 61}

# Common apps whose package names don't contain their everyday name.
APP_ALIASES = {
    "settings": ["com.android.settings"],
    "chrome": ["com.android.chrome"], "browser": ["com.android.chrome", "com.sec.android.app.sbrowser"],
    "camera": ["com.google.android.GoogleCamera", "com.android.camera2", "com.sec.android.app.camera", "com.android.camera"],
    "phone": ["com.google.android.dialer", "com.android.dialer", "com.samsung.android.dialer"],
    "dialer": ["com.google.android.dialer", "com.android.dialer"],
    "messages": ["com.google.android.apps.messaging", "com.samsung.android.messaging", "com.android.mms"],
    "sms": ["com.google.android.apps.messaging", "com.android.mms"],
    "gmail": ["com.google.android.gm"], "email": ["com.google.android.gm", "com.android.email"],
    "maps": ["com.google.android.apps.maps"], "youtube": ["com.google.android.youtube"],
    "play store": ["com.android.vending"], "photos": ["com.google.android.apps.photos"],
    "gallery": ["com.google.android.apps.photos", "com.sec.android.gallery3d", "com.android.gallery3d"],
    "calendar": ["com.google.android.calendar", "com.samsung.android.calendar"],
    "clock": ["com.google.android.deskclock", "com.android.deskclock", "com.sec.android.app.clockpackage"],
    "contacts": ["com.google.android.contacts", "com.android.contacts", "com.samsung.android.contacts"],
    "files": ["com.google.android.apps.nbu.files", "com.google.android.documentsui", "com.sec.android.app.myfiles"],
    "calculator": ["com.google.android.calculator", "com.android.calculator2", "com.sec.android.app.popupcalculator"],
    "whatsapp": ["com.whatsapp"], "instagram": ["com.instagram.android"], "spotify": ["com.spotify.music"],
}


class AdbDevice:
    platform = "android"

    def __init__(self, adb: Adb, max_elements: int = 800):
        self.adb = adb
        self.max_elements = max_elements
        self.elements: list[Element] = []
        self.size = (0, 0)
        self.timings: dict[str, float] = {}
        self._launchable: list[str] | None = None
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="adb")

    def close(self) -> None:
        self._pool.shutdown(wait=False)

    # ---------------------------------------------------------------- observe

    def observe(self) -> Observation:
        t0 = time.monotonic()
        shot = self._pool.submit(self.adb.screencap)
        dump = self._pool.submit(self.adb.dump_ui)
        image = Image.open(io.BytesIO(shot.result())).convert("RGB")
        t1 = time.monotonic()
        try:
            t = uitree.parse(dump.result(), self.max_elements)
            elements, app = t.elements, t.app
        except (AdbError, ValueError) as e:  # an animating screen, a secure window...
            log.debug("no accessibility tree: %s", e)
            elements, app = [], ""
        self.timings = {"grab_ms": (t1 - t0) * 1000, "a11y_ms": (time.monotonic() - t1) * 1000}
        self.elements = elements
        self.size = image.size
        return Observation(platform="android", width=image.width, height=image.height, elements=elements,
                           timestamp=time.time(), app=app, a11y_available=bool(elements), image=image)

    # ---------------------------------------------------------------- act

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        name = action.get("action")
        try:
            if name == "tap":
                x, y = points["target"]
                self.adb.shell("input", "tap", str(x), str(y))
            elif name == "long_press":
                x, y = points["target"]
                ms = int(action.get("ms") or 700)
                self.adb.shell("input", "swipe", str(x), str(y), str(x), str(y), str(ms))
            elif name == "swipe":
                return self._swipe(action, points)
            elif name == "type":
                return self._type(action, points)
            elif name in ("back", "home", "recents"):
                self._key(KEY[name])
            elif name == "open_app":
                return self._open_app(str(action.get("package") or ""), str(action.get("name") or ""))
            else:
                return ActionResult(False, f"{name} is not supported on Android")
        except AdbError as e:
            return ActionResult(False, str(e))
        except KeyError as e:
            return ActionResult(False, f"{name} needs {e.args[0]}")
        return ActionResult(True)

    def _key(self, *codes: int) -> None:
        self.adb.shell("input", "keyevent", *(str(c) for c in codes))

    def _swipe(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        ms = int(action.get("ms") or 300)
        if "from" in points and "to" in points:
            (x1, y1), (x2, y2) = points["from"], points["to"]
            ms = max(ms, 600)  # hold long enough that lists and launchers treat it as a drag
        else:
            w, h = self.size
            x1, y1 = points.get("target") or (w // 2, h // 2)
            dx, dy = int(w * 0.35), int(h * 0.35)
            d = action.get("direction")
            if d == "up":
                x2, y2 = x1, max(y1 - dy, h // 12)
            elif d == "down":
                x2, y2 = x1, min(y1 + dy, h - h // 12)
            elif d == "left":
                x2, y2 = max(x1 - dx, w // 20), y1
            elif d == "right":
                x2, y2 = min(x1 + dx, w - w // 20), y1
            else:
                return ActionResult(False, "swipe needs a direction, or from and to")
        self.adb.shell("input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))
        return ActionResult(True)

    def _field(self, action: dict[str, Any]) -> Element | None:
        target = action.get("target")
        if isinstance(target, dict) and isinstance(target.get("element"), int):
            el = next((e for e in self.elements if e.id == target["element"]), None)
            if el is not None:
                return el
        return next((e for e in self.elements if e.focused and e.editable), None)

    def _type(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        text = str(action.get("text") or "")
        if not text.isascii():
            return ActionResult(False, "adb can only type plain ASCII text; type this part yourself, or write it without accents")
        field = self._field(action)
        if field is not None and not field.editable:
            return ActionResult(False, "that element is not a text field")
        needs_tap = (not field.focused) if field is not None else ("target" in points)
        if needs_tap:
            x, y = points.get("target") or tuple(int(v) for v in field.center)  # type: ignore[union-attr]
            self.adb.shell("input", "tap", str(x), str(y))
            time.sleep(0.3)
        current = field.value if field is not None else ""
        lines = [f"input keyevent {KEY['move_end']}"] if text or action.get("clear") else []  # append at the end
        if action.get("clear") and current:
            lines.append("input keyevent " + " ".join([str(KEY["del"])] * min(len(current) + 2, 400)))
        lines += _type_lines(text)
        if action.get("submit"):
            lines.append(f"input keyevent {KEY['enter']}")
        self.adb.sh(" && ".join(lines), timeout=30 + len(text) / 10)
        return ActionResult(True)

    def launchable(self) -> list[str]:
        if self._launchable is None:
            out = self.adb.shell("cmd", "package", "query-activities", "--brief", "-a", "android.intent.action.MAIN",
                                 "-c", "android.intent.category.LAUNCHER", timeout=20)
            pkgs = re.findall(r"^\s*([\w.]+)/[\w.$]+\s*$", out, re.MULTILINE)
            self._launchable = sorted(set(pkgs))
        return self._launchable

    def _open_app(self, package: str, name: str) -> ActionResult:
        pkg = package or resolve_app(name, self.launchable())
        if not pkg:
            return ActionResult(False, f"no app called “{name}” found; open it from the launcher instead")
        out = self.adb.shell("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1", timeout=20)
        if "No activities found" in out or "monkey aborted" in out.lower():
            return ActionResult(False, f"could not open {pkg}")
        return ActionResult(True, data={"package": pkg})


def _type_lines(text: str) -> list[str]:
    """Shell lines that type text with `input text`, one call per line of text (each call costs ~0.3 s).

    `input text` reads "%s" as a space and can't take newlines, so spaces become %s and newlines are ENTER
    presses. A line containing a literal % can't be encoded that way: it goes word by word instead."""
    lines: list[str] = []
    for i, line in enumerate(text.split("\n")):
        if i:
            lines.append(f"input keyevent {KEY['enter']}")
        if not line:
            continue
        if "%" not in line:
            lines.append(remote("input", "text", line.replace(" ", "%s")))
            continue
        for j, word in enumerate(line.split(" ")):
            if j:
                lines.append(f"input keyevent {KEY['space']}")
            if word:
                lines.append(remote("input", "text", word))  # (a literal "%s" in a word still types a space)
    return lines


def resolve_app(name: str, packages: list[str]) -> str | None:
    """Best launchable package for an everyday app name (Android can't list app labels without an app)."""
    q = name.strip().lower()
    if not q:
        return None
    if q in packages:
        return q
    for pkg in APP_ALIASES.get(q, []):
        if pkg in packages:
            return pkg
    word = re.sub(r"[^a-z0-9]", "", q)
    if not word:
        return None
    last = [p for p in packages if p.rsplit(".", 1)[-1].lower() == word]
    if last:
        return last[0]
    anywhere = [p for p in packages if word in p.lower().replace(".", "")]
    return min(anywhere, key=len) if anywhere else None
