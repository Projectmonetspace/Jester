"""The desktop app: HUD + Session + command bar + push-to-talk (+ tray icon when resident).

  jester "do X"     one task on the real desktop, then exit (run_once)
  jester app        stay running: Ctrl+Alt+J opens the command bar, hold Ctrl+Alt+V to talk (run_resident)

Qt owns the main thread. The agent runs on a worker thread (runner.Session), the pynput
listeners and push-to-talk on their own threads; every hop back to the GUI goes through a
Qt signal on the Bridge.
"""
from __future__ import annotations

import logging
import signal
import sys
from collections.abc import Callable
from typing import Any

from jester_core.config import Config
from jester_core.loop import TaskResult
from jester_core.voice import listening_text
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .commandbar import CommandBar, hotkey_label
from .guard import DEFAULT_HOTKEYS
from .hud.theme import BALLS
from .hud.window import HudWindow
from .ptt import PushToTalk
from .runner import Session

log = logging.getLogger(__name__)

AFTER_ERROR_S = 8.0   # one-shot runs: how long an error stays up (Retry still works) before exiting


class Bridge(QObject):
    openBar = Signal()
    talk = Signal(bool)
    finished = Signal(object)
    voiceLevel = Signal(float)
    voicePartial = Signal(str)
    voiceFinal = Signal(str)
    voiceError = Signal(str)
    voiceStatus = Signal(str)


def ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = QApplication(sys.argv[:1])
        app.setApplicationName("Jester")
        app.setQuitOnLastWindowClosed(False)
    return app  # type: ignore[return-value]


def _theme_choice(cfg: Config, override: str | None) -> bool | None:
    choice = override if override and override != "auto" else (cfg.desktop or {}).get("theme", "auto")
    return {"dark": True, "light": False}.get(str(choice))


def _motion_choice(cfg: Config, override: bool | None) -> bool | None:
    if override is not None:
        return override
    return {"on": True, "off": False}.get(str((cfg.desktop or {}).get("reduce_motion", "auto")))


class DesktopApp:
    def __init__(self, cfg: Config, *, router: Any = None, theme: str | None = None,
                 reduce_motion: bool | None = None, tee: Callable[[dict[str, Any]], None] | None = None,
                 resident: bool = False) -> None:
        self.cfg = cfg
        self.qapp = ensure_qapp()
        dark, rm = _theme_choice(cfg, theme), _motion_choice(cfg, reduce_motion)
        self.bridge = Bridge()
        self.hud = HudWindow(dark, rm)
        stay = str((cfg.desktop or {}).get("stay_open", True)).lower() not in ("false", "0", "no", "off")
        self.session = Session(cfg, self.hud, router=router, on_finished=self.bridge.finished.emit,
                               resident=resident and stay)
        if tee is not None:
            post = self.session.ui.post
            self.session.ui.post = lambda d: (tee(d), post(d))  # type: ignore[method-assign]
        hk = {**DEFAULT_HOTKEYS, **dict((cfg.desktop or {}).get("hotkeys") or {})}
        self.hotkeys = hk
        self.bar = CommandBar(dark, rm, talk_hint=hotkey_label(hk["talk"]))
        self.bar.submitted.connect(self.run_task)
        self.bar.micToggled.connect(self._mic_button)
        self.session.on_command_bar = self.bridge.openBar.emit
        self.session.on_talk = self.bridge.talk.emit
        b = self.bridge
        b.openBar.connect(self.open_bar)
        b.talk.connect(self._talk_key)
        b.voiceLevel.connect(self._voice_level)
        b.voicePartial.connect(self._voice_partial)
        b.voiceFinal.connect(self._voice_final)
        b.voiceError.connect(self._voice_error)
        b.voiceStatus.connect(self._voice_status)
        self.ptt = PushToTalk(cfg, on_level=b.voiceLevel.emit, on_partial=b.voicePartial.emit,
                              on_final=b.voiceFinal.emit, on_error=b.voiceError.emit, on_status=b.voiceStatus.emit)
        self._voice_to = "hud"        # "hud" (hotkey: run what you said) or "bar" (dictate into the field)
        self._paused_for_voice = False
        self._level = 0.0
        self._partial = ""
        self.tray: QSystemTrayIcon | None = None
        on_button = self.hud.view.on_button

        def button(name: str, auto: bool) -> None:
            if name == "stop" and self.ptt.active:
                self.ptt.cancel()
                self._resume_after_voice()
            on_button(name, auto)

        self.hud.view.on_button = button

    # ------------------------------------------------------------ tasks

    def run_task(self, text: str, mode: str = "do") -> None:
        """Every task you type or say lands here; the session queues or steers it if one is running."""
        self.session.submit(text, None if mode == "do" else mode)

    def open_bar(self) -> None:
        if self.bar.isVisible():
            self.bar.close_bar()
            return
        self.bar.open()

    # ------------------------------------------------------------ voice

    def _mic_button(self, on: bool) -> None:
        if on:
            self._voice_to = "bar"
            if not self.ptt.start():
                self.bar.set_listening(False)
        else:
            self.ptt.stop()

    def _talk_key(self, down: bool) -> None:
        if down:
            if self.ptt.active:
                return
            self._voice_to = "bar" if self.bar.isVisible() else "hud"
            if self._voice_to == "bar":
                self.bar.set_listening(True)
            else:
                ctl = self.session.control
                if self.session.running and ctl is not None and not ctl.paused:
                    ctl.pause("Listening…")   # you're talking to Jester: it waits for you
                    self._paused_for_voice = True
                self._partial = ""
                self._post_listening()
            if not self.ptt.start():
                self.bar.set_listening(False)
                self._resume_after_voice()
        elif self.ptt.active:
            self.ptt.stop()
            if self._voice_to == "hud":
                self.hud.post({"state": "thinking", "text": "Transcribing…", "transcript": self._partial})

    def _post_listening(self) -> None:
        self.hud.post({"state": "listening", "text": listening_text(self._partial), "level": self._level,
                       "transcript": self._partial, "buttons": ["stop"]})

    def _voice_level(self, level: float) -> None:
        self._level = level
        if self._voice_to == "bar":
            self.bar.set_level(level)
        elif self.ptt.active:
            self._post_listening()

    def _voice_partial(self, text: str) -> None:
        self._partial = text
        if self._voice_to == "bar":
            self.bar.set_text(text)
        else:
            self._post_listening()

    def _voice_final(self, text: str) -> None:
        if self._voice_to == "bar":
            self.bar.set_text(text, final=True)
            if text.strip() and self._auto_send():
                self.bar.submit_now(text)  # you said it: do it, no Enter needed
            return
        self._resume_after_voice()
        if text.strip():
            self.run_task(text)
        elif not self.session.running:
            self.hud.post({"state": "error", "text": "I didn't catch that", "buttons": [], "auto_hide_ms": 2200})

    def _auto_send(self) -> bool:
        return str((self.cfg.voice or {}).get("auto_send", True)).lower() not in ("false", "0", "no", "off")

    def _voice_error(self, msg: str) -> None:
        if self._voice_to == "bar":
            self.bar.set_listening(False)
            self.bar.editor.setPlaceholderText(msg)
            return
        self._resume_after_voice()
        if not self.session.running:
            self.hud.post({"state": "error", "text": msg[:120], "buttons": [], "auto_hide_ms": 2600})

    def _voice_status(self, msg: str) -> None:
        if self._voice_to == "hud" and self.ptt.active:
            self.hud.post({"state": "listening", "text": msg[:40], "level": self._level, "buttons": ["stop"]})

    def _resume_after_voice(self) -> None:
        ctl = self.session.control
        if self._paused_for_voice and ctl is not None:
            ctl.resume()
        self._paused_for_voice = False

    # ------------------------------------------------------------ tray

    def add_tray(self) -> bool:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        tray = QSystemTrayIcon(jester_icon(), self.qapp)
        tray.setToolTip("Jester")
        menu = QMenu()
        for label, fn in ((f"New task…  ({hotkey_label(self.hotkeys['command_bar'])})", self.open_bar),
                          (f"Stop  (Esc Esc / {hotkey_label(self.hotkeys['stop'])})", self.session.stop),
                          ("Models and keys…", self.open_setup),
                          ("Quit Jester", self.quit)):
            act = QAction(label, menu)
            act.triggered.connect(fn)
            menu.addAction(act)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: self.open_bar()
                               if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        tray.show()
        self.tray = tray
        self._tray_menu = menu
        return True

    def open_setup(self) -> None:
        """The setup window (paste a key, pick a model). Saving reloads the config for the next task."""
        from .setup_window import SetupWindow

        if getattr(self, "_setup", None) is not None and self._setup.isVisible():
            self._setup.raise_()
            self._setup.activateWindow()
            return
        self._setup = SetupWindow(self.cfg, on_saved=self.reload_config)
        self._setup.setWindowIcon(jester_icon())
        self._setup.show()
        self._setup.raise_()
        self._setup.activateWindow()

    def reload_config(self) -> None:
        from jester_core import config as jconfig

        try:
            cfg = jconfig.load(self.cfg.source or None)
        except Exception:  # a broken config.toml must not take the app down; keep the old one
            log.exception("config reload failed")
            return
        self.cfg = cfg
        self.session.cfg = cfg

    def quit(self) -> None:
        self.session.stop()
        self.ptt.cancel()
        self.session.guard.stop_listening()
        self.qapp.quit()

    def exec(self) -> int:
        # Let Python see Ctrl+C while Qt's loop runs.
        signal.signal(signal.SIGINT, lambda *_: self.quit())
        tick = QTimer()
        tick.timeout.connect(lambda: None)
        tick.start(200)
        return self.qapp.exec()


def jester_icon(size: int = 64) -> QIcon:
    """The tray icon: Jester's three juggled balls."""
    pm = QPixmap(size, size)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    r = size * 0.2
    for (x, y), col in zip(((0.5, 0.3), (0.28, 0.68), (0.72, 0.68)), BALLS, strict=True):
        p.setBrush(QColor(col))
        p.drawEllipse(int(x * size - r), int(y * size - r), int(2 * r), int(2 * r))
    p.end()
    return QIcon(pm)


# --------------------------------------------------------------------------- entry points

def run_once(cfg: Config, task: str, mode: str | None = None, *, router: Any = None, theme: str | None = None,
             reduce_motion: bool | None = None, tee: Callable[[dict[str, Any]], None] | None = None,
             warn: Callable[[str], None] = print) -> TaskResult | None:
    """Run one task on the real desktop with the HUD, then return once the HUD has faded out."""
    app = DesktopApp(cfg, router=router, theme=theme, reduce_motion=reduce_motion, tee=tee)
    if not app.session.start_listening():
        warn("Global keys are unavailable here (Esc Esc and hotkeys won't work). Use the HUD's Stop or Ctrl+C.")
    quit_timer = QTimer()
    quit_timer.setSingleShot(True)
    quit_timer.timeout.connect(lambda: None if app.session.running else app.quit())

    def finished(res: TaskResult) -> None:
        if app.hud.view.model.state in ("hidden",) or not app.hud.isVisible():
            app.quit()
        else:
            quit_timer.start(int((3.6 if res.success else AFTER_ERROR_S) * 1000))

    def hidden() -> None:
        if not app.session.running:
            app.quit()

    app.bridge.finished.connect(finished)
    app.hud.view.on_hidden = hidden
    app.session.start(task, mode)
    app.exec()
    app.session.wait(5)
    return app.session.result


def run_resident(cfg: Config, *, router: Any = None, theme: str | None = None, reduce_motion: bool | None = None,
                 open_bar: bool = False, tee: Callable[[dict[str, Any]], None] | None = None,
                 say: Callable[[str], None] = print) -> int:
    app = DesktopApp(cfg, router=router, theme=theme, reduce_motion=reduce_motion, tee=tee, resident=True)
    listening = app.session.start_listening()
    tray = app.add_tray()
    from jester_core import onboard

    if onboard.needs_setup(cfg):
        say("No model is set up yet: the setup window is open. Paste an OpenRouter or Gemini key there.")
        QTimer.singleShot(100, app.open_setup)
    hk = app.hotkeys
    if listening:
        say(f"Jester is ready.  {hotkey_label(hk['command_bar'])}: new task  ·  hold {hotkey_label(hk['talk'])}: talk"
            f"  ·  Esc Esc or {hotkey_label(hk['stop'])}: stop  ·  {hotkey_label(hk['panel'])}: details")
    else:
        say("Global hotkeys are unavailable on this desktop (see README: Wayland). The command bar is open instead.")
        open_bar = True
    say("Tray icon: click for a new task." if tray else "Ctrl+C here quits Jester.")
    if not (listening or tray):
        app.bar.closed.connect(lambda: None if app.session.running else app.quit())  # no other way back in
    if open_bar:
        QTimer.singleShot(150, app.bar.open)
    return app.exec()
