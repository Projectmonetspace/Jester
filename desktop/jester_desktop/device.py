"""DesktopDevice: the real screen, accessibility tree, mouse and keyboard behind core's Device protocol."""
from __future__ import annotations

import logging
import time
from typing import Any

from jester_core.datatypes import ActionResult, Observation

from . import a11y, launcher
from .capture import Capturer, ScreenMap, mask_rects
from .hud.platform import capture_exclusion_supported
from .input import InjectionLog, InputDriver
from .link import ScreenLink

log = logging.getLogger(__name__)


class DesktopDevice:
    platform = "desktop"

    def __init__(self, cfg: dict[str, Any] | None = None, link: ScreenLink | None = None,
                 injected: InjectionLog | None = None, max_elements: int = 150) -> None:
        cfg = cfg or {}
        self.cfg = cfg
        self.capturer = Capturer(cfg.get("monitor", "active"))
        self.a11y = a11y.backend() if cfg.get("accessibility", True) else a11y.NoBackend()
        self.injected = injected or InjectionLog()
        self.input = InputDriver(self.injected)
        self.link = link
        self.max_elements = max_elements
        self.map: ScreenMap | None = None
        self.timings: dict[str, float] = {}

    # ---------------------------------------------------------------- task lifecycle

    def begin_task(self) -> None:
        mon = self.capturer.lock()
        if self.link is not None:
            self.link.publish_map(ScreenMap(mon, mon.width, mon.height))

    def end_task(self) -> None:
        self.capturer.unlock()
        self.input.release_all()

    # ---------------------------------------------------------------- observe

    def observe(self) -> Observation:
        t0 = time.monotonic()
        masked = False
        if self.link is not None and not capture_exclusion_supported():
            with self.link.hidden_for_capture() as gone:
                frame = self.capturer.grab()
            if not gone:
                frame.image = mask_rects(frame.image, self.link.mask_rects_px(frame.map))
                masked = True
        else:
            frame = self.capturer.grab()
        t1 = time.monotonic()
        self.map = frame.map
        if self.link is not None:
            self.link.publish_map(frame.map)
        snap = self.a11y.snapshot()
        elements = a11y.to_elements(snap, frame.map, self.max_elements) if snap else []
        self.timings = {"grab_ms": (t1 - t0) * 1000, "a11y_ms": (time.monotonic() - t1) * 1000}
        if masked:
            log.debug("HUD painted over in the screenshot")
        return Observation(
            platform="desktop", width=frame.image.width, height=frame.image.height, elements=elements,
            timestamp=frame.timestamp, app=(snap.app if snap else ""), window_title=(snap.title if snap else ""),
            a11y_available=bool(snap and elements), image=frame.image, scale=frame.map.sx)

    # ---------------------------------------------------------------- act

    def _pt(self, points: dict[str, tuple[int, int]], key: str) -> tuple[float, float]:
        if self.map is None:
            raise RuntimeError("observe() before perform()")
        x, y = self.map.to_input(*points[key])
        if self.link is not None and self.link.blocks(x, y):
            self.link.dodge()  # the HUD is over the target: move it aside first
            time.sleep(0.25)
        return x, y

    def typed_landed(self) -> bool:
        """False only when the accessibility tree positively shows the focused text field still empty.

        Unknown (no tree, no focused field, a password field, a field that hides its value) counts as landed."""
        if not self.cfg.get("verify_typing", True):
            return True
        time.sleep(0.08)
        try:
            snap = self.a11y.snapshot()
        except Exception:
            return True
        if not snap:
            return True
        focused = [n for n in snap.nodes if n.focused and n.role == "text_field" and not n.password]
        return not focused or any(n.value.strip() for n in focused)

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        name = action["action"]
        try:
            if name == "click":
                self.input.click(*self._pt(points, "target"), button=action.get("button", "left"),
                                 count=int(action.get("count", 1) or 1))
            elif name == "drag":
                a, b = self._pt(points, "from"), self._pt(points, "to")
                self.input.drag(*a, *b)
            elif name == "scroll":
                at = self._pt(points, "target") if "target" in points else None
                self.input.scroll(action.get("direction", "down"), int(action.get("amount", 3) or 3), at)
            elif name == "type":
                if "target" in points:
                    self.input.click(*self._pt(points, "target"))
                    time.sleep(0.12)
                text = str(action.get("text", ""))
                self.input.type_text(text, clear=bool(action.get("clear")), submit=bool(action.get("submit")))
                if text.strip() and not action.get("submit") and not self.typed_landed():
                    return ActionResult(False, "typed, but the focused field still looks empty: keyboard focus may be "
                                               "elsewhere. Click the field, then type again")
            elif name == "hotkey":
                keys = action.get("keys") or []
                if isinstance(keys, str):
                    keys = [k for k in keys.replace("+", " ").split() if k]
                self.input.hotkey([str(k) for k in keys])
            elif name == "open_app":
                ok, msg = launcher.open_app(str(action.get("name", "")), self.input)
                if not ok:
                    return ActionResult(False, msg)
                time.sleep(0.8)  # let the window appear before the next look
            elif name == "wait":
                time.sleep(min(10.0, max(0.1, int(action.get("ms", 1000) or 1000) / 1000)))
            else:
                return ActionResult(False, f"{name} is not a desktop action")
        except ValueError as e:  # unknown key name, etc.
            return ActionResult(False, str(e)[:200])
        return ActionResult(True)
