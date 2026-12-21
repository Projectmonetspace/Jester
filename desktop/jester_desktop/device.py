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

USER_IDLE_S = 0.5        # how long your mouse and keyboard must be still before Jester uses them
WAIT_FOR_YOU_S = 20.0    # then the step fails and the planner looks again
POINTER_ACTIONS = {"click", "drag", "scroll", "type"}
INPUT_ACTIONS = POINTER_ACTIONS | {"hotkey", "open_app"}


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
        # share (default): wait until you let go of the mouse and keyboard, act, then put your pointer back.
        # stay: wait, but leave the pointer where Jester clicked. strict: no waiting (any input pauses Jester).
        self.pointer = str(cfg.get("pointer", "share"))
        self.on_wait: Any = None  # set by the runner: shows "waiting for you" text on the HUD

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
        if self.link is not None:
            self.link.clear_of(x, y)  # the HUD is over the target: move it aside (and wait) before clicking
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

    # ---------------------------------------------------------------- sharing the mouse and keyboard

    def _wait_for_you(self) -> bool:
        """Wait until you've left the mouse and keyboard alone for a moment. False if you never did."""
        if self.pointer == "strict" or self.injected.user_idle_s() >= USER_IDLE_S:
            return True
        if self.on_wait is not None:
            self.on_wait("Waiting for you to let go of the mouse")
        deadline = time.monotonic() + WAIT_FOR_YOU_S
        while time.monotonic() < deadline:
            if self.injected.user_idle_s() >= USER_IDLE_S:
                return True
            time.sleep(0.05)
        return False

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        name = action["action"]
        if name in INPUT_ACTIONS and not self._wait_for_you():
            return ActionResult(False, "the user kept using the mouse or keyboard, so nothing was done; "
                                       "look again and retry")
        home = None
        if self.pointer == "share" and points and name in POINTER_ACTIONS:
            try:
                home = self.input.position()
            except Exception:
                home = None
        try:
            return self._perform(action, points)
        finally:
            if home is not None:
                try:
                    self.input.put_back(home)
                except Exception:
                    log.debug("couldn't put the pointer back", exc_info=True)

    def _perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        try:
            return self._perform_inner(action, points)
        finally:
            if self.link is not None:
                self.link.release()

    def _perform_inner(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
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
