"""DesktopDevice: the real screen, accessibility tree, mouse and keyboard behind core's Device protocol."""
from __future__ import annotations

import contextlib
import logging
import re
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from jester_core.datatypes import ActionResult, Observation
from jester_core.tools import ToolError
from PIL import Image, ImageChops

from . import a11y, launcher, native
from .capture import Capturer, Frame, ScreenMap, mask_rects
from .hud.platform import capture_exclusion_supported
from .input import InjectionLog, InputDriver
from .link import ScreenLink
from .page import PREFIX, UNSURE, PageLink, Unsure
from .seen import Seen

log = logging.getLogger(__name__)

USER_IDLE_S = 0.5        # how long your mouse and keyboard must be still before Jester uses them
WAIT_FOR_YOU_S = 20.0    # then the step fails and the planner looks again
POINTER_ACTIONS = {"click", "drag", "scroll", "type"}
_ADDRESS_BAR = re.compile(r"\b(address (and search )?bar|enter address|location bar)\b", re.I)
BAR_CLOSES_S = 0.25          # the longest wait for the window you were in to get the keyboard back
INPUT_ACTIONS = POINTER_ACTIONS | {"hotkey", "open_app"}


def _same(a: Image.Image, b: Image.Image) -> bool:
    """Dot for dot the same picture, apart from a blinking cursor."""
    if a.size != b.size or a.mode != b.mode:
        return False
    box = ImageChops.difference(a, b).getbbox()
    return box is None or box[2] - box[0] <= 3 and box[3] - box[1] <= 40


class DesktopDevice:
    platform = "desktop"
    on_hands: Any = None              # set by the runner: True = using your mouse or keyboard now, False = not
    page: PageLink | None = None      # the browser extension, set by the runner while one may be connected
    _menus: list[tuple[float, float, float, float]] = []  # where menus and drop-down lists are, for the last look
    _later: tuple[tuple[float, float], tuple[float, float]] | None = None  # (your pointer's place, where it waits now)
    _borrowed = False                 # the mouse and keyboard are another device's
    _beside: ThreadPoolExecutor | None = None         # takes the picture while the controls are read, during a task
    _refs: dict[int, str] = {}        # element id → its place in the page, for the last look (replaced, never changed)

    seen = Seen(lambda: None, lambda: float("inf"))       # what the last look found, if it may be used again; this one never is
    hears: Any = staticmethod(lambda: False)              # set by the runner: is it told when you use the mouse or keyboard?

    def __init__(self, cfg: dict[str, Any] | None = None, link: ScreenLink | None = None,
                 injected: InjectionLog | None = None, max_elements: int = 150, hands: InputDriver | None = None) -> None:
        cfg = cfg or {}
        self.cfg = cfg
        self.capturer = Capturer(cfg.get("monitor", "active"))
        self.a11y = a11y.backend() if cfg.get("accessibility", True) else a11y.NoBackend()
        self.injected = injected or InjectionLog()
        # hands: those of another device, for one that only looks. A Mac ends the whole program if a keyboard is set up outside the main thread.
        self.input, self._borrowed = hands or InputDriver(self.injected), hands is not None
        if hands is None:
            self.input.still_full = self._still_full
        self.link = link
        self.max_elements = max_elements
        self.map: ScreenMap | None = None
        self.timings: dict[str, float] = {}
        # share (default): wait until you let go of the mouse and keyboard, act, then put your pointer back.
        # stay: wait, but leave the pointer where Jester clicked. strict: no waiting (any input pauses Jester).
        self.pointer = str(cfg.get("pointer", "share"))
        self.on_wait: Any = None  # set by the runner: shows "waiting for you" text on the HUD
        self.seen = Seen(self._typed_into, lambda: self.injected.user_at if self.hears() else float("inf"))

    # ---------------------------------------------------------------- task lifecycle

    def begin_task(self) -> None:
        mon = self.capturer.lock()
        if self.link is not None:
            self.link.publish_map(ScreenMap(mon, mon.width, mon.height))

    def end_task(self) -> None:
        self.seen.clear()
        self.capturer.unlock()
        if not self._borrowed:
            self.input.release_all()
        if self._beside is not None:
            self._beside.shutdown(wait=False)        # its thread goes, and the screen handle with it
            self._beside = None
        if self._later is not None:
            try:
                self._put_back(self._home())
            except Exception:
                log.debug("couldn't put the pointer back", exc_info=True)

    # ---------------------------------------------------------------- while you are still speaking

    def front(self) -> Observation | None:
        """Which app is in front, without looking at the screen. None: this system doesn't say."""
        now = launcher.in_front()
        return None if now is None else Observation("desktop", 0, 0, app=now.app, window_title=now.title)

    def with_keyboard(self) -> Observation | None:
        """Which app gets the keys now, without looking at the screen. Waits a moment while Jester's own command bar closes.
        None: this system doesn't say."""
        end = time.monotonic() + BAR_CLOSES_S
        while (now := launcher.with_keyboard()) is not None and not now.app and time.monotonic() < end:
            time.sleep(0.005)
        return None if now is None else Observation("desktop", 0, 0, app=now.app, window_title=now.title)

    @property
    def decimal_point(self) -> str:
        """What stands before the decimals here: in much of the world a comma, and a calculator takes only that."""
        if sys.platform != "win32":
            return "."
        import ctypes
        out = ctypes.create_unicode_buffer(8)
        return out.value if ctypes.windll.kernel32.GetLocaleInfoEx(None, 0x0E, out, 8) and len(out.value) == 1 else "."  # type: ignore[attr-defined]

    @property
    def direct_browser_search(self) -> bool:
        return sys.platform == "win32"

    @property
    def window_label(self) -> str:
        return {"win32": "Local Windows command", "darwin": "Local macOS command"}.get(sys.platform, "Local Linux command")

    def window_command(self, task: str) -> list[tuple[str, str]] | None:
        from .window_commands import commands
        if sys.platform == "win32":
            return commands(task)
        if sys.platform in ("darwin", "linux"):
            return commands(task, unix=True)
        return None

    def window(self, op: str, app: str, blocked: list[str], control: Any) -> ActionResult:
        """One window of a program that was named exactly."""
        from .window_commands import DESKTOP, NO_WINDOW, OPERATIONS, named
        if op == "show_desktop":
            return self.run_window_command((op, ""), blocked, control)
        if op not in OPERATIONS or not app.strip():
            return ActionResult(False, "Unsupported local window command.")
        if sys.platform == "win32" and " ".join(app.casefold().split()) in DESKTOP:
            return ActionResult(False, NO_WINDOW)
        got = self.run_window_command(named(op, app), blocked, control, first=True)
        return ActionResult(False, got.error + " jester_windows lists the open ones.") if got.error.startswith("No open ") else got

    def window_batch(self) -> Any:
        from functools import partial

        # New for each utterance. Never shared with a concurrent voice parser.
        return partial(self.run_window_command, inventory={})

    def run_window_command(self, command: tuple[str, str], blocked: list[str], control: Any, *,
                           inventory: dict[int, tuple[str, str, int]] | None = None, first: bool = False) -> ActionResult:
        def cancelled() -> bool:
            return bool(control.disturbed or control.paused or control.held)

        control.wait_hold()
        if cancelled():
            return ActionResult(False, "Window command interrupted.")
        if sys.platform == "win32" and command[0] != "show_desktop":
            from .window_commands import run
            return run(command, blocked, cancelled, inventory=inventory, wait=lambda: self._wait_for_you(keys_only=True), first=first)
        if not self._wait_for_you(keys_only=True):
            return ActionResult(False, "Window command interrupted.")
        if command[0] == "show_desktop":
            if sys.platform == "win32":
                from .window_commands import show_desktop
            else:
                from .unix_windows import show_desktop
            return show_desktop(blocked, cancelled)
        from .unix_windows import run
        return run(command, blocked, cancelled, first)

    def app_names(self) -> list[str]:
        return [a.name for a in launcher.installed_apps()]

    def open_early(self, name: str) -> ActionResult:
        """Open an installed app. No keys are pressed for it: you may be typing."""
        ok, msg, undo = launcher.open_for_now(name)
        return ActionResult(ok, "" if ok else msg, data={"window": "isn't there yet" not in msg, "undo": undo})

    def undo_early(self, undo: Any) -> str:
        """It was opened too soon: close it again, or go back to where you were (launcher.put_back)."""
        return launcher.put_back(undo)

    def search(self, app: str, query: str, inside: str = "") -> ActionResult | None:
        """The results for these words, in this browser. No keys and no mouse are used for it. None: not possible here."""
        got = None if inside else launcher.search(app, query, getattr(self.input, "cancelled", None) or (lambda: False))
        return None if got is None else ActionResult(True, data={"window": got[0]})

    def open_url(self, url: str, app: str = "") -> ActionResult | None:
        """Hand a web address to this browser, or to the one you use. No keys and no mouse. None: not possible here."""
        got = launcher.open_url(url, app, getattr(self.input, "cancelled", None) or (lambda: False))
        return None if got is None else ActionResult(got[0], "" if got[0] else "the browser didn't come to the front", data={"window": got[0]})

    # ---------------------------------------------------------------- observe

    def observe(self) -> Observation:
        masked = False
        page = self.page.begin() if self.page is not None else None
        coming: Future[tuple[Frame, float]] | None = None
        known = self.seen.ready()                    # the picture may show that the controls needn't be read again
        if self.link is not None and not capture_exclusion_supported():
            t0 = time.monotonic()
            with self.link.hidden_for_capture() as gone:
                frame = self.capturer.grab()
            if not gone:
                frame.image = mask_rects(frame.image, self.link.mask_rects_px(frame.map))
                masked = True
            grab_ms = (time.monotonic() - t0) * 1000
        elif sys.platform == "win32" and not known:  # both mostly wait for other programs: at the same time, not in turn
            if self._beside is None:
                self._beside = ThreadPoolExecutor(1, "jester-picture")
            coming = self._beside.submit(self._picture)
        else:
            frame, grab_ms = self._picture()
        t1 = time.monotonic()
        snap = self.seen.get(frame) if known else None
        again = snap is not None
        if snap is None:
            t1 = time.monotonic()
            snap = self.a11y.snapshot()
        a11y_ms = (time.monotonic() - t1) * 1000
        if coming is not None:
            frame, grab_ms = coming.result()
        if not again and self.hears():
            self.seen.keep(frame, snap, t1)
        self.map = frame.map
        if self.link is not None:
            self.link.publish_map(frame.map)
        if self.page is not None:
            snap = self.page.join(page, snap, sys.platform != "darwin")
        elements = a11y.to_elements(snap, frame.map, self.max_elements) if snap else []
        self._menus = [e.bounds for e in elements if e.role in ("menu_item", "combo_box")]
        self._refs = {e.id: e.native_id[len(PREFIX):] for e in elements if e.native_id.startswith(PREFIX)}
        self.timings = {"grab_ms": grab_ms, "a11y_ms": a11y_ms, "again": float(again)}
        if masked:
            log.debug("HUD painted over in the screenshot")
        return Observation(
            platform="desktop", width=frame.image.width, height=frame.image.height, elements=elements,
            timestamp=frame.timestamp, app=(snap.app if snap else ""), window_title=(snap.title if snap else ""),
            a11y_available=bool(snap and elements), image=frame.image, scale=frame.map.sx)

    @staticmethod
    def _typed_into() -> Any:
        """The window that has the keyboard. None: this system doesn't say, or it is Jester's own."""
        now = launcher.with_keyboard()
        return now if now is not None and (now.app or now.title) else None

    @staticmethod
    def own_window_in_front() -> bool:
        """Jester's own window, or none, gets what is typed now."""
        now = launcher.with_keyboard()
        return now is not None and not now.app and not now.title

    def _glance(self) -> tuple[Image.Image, bool]:
        """Only the picture, without reading the controls again; and whether something of Jester's is painted over in it."""
        if self.link is None or capture_exclusion_supported():
            frame, over = self._picture()[0], False
        else:
            with self.link.hidden_for_capture() as gone:
                frame = self.capturer.grab()
            over = not gone
            if over:
                frame.image = mask_rects(frame.image, self.link.mask_rects_px(frame.map))
        self.map = frame.map
        if self.link is not None:
            self.link.publish_map(frame.map)
        return frame.image, over

    def watching(self) -> Any:
        """While the screen is watched, Jester's bar is taken off it once, not for every picture."""
        return contextlib.nullcontext() if self.link is None or capture_exclusion_supported() else self.link.hidden_for_capture()

    def watch(self, image: Image.Image) -> Callable[[], bool]:
        """Ask it again and again: has the picture changed since the last time (the first time: since `image`)?"""
        last = image

        def moved() -> bool:
            nonlocal last
            before, last = last, self._glance()[0]
            return not _same(before, last)
        return moved

    def unchanged(self, seen: Observation) -> bool:
        """Is the screen still, dot for dot, what that look saw? Then its controls needn't be read again. In a web page (its clicks go
        through the browser), or when anything moved: no."""
        if seen.image is None or any(e.native_id.startswith(PREFIX) for e in seen.elements):
            return False
        now, over = self._glance()
        return not over and _same(seen.image, now)

    def _picture(self) -> tuple[Frame, float]:
        t0 = time.monotonic()
        return self.capturer.grab(), (time.monotonic() - t0) * 1000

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
        focused = self._focused_fields()
        return not focused or any(n.value.strip() for n in focused)

    def _fields(self) -> list[Any]:
        time.sleep(0.08)
        try:
            snap = self.a11y.snapshot()
        except Exception:
            return []
        return [n for n in snap.nodes if n.role == "text_field" and not n.password] if snap else []

    def _focused_fields(self) -> list[Any]:
        return [n for n in self._fields() if n.focused]

    def _landed_wrong(self, text: str, at: tuple[float, float], fields: list[Any]) -> str:
        """What went wrong when a click on a field didn't reach it, so the text went where the keyboard was before.

        Only when the screen positively shows it: the field that was meant is there without the text, and another field
        has the keyboard and the text. A box that opens a new one to type in (many search boxes) is fine."""
        if not self.cfg.get("verify_typing", True) or not text.strip():
            return ""

        def under(n: Any) -> bool:
            x, y, w, h = n.bounds
            return x <= at[0] <= x + w and y <= at[1] <= y + h

        part = text.strip()[:40]
        meant = [n for n in fields if under(n)]
        other = [n for n in fields if n.focused and not under(n) and part in n.value]
        if not meant or not other or any(n.focused or part in n.value for n in meant):
            return ""
        return (f"the text went into {other[0].name[:60] or 'another field'!r} instead of {meant[0].name[:60] or 'the field'!r}: "
                "the click didn't reach it. Correct the first one (type with clear), then type into the other again")

    def _still_full(self) -> bool:
        return bool(self.cfg.get("verify_typing", True)) and any(n.value.strip() for n in self._focused_fields())

    def _drop_completion(self, text: str, cleared: bool, fields: list[Any]) -> bool:
        """A browser completes a typed address to a page you were on before, and Enter would open that one. Delete
        takes away what it added; at the end of a text it does nothing. True: it was pressed."""
        if not text.strip() or "\n" in text:
            return False
        for n in (f for f in fields if f.focused):
            added = cleared and len(n.value) > len(text) and n.value.lower().startswith(text.lower())
            if added or _ADDRESS_BAR.search(n.name):
                self.input.hotkey(["delete"])
                return True
        return False

    # ---------------------------------------------------------------- sharing the mouse and keyboard

    def _wait_for_you(self, keys_only: bool = False) -> bool:
        """Wait until you've left the mouse and keyboard (or just the keyboard) alone for a moment. False if you
        never did."""
        def idle() -> bool:
            return (self.injected.user_idle_s(True) if keys_only else self.injected.user_idle_s()) >= USER_IDLE_S

        if self.pointer == "strict" or idle():
            return True
        if self.on_wait is not None:
            self.on_wait("Waiting for you to stop typing" if keys_only else "Waiting for you to let go of the mouse")
        deadline = time.monotonic() + WAIT_FOR_YOU_S
        while time.monotonic() < deadline:
            if idle():
                return True
            time.sleep(0.05)
        return False

    def line_breaks(self, action: dict[str, Any]) -> str:
        """The browser extension puts text into a field of the page without any key; elsewhere it is typed."""
        target = action.get("target")
        ref = self._refs.get(target.get("element", -1)) if isinstance(target, dict) else None
        return "text" if ref is not None and self.page is not None and self.page.active else "shift"

    def make_ready(self, action: dict[str, Any]) -> bool:
        """Wait here, not in perform(), until you leave the mouse and keyboard alone: whoever calls it can then look at
        the screen once more. True if it had to wait."""
        name, page = action["action"], self.page is not None and self.page.active
        target = action.get("target")
        ref = self._refs.get(target.get("element", -1)) if isinstance(target, dict) else None
        if name not in INPUT_ACTIONS or (page and name == "click" and ref is not None) or (page and name == "scroll"):
            return False
        keys_only = bool(page and name == "type" and ref is not None)
        t0 = time.monotonic()
        self._wait_for_you(keys_only=keys_only)        # never let go: perform() waits too, and then says so
        return time.monotonic() - t0 > 0.03

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        self.seen.clear()                    # whatever it does, the screen is read again after it
        name = action["action"]
        target = action.get("target")
        ref = self._refs.get(target.get("element", -1)) if isinstance(target, dict) else None
        if name in ("click", "scroll") or (name == "type" and ref is not None):
            # Through the page: your mouse is not touched, so there is no waiting for it. Typing needs the keyboard.
            self._hands(False)
            if name == "type" and self.page is not None and self.page.active and not self._wait_for_you(keys_only=True):
                return ActionResult(False, "the user kept typing, so nothing was done; look again and retry")
            done = self._in_page(action, ref)
            if done is not None:
                return done
            self._hands(True)
        if name in POINTER_ACTIONS or name == "hotkey":
            where = next((k for k in ("target", "from") if k in points), None)
            at = self._pt(points, where) if where else None
            if at is not None and launcher.mine_at(*at) or "to" in points and launcher.mine_at(*self._pt(points, "to")):
                return ActionResult(False, "Jester's own window is there, and that is only for the user")
            if why := native.barred(at):
                return ActionResult(False, why)
        if name in INPUT_ACTIONS and not self._wait_for_you():
            return ActionResult(False, "the user kept using the mouse or keyboard, so nothing was done; "
                                       "look again and retry")
        user_at = getattr(self.injected, "user_at", None)
        home = None
        if self.pointer == "share" and points and name in POINTER_ACTIONS:
            try:
                home = self._home()
            except Exception:
                home = None
        try:
            result = self._perform(action, points, ref)
            if (home is not None and name == "click" and result.ok and ref is not None
                    and sys.platform == "linux" and self.page is not None):
                self.page.wait_release(ref)
            return result
        finally:
            if home is not None and user_at == getattr(self.injected, "user_at", None):
                try:
                    if name == "click" and (action.get("button") == "right" or self._on_menu(points["target"])):
                        self._later = (home, self.input.position())
                    else:
                        self._put_back(home)
                except Exception:
                    log.debug("couldn't put the pointer back", exc_info=True)

    def _on_menu(self, at: tuple[int, int]) -> bool:
        """An open menu follows the pointer: going back over the menu bar would open the menu that is there instead."""
        return any(x <= at[0] <= x + w and y <= at[1] <= y + h for x, y, w, h in self._menus)

    def _home(self) -> tuple[float, float]:
        """Where your pointer belongs: where it is, or, if it still waits on a menu, where it was before that."""
        now = self.input.position()
        if self._later is not None:
            home, left = self._later
            if abs(now[0] - left[0]) <= 2 and abs(now[1] - left[1]) <= 2:
                return home
        return now

    def _put_back(self, home: tuple[float, float]) -> None:
        self._later = None
        self.input.put_back(home)

    def _hands(self, using: bool) -> None:
        if self.on_hands is not None and self.page is not None and self.page.active:
            self.on_hands(using)

    def _in_page(self, action: dict[str, Any], ref: str | None) -> ActionResult | None:
        """Do it through the browser extension. None: use the mouse and keyboard."""
        page, name = self.page, action["action"]
        if page is None or not page.active:
            return None
        args: dict[str, Any] = {} if ref is None else {"ref": ref, "name": page.names.get(ref)}
        try:
            if name == "click":
                if ref is None or action.get("button", "left") != "left" or int(action.get("count", 1) or 1) != 1:
                    return None
                r = page.do("click", args)
                return None if r is None or r.get("native") else ActionResult(True)
            if name == "scroll":
                if ref is None and "target" in action:
                    return None
                r = page.do("scroll", {**args, "direction": action.get("direction", "down"),
                                       "amount": int(action.get("amount", 3) or 3)})
                return ActionResult(True) if r and r.get("moved") else None
            r = page.do("type", {**args, "text": str(action.get("text", "")), "clear": bool(action.get("clear"))})
            if r is None or r.get("native"):
                return None
            if action.get("submit"):
                self.input.hotkey(["enter"])  # the field has the keyboard: the page made sure of it
            return ActionResult(True)
        except Unsure:
            return UNSURE
        except ToolError as e:
            return ActionResult(False, str(e))

    def _on_it(self, points: dict[str, tuple[int, int]], ref: str | None) -> tuple[float, float] | None:
        """The target in input coordinates. For an element of the page: only once the page says the pointer is on it."""
        x, y = self._pt(points, "target")
        if ref is not None:
            page = self.page
            if page is None or not page.active or not page.link.connected:
                return None
            user_at = getattr(self.injected, "user_at", None)
            self.input.move(x, y)
            if (not page.hovered(ref) or self.page is not page or not page.active or not page.link.connected
                    or user_at != getattr(self.injected, "user_at", None)):
                return None
        return x, y

    def _perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]], ref: str | None = None
                 ) -> ActionResult:
        try:
            return self._perform_inner(action, points, ref)
        finally:
            if self.link is not None:
                self.link.release()

    def _perform_inner(self, action: dict[str, Any], points: dict[str, tuple[int, int]], ref: str | None
                       ) -> ActionResult:
        missed = ActionResult(False, "the pointer didn't land on that part of the page; look again")
        name = action["action"]
        try:
            if name == "click":
                at = self._on_it(points, ref)
                if at is None:
                    return missed
                self.input.click(*at, button=action.get("button", "left"),
                                 count=int(action.get("count", 1) or 1), verified=ref is not None)
            elif name == "drag":
                a, b = self._pt(points, "from"), self._pt(points, "to")
                self.input.drag(*a, *b)
            elif name == "scroll":
                at = self._pt(points, "target") if "target" in points else None
                self.input.scroll(action.get("direction", "down"), int(action.get("amount", 3) or 3), at)
            elif name == "type":
                if action.get("breaks") == "text":  # the page didn't take it, and a key press could send it
                    return ActionResult(False, "this box only takes text from the keyboard, where a line break may send "
                                               "it. Nothing was typed. Write it as one paragraph")
                at = None
                if "target" in points:
                    at = self._on_it(points, ref)
                    if at is None:
                        return missed
                    self.input.click(*at, verified=ref is not None)
                    time.sleep(0.12)
                text = str(action.get("text", ""))
                self.input.type_text(text, clear=bool(action.get("clear")), shift_enter=action.get("breaks") == "shift")
                fields = self._fields() if text.strip() else []
                pressed = self._drop_completion(text, bool(action.get("clear")), fields)
                wrong = self._landed_wrong(text, at, fields) if at is not None else ""
                if wrong:                                    # before Enter: that would send the wrong field
                    return ActionResult(False, wrong)
                if action.get("submit"):
                    self.input.hotkey(["enter"])
                # What was just read answers it when the field with the keyboard has text in it. Else look once more: it may be slow.
                there = not pressed and any(f.focused and f.value.strip() for f in fields)
                if text.strip() and not action.get("submit") and not there and not self.typed_landed():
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
                return ActionResult(True, data={"window": "isn't there yet" not in msg})
            elif name == "wait":
                time.sleep(min(10.0, max(0.1, int(action.get("ms", 1000) or 1000) / 1000)))
            else:
                return ActionResult(False, f"{name} is not a desktop action")
        except ValueError as e:  # unknown key name, etc.
            return ActionResult(False, str(e)[:200])
        return ActionResult(True)
