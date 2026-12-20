"""Runs tasks on the real desktop behind the HUD.

The agent loop runs on a worker thread. The HUD, command bar and listeners stay on the GUI
thread. QtInteraction is the loop's Interaction: approvals, hand-offs, questions and point mode
are answered only by a physical click on the HUD (or Stop), never by anything on the screen.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Any

from jester_core.config import Config
from jester_core.loop import Agent, AgentControl, TaskResult

from .device import DesktopDevice
from .guard import DEFAULT_HOTKEYS, Guard
from .link import ScreenLink

log = logging.getLogger(__name__)

WATCH_STATES = {"thinking", "acting"}  # strict: any input of yours while Jester works pauses it
SHARE_WATCH_STATES = {"acting"}        # share (default): only while it is using the mouse or keyboard


class QtInteraction:
    def __init__(self, post: Callable[[dict[str, Any]], None], guard: Guard | None,
                 watch: set[str] | None = None) -> None:
        self.post = post
        self.guard = guard
        self.watch = watch if watch is not None else WATCH_STATES
        self.answers: queue.Queue[tuple[str, str]] = queue.Queue()
        self.last_state = "hidden"

    # ---------------------------------------------------------------- loop → HUD

    def hud(self, state: dict[str, Any]) -> None:
        self.last_state = state.get("state", "hidden")
        if self.guard is not None:
            if self.last_state in self.watch:
                if not self.guard.armed:
                    self.guard.arm(_pointer())
            else:
                self.guard.disarm()
        self.post(state)

    def _drain(self) -> None:
        while True:
            try:
                self.answers.get_nowait()
            except queue.Empty:
                return

    def _wait(self, control: AgentControl, accept: set[str], timeout_s: float | None = None) -> tuple[str, str]:
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        while not control.stopped:
            if deadline is not None and time.monotonic() > deadline:
                return "timeout", ""
            try:
                kind, text = self.answers.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind in accept or kind == "stop":
                return kind, text
        return "stop", ""

    # ---------------------------------------------------------------- Interaction

    def approve(self, prompt: str, category: str, timeout_s: float, control: AgentControl) -> bool:
        self._drain()
        kind, _ = self._wait(control, {"approve", "cancel"}, timeout_s + 0.5)  # the HUD ring cancels at timeout_s
        return kind == "approve"

    def handoff(self, prompt: str, control: AgentControl) -> bool:
        self._drain()
        kind, _ = self._wait(control, {"resume"})
        return kind == "resume"

    def ask(self, question: str, control: AgentControl) -> str | None:
        self._drain()
        self.post({"state": "paused", "text": question[:200], "buttons": ["stop"], "ask": True})
        kind, text = self._wait(control, {"answer"})
        return text if kind == "answer" else None

    def point(self, point: tuple[int, int], label: str, shape: str, control: AgentControl) -> bool:
        self._drain()
        kind, _ = self._wait(control, {"done"})
        return kind == "done"


def _pointer() -> tuple[float, float] | None:
    from .capture import pointer_position
    return pointer_position()


class Session:
    """One desktop session: HUD + device + guard, running one task at a time."""

    def __init__(self, cfg: Config, hud: Any, *, router: Any = None, device: DesktopDevice | None = None,
                 on_finished: Callable[[TaskResult], None] | None = None) -> None:
        self.cfg = cfg
        self.hud = hud
        self.router = router
        self.link = ScreenLink()
        desk = dict(getattr(cfg, "desktop", {}) or {})
        self.device = device or DesktopDevice(desk, self.link,
                                              max_elements=int(cfg.observation.get("max_elements", 150)))
        self.device.link = self.link
        self.guard = Guard(self.device.injected, hotkeys={**DEFAULT_HOTKEYS, **dict(desk.get("hotkeys") or {})},
                           deadband_px=float(desk.get("takeover_deadband_px", 8)))
        strict = str(desk.get("pointer", "share")) == "strict"
        self.ui = QtInteraction(hud.post, self.guard, WATCH_STATES if strict else SHARE_WATCH_STATES)
        self.device.on_wait = lambda text: hud.post({"state": "acting", "text": text})
        self.control: AgentControl | None = None
        self.thread: threading.Thread | None = None
        self.on_finished = on_finished or (lambda res: None)
        self.result: TaskResult | None = None
        hud.attach_link(self.link)
        hud.view.on_button = self.on_button
        hud.on_steer = self.on_steer
        cb = self.guard.callbacks
        cb.stop = self.stop
        cb.takeover = self.on_takeover
        cb.hotkey = self.on_hotkey
        self.on_command_bar: Callable[[], None] = lambda: None
        self.on_talk: Callable[[bool], None] = lambda down: None
        cb.talk = lambda down: self.on_talk(down)

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start_listening(self) -> bool:
        return self.guard.start()

    # ---------------------------------------------------------------- tasks

    def start(self, task: str, mode: str | None = None) -> bool:
        task = task.strip()
        if not task:
            return False
        if self.running:
            self.control.steer(task)  # type: ignore[union-attr]
            return False
        self.control = AgentControl()
        self.ui._drain()
        agent = Agent(self.cfg, self.device, self.ui, self.router, control=self.control,
                      settle_s=float(self.cfg.planner.get("settle_s", 0.35)))

        def work() -> None:
            res = None
            try:
                self.device.begin_task()
                res = agent.run(task, mode=mode)
            except Exception as e:  # never leave the HUD stuck
                log.exception("task crashed")
                self.hud.post({"state": "error", "text": f"Crashed: {e}"[:200], "buttons": ["retry"]})
            finally:
                self.guard.disarm()
                self.device.end_task()
                if self.router is None:
                    agent.router.close()
                self.result = res
                if res is not None:
                    self.on_finished(res)

        self._last = (task, mode)
        self.thread = threading.Thread(target=work, name="jester-task", daemon=True)
        self.thread.start()
        return True

    def stop(self) -> None:
        if self.control is not None:
            self.control.stop()
        self.guard.disarm()
        self.device.input.release_all()
        self.ui.answers.put(("stop", ""))
        if not self.running:
            self.hud.post({"state": "hidden"})

    def wait(self, timeout: float | None = None) -> TaskResult | None:
        if self.thread is not None:
            self.thread.join(timeout)
        return self.result

    # ---------------------------------------------------------------- events (GUI or listener threads)

    def on_button(self, name: str, auto: bool) -> None:
        if name == "stop":
            self.stop()
        elif name == "resume":
            if self.control is not None and self.control.paused:
                self.control.resume()
                self.guard.arm(_pointer())
            self.ui.answers.put(("resume", ""))
        elif name in ("approve", "cancel", "done"):
            self.ui.answers.put((name, ""))
        elif name == "retry" and not self.running and getattr(self, "_last", None):
            self.start(*self._last)

    def on_steer(self, text: str) -> None:
        if self.ui.last_state == "paused" and self.running:
            self.ui.answers.put(("answer", text))  # answers ask_user
        if self.running:
            self.control.steer(text)  # type: ignore[union-attr]
        else:
            self.start(text)

    def on_takeover(self, reason: str) -> None:
        if self.control is not None and self.running and not self.control.paused:
            self.control.pause(reason)
            self.device.input.release_all()

    def on_hotkey(self, name: str) -> None:
        if name == "command_bar":
            self.on_command_bar()
        elif name == "panel":
            self.hud.docReceived.emit({"_toggle_panel": True})
