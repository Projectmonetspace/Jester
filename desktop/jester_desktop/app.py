"""The desktop app: HUD + Session + command bar + push-to-talk (+ tray icon when resident).

  jester "do X"     one task on the real desktop, then exit (run_once)
  jester app        stay running, hands-free: just talk ("Jester, …"); Ctrl+Alt+J opens the command bar,
                    hold Ctrl+Alt+V to talk (run_resident)

Qt owns the main thread. The agent runs on a worker thread (runner.Session), the pynput
listeners and push-to-talk on their own threads; every hop back to the GUI goes through a
Qt signal on the Bridge.
"""
from __future__ import annotations

import gc
import logging
import signal
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from jester_core import schedule, vault, wake
from jester_core.providers.router import warm_models
from jester_core.config import Config
from jester_core.loop import TaskResult
from jester_core.tools.kit import Kit
from jester_core.stats import Said
from jester_core.wake import LocalEars
from jester_core.voice import clouds, engine_for, listening_text
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import launcher, look
from .commandbar import CommandBar, hotkey_label
from . import capacity
from .early import EarlyListener
from .guard import DEFAULT_HOTKEYS
from .hud import platform as plat
from .hud.window import HudWindow
from .listen import HandsFree
from .look import app_icon, load_font
from .page import prepare
from .peer import Peers
from .ptt import PushToTalk
from .runner import Session
from .scheduler import Scheduler
from .speak import Speaker
from .together import Together
from .voice_page import names

log = logging.getLogger(__name__)

AFTER_ERROR_S = 8.0   # one-shot runs: how long an error stays up (Retry still works) before exiting


class Bridge(QObject):
    openBar = Signal()
    agentsLost = Signal(str)     # programs that still start a Jester that has moved
    tasksChanged = Signal(float)
    talk = Signal(bool)
    finished = Signal(object)
    voiceLevel = Signal(float)
    voicePartial = Signal(str)
    voiceFinal = Signal(object)
    voiceError = Signal(str)
    voiceStatus = Signal(str)
    detectorReady = Signal(object, object, str)
    hfCommand = Signal(object)    # a str that knows which sentence it was (stats.Said)
    hfSpeech = Signal(bool)
    hfLevel = Signal(float)
    hfWake = Signal()
    hfIgnored = Signal(str)
    hfOther = Signal()
    hfSleep = Signal()
    hfDismiss = Signal()
    hfError = Signal(str)
    hfSending = Signal()
    hfCalled = Signal()
    hfWords = Signal(str)
    notice = Signal(str, str)


def _app_names() -> list[str]:
    return [a.name for a in launcher.installed_apps()]


def _on(value: Any) -> bool:
    return str(value).lower() not in ("false", "0", "no", "off", "")


class Tidy(QObject):
    """Python looks for things nobody needs any more whenever a thread happens to make enough new ones. If that is a background
    thread, windows it finds are destroyed in the middle of whatever Qt is doing, a drawing perhaps, and Jester dies. So it
    only happens here: in the windows' own thread, between two events."""

    def __init__(self, qapp: QApplication) -> None:
        super().__init__(qapp)
        gc.disable()
        self.startTimer(2000)

    def timerEvent(self, _event: Any) -> None:
        tidy()


def tidy() -> None:
    """As Python would do it itself, with its own limits."""
    for age, (n, most) in reversed(list(enumerate(zip(gc.get_count(), gc.get_threshold())))):
        if n > most:
            gc.collect(age)
            return


_tidy: Tidy | None = None


def ensure_qapp() -> QApplication:
    global _tidy
    app = QApplication.instance()
    if app is None:
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = QApplication(sys.argv[:1])
        app.setApplicationName("Jester")
        app.setQuitOnLastWindowClosed(False)
        _tidy = Tidy(app)
    load_font()
    return app  # type: ignore[return-value]


def _motion_choice(cfg: Config, override: bool | None) -> bool | None:
    if override is not None:
        return override
    return {"on": True, "off": False}.get(str((cfg.desktop or {}).get("reduce_motion", "auto")))


class DesktopApp:
    def __init__(self, cfg: Config, *, router: Any = None, theme: str | None = None,
                 reduce_motion: bool | None = None, tee: Callable[[dict[str, Any]], None] | None = None,
                 resident: bool = False) -> None:
        self.cfg = cfg
        self.resident = resident
        self.qapp = ensure_qapp()
        rm = _motion_choice(cfg, reduce_motion)      # theme: still accepted, but Jester has one look now
        self.bridge = Bridge()
        self.hud = HudWindow(reduce_motion=rm)
        self.hud.style(cfg.appearance, place=False)
        self.hud.remember_place()
        look.set_text_size(cfg.appearance.get("text"))
        schedule.use_times(cfg.schedules)
        stay = str((cfg.desktop or {}).get("stay_open", True)).lower() not in ("false", "0", "no", "off")
        # One task and out waits for the connections to be ready; the resident app starts them ahead of time.
        self.kit = Kit(cfg, wait_s=2.0 if resident else 30.0)
        if resident:
            prepare(self.kit.browser)
        self.kit.start()
        self.session = Session(cfg, self.hud, router=router, on_finished=self.bridge.finished.emit,
                               resident=resident and stay, kit=self.kit)
        if tee is not None:
            post = self.session.ui.post
            self.session.ui.post = lambda d: (tee(d), post(d))  # type: ignore[method-assign]
        hk = {**DEFAULT_HOTKEYS, **dict((cfg.desktop or {}).get("hotkeys") or {})}
        self.hotkeys = hk
        self.bar = CommandBar(reduce_motion=rm, talk_hint=hotkey_label(hk["talk"]))
        self.bar.set_history_size(int(cfg.log.get("history", 50)))
        self.bar.submitted.connect(self._typed)
        self.bar.micToggled.connect(self._mic_button)
        self.bridge.tasksChanged.connect(self._tasks_changed)
        self.session.tasks_changed = lambda: self.bridge.tasksChanged.emit(time.monotonic())
        self.session.on_tasks = self.open_tasks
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
                              on_final=b.voiceFinal.emit, on_error=b.voiceError.emit, on_status=b.voiceStatus.emit,
                              early=EarlyListener(_app_names, self._hf_early, self._talk_words), ears=self._talk_ears)
        self._own_ears: LocalEars | None = None      # for the talk key, while hands-free is off
        self._voice_to = "hud"        # "hud" (hotkey: run what you said) or "bar" (dictate into the field)
        self._paused_for_voice = False
        self._level = 0.0
        self._partial = ""
        self._hf_said = ""          # hands-free: your words so far, as this computer hears them
        self.tray: QSystemTrayIcon | None = None
        self._agents_action: QAction | None = None
        self._agents_said = ""
        self.bridge.agentsLost.connect(lambda said: self._notice("Jester was moved", said))
        self._agent_link: Any = None          # made when a program is connected, or the page for it is opened
        self._share_pill: Any = None
        self._hf_action: QAction | None = None
        self._hf_shown = False      # the pill is showing hands-free "Listening…" (or "Transcribing…")
        self._last_hf_id = 0
        self._hf_prev = "hidden"
        self._hf_reminder = False   # a reminder was on the pill before you spoke: it comes back
        self._hf_level_at = 0.0
        self._hf_user_off = False   # you said "stop listening" or unticked it: stays off until you turn it on
        self._loading: HandsFree | None = None
        b.detectorReady.connect(self._detector_ready)
        b.hfCommand.connect(self._hf_command)
        b.hfSpeech.connect(self._hf_speech)
        b.hfLevel.connect(self._hf_level)
        b.hfWake.connect(self._hf_wake)
        b.hfIgnored.connect(self._hf_ignored)
        b.hfOther.connect(self._hf_other)
        b.hfSleep.connect(self._hf_sleep)
        b.hfDismiss.connect(self._hf_dismiss)
        b.hfError.connect(self._hf_error)
        b.hfSending.connect(self._hf_sending)
        b.hfCalled.connect(self._hf_called)
        b.hfWords.connect(self._hf_words)
        self._spoken_to = False     # you spoke to Jester, and that conversation is still going
        self._dictated = False      # the command bar is sending words you said, not typed
        self._mic_to = ""           # who gets what you say, as the pill and the tray show it
        self._audio_action: QAction | None = None
        self._closed = False
        self._timers: list[QTimer] = []
        self._mic_timer = self.timer(200, lambda: self._show_mic())
        self.session.ready_free = lambda: not self.handsfree.clouds or self._spoken_to
        self.session.conversation_over = self._not_talking
        self.speaker = Speaker(cfg=cfg)
        self.session.ui.say = self._say
        self.session.hush = self.speaker.stop
        self._mic_lent = False           # "Test my voice" has the microphone
        self.handsfree = self._make_handsfree(cfg)
        b.notice.connect(self._notice)
        self.session.notify = b.notice.emit
        self.together: Together | None = None
        if resident and cfg.devices.get("enabled", True):
            self.together = self.session.together = Together(self.session, Peers(int(cfg.devices.get("port", 47832))))
            self._away(cfg)
            self.kit.extra = self.together.tools
        self.session.typing = lambda: self.ptt.active or self.bar.isVisible()
        self.scheduler: Scheduler | None = None
        on_button = self.hud.view.on_button

        def button(name: str, auto: bool) -> None:
            if name == "stop" and self.ptt.active:
                self.ptt.cancel()
                self.handsfree.muted = False
                self._resume_after_voice()
            if name in ("stop", "hide"):
                self._hf_shown = False
                self.handsfree.close_window()
            on_button(name, auto)

        self.hud.view.on_button = button

    # ------------------------------------------------------------ tasks

    def run_task(self, text: str, mode: str = "do") -> None:
        """Every task you type or say lands here; the session queues or steers it if one is running."""
        self.session.submit(text, None if mode == "do" else mode)

    def _typed(self, text: str, mode: str = "do") -> None:
        if not self._dictated:
            self._not_talking()      # typed: Jester's next pause doesn't take what is said in the room
        self.run_task(text, mode)

    def _not_talking(self) -> None:
        """The conversation is over: the wake word is needed again before anything is sent. Any thread."""
        self._spoken_to = False

    def _away(self, cfg: Config) -> None:
        """May your phone reach this computer from other networks, and where? It is told when it connects."""
        if self.together is not None:
            p, now = self.together.peers, (bool(cfg.devices.get("away")), str(cfg.devices.get("away_address") or ""))
            if (p.away, p.away_at) != now:
                p.away, p.away_at = now
                p.renew()

    def open_bar(self) -> None:
        if self.bar.isVisible():
            self.bar.close_bar()
            return
        self.bar.open()
        warm_models(self.cfg)

    def start_schedules(self) -> None:
        if self.session.schedules is not None and self.scheduler is None:
            self.scheduler = self.session.scheduler = Scheduler(
                self.session, self.session.schedules, countdown_s=float(self.cfg.schedules.get("countdown_s", 10)))
            self.scheduler.start()
            threading.Thread(target=self.session.prune_history, name="jester-history", daemon=True).start()   # it may wait for the keychain

    def _notice(self, title: str, text: str) -> None:
        """A system notification: reminders, approvals and results you may not be looking for."""
        if self.tray is not None and self.tray.supportsMessages() and (self.cfg.desktop or {}).get("notifications", True):
            self.tray.showMessage(title, text, jester_icon(), 12_000)

    # ------------------------------------------------------------ voice

    def _mic_button(self, on: bool) -> None:
        if on and self._mic_lent:
            self.bar.set_listening(False)
        elif on:
            self._voice_to = "bar"
            self.handsfree.muted = True
            if not self.ptt.start():
                self.handsfree.muted = False
                self.bar.set_listening(False)
        else:
            self.ptt.stop()

    def _talk_key(self, down: bool) -> None:
        if down:
            if self.ptt.active or self._mic_lent:
                return
            self.handsfree.muted = True
            self._hf_shown = False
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
                self.handsfree.muted = False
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
        if not self.ptt.active:
            return                    # you let go already: the whole sentence is on its way
        self._partial = text
        if self._voice_to == "bar":
            self.bar.set_text(text)
        else:
            self._post_listening()

    def _voice_final(self, text: str) -> None:
        self.handsfree.muted = False
        if text.strip():
            self._spoken_to = True
            self.handsfree.open_window()  # a follow-up needs no wake word
        if self._voice_to == "bar":
            self.bar.set_text(text, final=True)
            if text.strip() and self._auto_send():
                self._dictated = True
                self.bar.submit_now(text)  # you said it: do it, no Enter needed
                self._dictated = False
            return
        self._resume_after_voice()
        if text.strip():
            self.run_task(text)
        elif not self.session.running:
            self.hud.post({"state": "error", "text": "I didn't catch that", "buttons": [], "auto_hide_ms": 2200})

    def _auto_send(self) -> bool:
        return _on((self.cfg.voice or {}).get("auto_send", True))

    def _voice_error(self, msg: str) -> None:
        self.handsfree.muted = False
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

    # ------------------------------------------------------------ hands-free

    def _make_handsfree(self, cfg: Config) -> HandsFree:
        b = self.bridge
        from .window_commands import spoken
        self._early_problem = capacity.early_limit(cfg)
        shortcuts = spoken(sys.platform) if cfg.mode == "act" else ()
        return HandsFree(cfg, shortcuts=shortcuts, orders=wake.ORDERS if cfg.mode == "act" else (), on_command=b.hfCommand.emit, on_speech=b.hfSpeech.emit, on_level=b.hfLevel.emit,
                         on_wake=b.hfWake.emit, on_ignored=b.hfIgnored.emit, on_sleep=b.hfSleep.emit,
                         on_dismiss=b.hfDismiss.emit, on_error=b.hfError.emit, on_hold=self._hf_hold, on_other=b.hfOther.emit,
                         on_sending=b.hfSending.emit, on_called=b.hfCalled.emit,
                         on_early=None if self._early_problem or cfg.mode != "act" else self._hf_early,
                         on_words=None if self._early_problem else b.hfWords.emit, apps=_app_names,
                         on_barge=self.speaker.stop, said=self.speaker.said, speaking=lambda: self.speaker.speaking,
                         engaged=self._hf_engaged, busy=lambda: self.session.running)

    def _say(self, text: str) -> None:
        """Read a reply aloud: [voice] speak = auto (while hands-free listens), always or never. Any thread."""
        mode = str((self.cfg.voice or {}).get("speak", "auto")).lower()
        if mode in ("never", "false", "off", "0") or (mode == "auto" and not self.handsfree.active):
            return
        self.speaker.say(text)

    def _talk_ears(self) -> LocalEars | None:
        """What listens ahead while you hold the talk key: hands-free's own detector, or one like it. Not the window's thread."""
        if self._early_problem or self._voice_to != "hud":
            return None
        v = self.cfg.voice or {}
        self.ptt.early.on_app = self._hf_early if self.cfg.mode == "act" and _on(v.get("early", False)) else None      # type: ignore[union-attr]
        self.ptt.early.on_words = self._talk_words if _on(v.get("live_words", True)) and not self.ptt.local else None  # type: ignore[union-attr]
        if self.ptt.early.on_app is None and self.ptt.early.on_words is None:                                          # type: ignore[union-attr]
            return None
        ears = self.handsfree.ears
        if ears is not None and getattr(ears, "early", False):
            return ears
        if self._own_ears is None and wake.lib_path() is not None and wake.model_dir("early") is not None:
            self._own_ears = LocalEars(early=True)
        return self._own_ears

    def _talk_words(self, text: str) -> None:
        """Your words while you hold the talk key. A speech model on this computer writes its own. Any thread."""
        self.bridge.voicePartial.emit(text)

    def _hf_early(self, app: Said) -> None:
        """You are still speaking, and it began with "open <app> and …". Any thread; not the window's, which may be busy."""
        if not self.speaker.is_echo(f"open {app}"):
            self.session.begin_early(app, _app_names())

    def _hf_hold(self, on: bool, called: bool = False) -> None:
        """Somebody started talking while Jester works: it waits before its next click, long enough for a "stop" (2 s). Once it is
        clear that you mean Jester, until you have finished (6 s at most). Any thread."""
        control = self.session.control
        if control is None or not self.session.running:
            return
        if on:
            control.hold(6.0 if called or self.handsfree.listening_freely() else 2.0)
        else:
            control.release()

    def hands_free_wanted(self) -> bool:
        return _on((self.cfg.voice or {}).get("hands_free", False)) and bool(engine_for(self.cfg))

    def prepare_voice(self) -> None:
        """Start the Qt loop while the local wake model loads. Only the UI thread may start the mic."""
        hf = self.handsfree
        if not self.hands_free_wanted() or self._closed or self._hf_user_off or self._mic_lent or hf.active:
            return
        if not hf.clouds or hf.ears is not None:
            self.start_hands_free(greet=True)
            return
        if self._loading is hf:
            return
        self._loading = hf
        self._sync_tray()

        def load() -> None:
            try:
                ears = hf._open_ears()
            except Exception as exc:
                if not self._closed:
                    self.bridge.detectorReady.emit(hf, None, str(exc))
                return
            if self._closed:
                ears.close()
                return
            self.bridge.detectorReady.emit(hf, ears, "")

        threading.Thread(target=load, name="jester-wake-load", daemon=True).start()

    def _detector_ready(self, hf: HandsFree, ears: LocalEars | None, error: str) -> None:
        current = self._loading is hf
        if current:
            self._loading = None
        if (not current or self._closed or hf is not self.handsfree or hf.active
                or self._hf_user_off or self._mic_lent or not self.hands_free_wanted()):
            if ears is not None:
                ears.close()
            return
        if ears is None:
            self._hf_error(error or "The wake word detector could not start")
            return
        hf.ears = ears
        self.start_hands_free(greet=not self.ptt.active and not self.bar.isVisible())

    def start_hands_free(self, greet: bool = False) -> bool:
        """Open the microphone for hands-free use (jester app only). False if voice can't work yet."""
        if not self.hands_free_wanted() or self._mic_lent:
            return False
        v = self.cfg.voice or {}
        try:
            idle = float(v.get("ready_listen_s", 30))
        except (TypeError, ValueError):
            idle = 30.0
        word = self.handsfree.wake_word
        self.session.ready_idle_s = max(0.0, idle) if word else 0.0
        self.session.ready_text = "Listening for your next task"
        self.session.away_text = f"Say “{word.capitalize()}, …” for the next task" if word else ""
        if not self.handsfree.start():
            self.session.ready_text = "Ready for the next task"
            self.session.ready_idle_s = 0.0
            return False
        self._sync_tray()
        if greet and not self.session.running:
            later = (f"When the pill asks for it, or it's tucked away, start with “{word.capitalize()}, …”. "
                     if word else "")
            self.session.show_ready()
            sooner = (f"Jester can show your words and open apps while you are still speaking: Settings, Voice ({wake.megabytes('early')} MB, once). "
                      if self.handsfree.clouds and self.handsfree.early is not None and wake.model_dir("early") is None else "")
            if self.handsfree.clouds:
                hello = (f"Say “{word.capitalize()}, …” and what you want. I listen for that word on this computer; until I "
                         f"hear it, no sound goes to {names(self.handsfree.clouds)}. ")
            else:
                hello = f"I'm listening. Just say what you want. {later}"
            self.hud.post({"_keep": True, "reply": f"{hello}{sooner}Say “{word.capitalize() + ', ' if word else ''}stop listening” "
                                                   "to turn the microphone off."})
        return True

    def stop_hands_free(self) -> None:
        self._loading = None
        self.handsfree.stop()
        self.session.ready_text = "Ready for the next task"
        self.session.away_text = ""
        self.session.ready_idle_s = 0.0
        self._hf_shown = False
        self._sync_tray()

    def toggle_hands_free(self) -> None:
        """The tray tick: the same setting as in Setup, so it is still so after a restart."""
        if self.handsfree.active or self._loading is self.handsfree:
            self._hf_user_off = True
            self._keep_hands_free(False)
            self.stop_hands_free()
            return
        self._hf_user_off = False
        if engine_for(self.cfg):
            if self.handsfree.clouds and wake.problem(self.handsfree.wake_word):
                self._sync_tray()
                self.open_setup("voice")          # it needs its wake word files: Setup says what and how big
                return
            self._keep_hands_free(True)
        if not self.start_hands_free(greet=True):
            self._sync_tray()
            self.hud.post({"state": "error", "text": "Voice needs a key or a microphone", "buttons": [],
                           "auto_hide_ms": 2600})

    def _lend_mic(self, on: bool) -> None:
        """"Test my voice" has the microphone: hands-free and the talk key are off until it is done, so nothing is sent."""
        self._mic_lent = on
        if on:
            self.ptt.cancel()
            self.stop_hands_free()
        elif not self._hf_user_off:
            self.start_hands_free()
        self._sync_tray()

    def _keep_hands_free(self, on: bool) -> None:
        from jester_core import onboard

        self.cfg.voice = {**(self.cfg.voice or {}), "hands_free": on, "asked": True}
        try:
            onboard.save_values("voice", {"hands_free": on, "asked": True}, self.cfg.source or None)
        except Exception:  # a read-only or broken config.toml: it still holds until Jester closes
            log.exception("couldn't save the hands-free choice")

    def _show_mic(self) -> None:
        """Say who gets what you say, on the pill and in the tray, for as long as it can go to a service."""
        to = names(clouds(self.cfg)) if self.ptt.active else names(self.handsfree.sending_to())
        if to != self._mic_to:
            self._mic_to = to
            self.hud.post({"_mic": f"What you say goes to {to}" if to else ""})
            self._sync_tray()

    def _hf_sending(self) -> None:
        """The wake word was heard on this computer: the sentence goes to the speech model now."""
        self._spoken_to = True
        self._show_mic()
        if self.session.running or self.speaker.speaking:
            return
        if not self._hf_shown:
            self._hf_prev = self.hud.view.model.state
            self._hf_reminder = self.hud.view.model.text.startswith("Reminder")
        self._hf_shown = True
        self.hud.post({"state": "thinking", "text": "Got it…"})

    def _hf_engaged(self) -> bool:
        """Jester is waiting on you: no wake word needed (called from the listener thread)."""
        if self.handsfree.clouds and not self._spoken_to:
            return False    # you haven't spoken to it: a typed or scheduled task doesn't open the microphone
        if self.session.ui.asking or self.session.background.asking:
            return True
        if self.session.running:
            return False
        return self._hf_shown or (self.session.ready_open and self.hud.view.model.state == "ready")

    def _hf_speech(self, on: bool) -> None:
        if on and self.speaker.speaking:
            return  # most likely Jester's own voice; if it's you, your words stop it once they're heard
        if on:
            if self.ptt.active or self.session.running or not self.handsfree.listening_freely():
                return  # during a task, or before the wake word: listen quietly
            self._hf_listening()
        elif self._hf_shown and not self.session.running:
            self.hud.post({"state": "thinking", "text": "Got it…", "transcript": self._hf_said})

    def _hf_called(self) -> None:
        """You are still speaking, and it began with "Jester": show at once that you are heard."""
        if self.handsfree.holding:
            self._hf_hold(True, called=True)
        if not (self.ptt.active or self.session.running or self.speaker.speaking):
            self._hf_listening()

    def _hf_listening(self) -> None:
        if not self._hf_shown:
            self._hf_prev = self.hud.view.model.state
            self._hf_reminder = self.hud.view.model.text.startswith("Reminder")
        self._hf_shown = True
        self._level = 0.0
        self._hf_said = ""
        self.hud.post({"state": "listening", "text": "Listening…", "transcript": "", "level": 0.0, "buttons": ["stop"]})

    def _hf_words(self, text: str) -> None:
        """What this computer has heard so far. Only while the pill shows that it listens to you: never during a task."""
        if not self._hf_shown or self.session.running or self.speaker.speaking or self.hud.view.model.state != "listening":
            return
        self._hf_said = text
        self.hud.post({"state": "listening", "text": listening_text(text), "transcript": text, "level": self._level, "buttons": ["stop"]})

    def _hf_level(self, level: float) -> None:
        now = time.monotonic()
        if not self._hf_shown or now - self._hf_level_at < 0.06 or self.hud.view.model.state != "listening":
            return
        self._hf_level_at, self._level = now, level
        self.hud.post({"state": "listening", "text": listening_text(self._hf_said), "transcript": self._hf_said, "level": level,
                       "buttons": ["stop"]})

    def _hf_restore(self) -> None:
        if not self._hf_shown:
            return
        self._hf_shown = False
        if self.session.running:
            return
        if self._hf_prev in ("ready", "done", "listening", "thinking"):
            self.session.show_ready()
            if self._hf_reminder and self.scheduler is not None:
                self.scheduler.remind_again()
        else:
            self.hud.post({"state": "hidden"})

    def _hf_command(self, text: str) -> None:
        # A delayed duplicate signal must not replay a completed utterance.
        # A fresh utterance with the same words has its own ID.
        if isinstance(text, Said) and text.id:
            if text.id <= self._last_hf_id:
                return
            self._last_hf_id = text.id
        self._hf_shown = False
        self._spoken_to = True
        if self.bar.isVisible():
            self.bar.close_bar()
        self.run_task(text)

    def _hf_ignored(self, text: str) -> None:
        if text:
            log.debug("hands-free ignored (no wake word): %r", text[:60])
        self._hf_restore()

    def _hf_other(self) -> None:
        """A sentence for Jester that wasn't your voice ("Prefer my voice")."""
        self.session._toast("That didn't sound like you, so I left it. “Stop” works for everyone")

    def _hf_wake(self) -> None:
        self._spoken_to = True
        if self.session.running:
            self.session._toast("I'm listening")
            return
        if not self._hf_shown:
            self._hf_prev = self.hud.view.model.state
            self._hf_reminder = self.hud.view.model.text.startswith("Reminder")
        self._hf_shown = True
        self.hud.post({"state": "listening", "text": "Yes? I'm listening", "level": 0.0, "buttons": ["stop"]})
        follow = max(3.0, float(self.handsfree.follow_s or 0))
        self.later(int(follow * 1000), lambda: self._hf_restore()
                          if self._hf_shown and not self.handsfree.segmenter.speaking
                          and self.hud.view.model.state == "listening" else None)

    def _hf_sleep(self) -> None:
        self._hf_shown = False
        self._spoken_to = False
        self._hf_user_off = True
        self.session.ready_text = "Ready for the next task"
        self.session.away_text = ""
        self.session.ready_idle_s = 0.0
        self._sync_tray()
        talk = hotkey_label(self.hotkeys["talk"])
        if self.session.running:
            self.session._toast(f"Microphone off. Hold {talk} to talk")
            return
        self.hud.post({"state": "done", "text": "Microphone off", "buttons": [], "auto_hide_ms": 5000,
                       "reply": f"I've stopped listening. Hold {talk} to talk, or turn hands-free back on "
                                "from the tray icon."})

    def _hf_dismiss(self) -> None:
        self._hf_shown = False
        self._spoken_to = False
        self.session.hide()

    def _hf_error(self, msg: str) -> None:
        log.warning("hands-free: %s", msg)
        if not self.handsfree.active:  # the microphone itself failed
            self._sync_tray()
            if not self.session.running:
                self.hud.post({"state": "error", "text": msg[:120], "buttons": [], "auto_hide_ms": 4000})
            return
        shown = self._hf_shown
        self._hf_restore()
        if shown:
            self.session._toast(msg[:120])

    def _sync_tray(self) -> None:
        on = self.handsfree.active
        if self._hf_action is not None:
            self._hf_action.setChecked(on or self._loading is self.handsfree)
        word = self.handsfree.wake_word.capitalize()
        if self._mic_to:
            text = f"What you say goes to {self._mic_to}"
        elif self._loading is self.handsfree:
            text = "Loading the wake word detector… Microphone off"
        elif on and self.handsfree.clouds:
            text = f"Listening for “{word}” on this computer"
        elif on:
            text = "Listening; no sound leaves this computer"
        else:
            text = "Microphone off"
        if self._audio_action is not None:
            self._audio_action.setText(text)
        if self.tray is not None:
            self.tray.setToolTip(f"Jester · {text[0].lower() + text[1:]}" + (f" · {self._agents_said}" if self._agents_said else ""))
        (self._mic_timer.start if self.resident else self._mic_timer.stop)()

    # ------------------------------------------------------------ tray

    def _relabel(self) -> None:
        """The tray menu names your shortcuts."""
        self._key_actions["command_bar"].setText(f"New task…  ({hotkey_label(self.hotkeys['command_bar'])})")
        self._key_actions["stop"].setText(f"Stop  (Esc Esc / {hotkey_label(self.hotkeys['stop'])})")

    def add_tray(self) -> bool:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        tray = QSystemTrayIcon(jester_icon(), self.qapp)
        tray.setToolTip("Jester")
        menu = QMenu()
        hf = QAction("Hands-free listening", menu)
        hf.setCheckable(True)
        hf.setChecked(self.handsfree.active)
        hf.triggered.connect(lambda _checked=False: self.toggle_hands_free())
        menu.addAction(hf)
        self._hf_action = hf
        self._agents_action = QAction("", menu)
        self._agents_action.setVisible(False)
        self._agents_action.triggered.connect(lambda _=False: self._agents_stop())
        menu.addAction(self._agents_action)
        self._audio_action = QAction("Microphone off", menu)      # who gets what you say, right now
        self._audio_action.setEnabled(False)
        menu.addAction(self._audio_action)
        menu.addSeparator()
        for label, fn in ((f"New task…  ({hotkey_label(self.hotkeys['command_bar'])})", self.open_bar),
                          (f"Stop  (Esc Esc / {hotkey_label(self.hotkeys['stop'])})", self.session.stop),
                          ("Settings…", lambda _=False: self.open_setup()),
                          ("Tools…", self.open_tools),
                          ("Parallel tasks…", lambda _=False: self.open_tools(parallel=True)),
                          ("External agents (MCP)…", lambda _=False: self.open_tools(agents=True)),
                          ("Active tasks…", self.open_tasks),
                          ("Performance…", self.open_performance),
                          ("Task logs…", self.open_logs),
                          ("Check for updates…", self.check_updates),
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
        self._key_actions = {name: next(a for a in menu.actions() if a.text().startswith(start))
                             for name, start in (("command_bar", "New task"), ("stop", "Stop"))}
        self._sync_tray()
        return True

    def _tasks_changed(self, posted: float | None = None) -> None:
        s = self.session
        if posted is not None:
            s.background.admission.report_ui_delay(time.monotonic() - posted)
        count = int(bool(s.current))
        for lane in s.background._lanes():
            job = lane.current
            if job:
                count += 1
                if job.team:
                    count += sum(not job.team.finished(i) for i in range(1, len(job.team.children) + 1))
        self.hud.view.task_count = count
        self.hud.update()

    def open_tasks(self) -> None:
        from .active_tasks import ActiveTasks
        if getattr(self, "_tasks", None) is None:
            self._tasks = ActiveTasks(self.session)
        self._tasks.present(self.hud)

    def open_performance(self) -> None:
        from .performance import Performance
        if getattr(self, "_performance", None) is None:
            self._performance = Performance(self)
        if self._performance.isVisible():
            self._performance.refresh()
        self._performance.show()
        self._performance.raise_()
        self._performance.activateWindow()

    def open_logs(self) -> None:
        from .task_logs import TaskLogs

        if getattr(self, "_logs", None) is None:
            self._logs = TaskLogs()
            self._logs.setWindowIcon(jester_icon())
        self._logs.refresh(self.cfg.log.get("dir") or "")
        self._logs.show()
        self._logs.raise_()
        self._logs.activateWindow()

    def check_updates(self) -> None:
        """Settings, About: it looks at once, and the buttons there do the rest."""
        self.open_setup("about")
        self._setup.about.updates.check()

    def look_for_updates(self) -> None:
        """Once a day, if you turned it on (Settings, Behaviour): a notice, and only when there is a newer version. With
        "Get updates ready" it is also downloaded, checked and tried. You decide when Jester restarts."""
        from jester_core import updates

        from . import updater
        want = self.cfg.desktop or {}
        if not want.get("update_check") or not updates.due():
            return

        def look() -> None:
            try:
                offer = updater.look()
                if offer is None or offer.version in (updater.refused(), updater.ready()):
                    return
                if want.get("update_ready") and offer.name and not updater.cannot(updater.root()):
                    updater.get(offer, stop=lambda: self._closed)
                    self.bridge.notice.emit(f"Jester {offer.version} is ready", "Restart into it in Settings → About.")
                else:
                    self.bridge.notice.emit("A newer Jester is out", f"Jester {offer.version} is out. Settings → About gets it.")
            except (updater.UpdateError, updater.Stopped, OSError):
                pass                                # it looks again tomorrow; the button says what is wrong
        threading.Thread(target=look, name="jester-update", daemon=True).start()

    def _busy_now(self) -> str:
        busy = self.session.running or self.session.background.running
        return "A task is running. Let it finish or stop it first." if busy else ""

    def open_setup(self, page: str = "") -> None:
        """The setup window (paste a key, pick a model). Saving reloads the config for the next task."""
        from .setup_window import SetupWindow

        if getattr(self, "_setup", None) is not None and self._setup.isVisible():
            if page == "about":
                self._setup.show_page(self._setup.page_ids.index(page))
            self._setup.raise_()
            self._setup.activateWindow()
            return
        old, self._setup = getattr(self, "_setup", None), None
        if old is not None and not old.voice.busy():     # one that still fetches the wake word files finishes that
            old.deleteLater()                        # closed windows stayed in memory: 37 MB each time
        self._setup = SetupWindow(self.cfg, on_saved=self.reload_config, on_mic=self._lend_mic,
                                  forget_history=self.bar.forget_history)
        self._setup.on_performance = self.open_performance
        self._setup.about.updates.on_restart = self.quit
        self._setup.about.updates.not_now = self._busy_now
        self._setup.on_agents = lambda: self.open_tools(agents=True)
        self._setup.on_tool_link = self._show_tool_link
        self._setup.setWindowIcon(jester_icon())
        if page in ("voice", "about"):
            self._setup.show_page(self._setup.page_ids.index(page))
        self._setup.show()
        self._setup.raise_()
        self._setup.activateWindow()

    def _parallel_task(self, text: str) -> None:
        if text not in ("stop swarm", "swarm status") and (self.session.ui.asking or self.session.background.asking):
            self.session._toast("Answer the pending question before starting a new task")
            return
        self._typed(text)

    def _show_tool_link(self, page: str, widget: str) -> None:
        self.open_tools()
        tools = self._tools
        index = next(i for i, row in enumerate(tools.shell.rows) if row.text() == page)
        tools.shell.show_page(index)
        target = getattr(tools, widget)
        pane = tools.shell.pages.currentWidget()
        # Wait for Qt to lay out the newly shown pane, including disabled controls.
        QTimer.singleShot(0, tools, lambda: pane.ensureWidgetVisible(target, 16, 54))

    def open_tools(self, *, parallel: bool = False, agents: bool = False) -> None:
        """Browser, folders, connections, skills."""
        from .tools_window import ToolsWindow

        if getattr(self, "_tools", None) is None:
            self._tools = ToolsWindow(lambda: self.cfg, lambda: self.kit, self.reload_tools, together=self.together,
                                      admission=self.session.background.admission, runner=self.session, get_link=self.agents)
            self._tools.setWindowIcon(jester_icon())
            self._tools.on_restart, self._tools.not_now = self.quit, self._busy_now
        self._tools.on_task = self._parallel_task if self.session.resident else None
        if agents:
            self._tools.shell.show_page(self._tools.agents_index)
        if parallel:
            self._tools.shell.show_page(self._tools.parallel_index)
        if self._tools.shell.pages.currentIndex() == self._tools.parallel_index:
            self._tools.check_pc()
        self._tools.on_schedules = lambda: self.scheduler.wake() if self.scheduler is not None else None
        self._tools.refresh()
        self._tools.show()
        self._tools.raise_()
        self._tools.activateWindow()

    # ------------------------------------------------------------ programs that use this Jester

    def agents(self) -> Any:
        """The one link to them, for the whole app."""
        if self._agent_link is None:
            from . import agent_home
            from .agent_link import AgentLink
            agent_home.point()              # their configurations name a link that shows here, wherever "here" is now
            self._agent_link = AgentLink(self.session)
            self._agent_link.changed.connect(self._agents_changed)
            self._agent_link.start()
        return self._agent_link

    def start_agents(self) -> None:
        """Be there for the programs you connected once. Without any, nothing is loaded."""
        from . import agent_home
        if self._closed or self._agent_link is not None or not agent_home.programs():
            return
        link = self.agents()
        if getattr(sys, "frozen", False):
            names = {c: p.name for c, p in link.programs.items()}

            def look() -> None:
                from . import clients
                lost = [name for c, name in names.items() if clients.status(c).state == "moved"]
                if lost:
                    self.bridge.agentsLost.emit(f"{' and '.join(lost)} still start{'s' if len(lost) == 1 else ''} Jester from where it was before. Open Tools → External agents and press Repair.")
            threading.Thread(target=look, name="jester-agents-look", daemon=True).start()

    def _agents_stop(self) -> None:
        for p in list(self._agent_link.programs.values()):
            self._agent_link.take(p)

    def _agents_changed(self) -> None:
        """Who has access stands in the tray menu, and who can see the screen on the screen itself. A click on either ends it."""
        link = self._agent_link
        if link is None or self._closed:
            return
        on = [p for p in link.programs.values() if link.on(p)]
        see = [p for p in on if p.share != "off" and p.run != "agent"]
        if see and self._share_pill is None:
            from .agent_pill import SharePill
            self._share_pill = SharePill(self._agents_stop)
        if self._share_pill is not None:
            self._share_pill.tell([p.name for p in see], any(s.watching for s in link._sessions()))
        said = f"{', '.join(p.name for p in on)} {'have' if len(on) > 1 else 'has'} access" if on else ""
        if said != self._agents_said:
            self._agents_said = said
            if self._agents_action is not None:
                self._agents_action.setText(f"{said}. Disconnect")
                self._agents_action.setVisible(bool(said))
            self._sync_tray()

    def reload_config(self) -> None:
        from jester_core import config as jconfig

        try:
            cfg = jconfig.load(self.cfg.source or None)
        except Exception:  # a broken config.toml must not take the app down; keep the old one
            log.exception("config reload failed")
            return
        self.cfg = cfg
        self.session.cfg = cfg
        self._apply(cfg)
        self.ptt.configure(cfg)       # a new key or model means a new speech engine, here too
        self.speaker.configure(cfg)
        self._new_kit()
        was = self.handsfree.active
        self.handsfree.stop()
        self.handsfree = self._make_handsfree(cfg)  # a new key means a new speech engine
        if self.hands_free_wanted() and not self._hf_user_off:
            self.start_hands_free(greet=not was)
        else:
            self.stop_hands_free()

    def _apply(self, cfg: Config) -> None:
        """What can change while Jester runs: the look, the shortcuts, what "morning" means."""
        vault.use(bool(cfg.log.get("encrypt", True)))
        self.session.prune_history()
        self._away(cfg)
        self.hud.style(cfg.appearance)
        rm = _motion_choice(cfg, None)
        self.hud.set_reduce_motion(plat.reduce_motion() if rm is None else rm)
        look.set_text_size(cfg.appearance.get("text"))
        schedule.use_times(cfg.schedules)
        self.bar.set_history_size(int(cfg.log.get("history", 50)))
        hk = {**DEFAULT_HOTKEYS, **dict((cfg.desktop or {}).get("hotkeys") or {})}
        if hk != self.hotkeys:
            self.hotkeys = hk
            self.session.guard.use_hotkeys(hk)
            self.bar.set_talk_hint(hotkey_label(hk["talk"]))
            if self.tray is not None:
                self._relabel()

    def reload_tools(self) -> None:
        """Folders, connections or the browser changed: use the new set from the next task on."""
        from jester_core import config as jconfig

        try:
            self.cfg = self.session.cfg = jconfig.load(self.cfg.source or None)
        except Exception:
            log.exception("config reload failed")
            return
        self._new_kit()

    def _new_kit(self) -> None:
        old, self.kit = self.kit, Kit(self.cfg, wait_s=2.0, link=self.kit.browser)
        if old.browser is not None and old.browser is not self.kit.browser:
            old.browser.stop()  # free the port before the new one asks for it
            prepare(self.kit.browser)
        if self.together is not None:
            self.kit.extra = self.together.tools
        self.kit.start()
        self.session.kit = self.kit
        threading.Thread(target=old.close, args=(self.kit.browser,), name="jester-tools-close", daemon=True).start()

    def timer(self, ms: int, fn: Callable[[], Any], once: bool = False) -> QTimer:
        """A timer that quit() stops. This class is no QObject, so Qt can't see it go: a timer that outlives it, or holds
        one of its methods only weakly (`connect(self.method)`), calls into freed memory. Always a lambda, always this."""
        t = QTimer(self.bridge, interval=ms, singleShot=once)
        self._timers.append(t)

        def fire() -> None:
            if once and t in self._timers:
                self._timers.remove(t)
                t.deleteLater()
            if not self._closed:
                fn()
        t.timeout.connect(lambda: fire())
        return t

    def later(self, ms: int, fn: Callable[[], Any]) -> None:
        self.timer(ms, fn, once=True).start()

    def quit(self) -> None:
        self._closed = True
        if self._agent_link is not None:
            self._agent_link.close()
        if self._share_pill is not None:
            self._share_pill.close()
        for t in self._timers:
            t.stop()
        if self.scheduler is not None:
            self.scheduler.close()
        self.session.stop()
        if self.together is not None:
            self.together.close()
        self.kit.close()
        self.ptt.cancel()
        self.handsfree.stop()
        self.session.guard.stop_listening()
        self.qapp.quit()

    def exec(self) -> int:
        # Let Python see Ctrl+C while Qt's loop runs.
        signal.signal(signal.SIGINT, lambda *_: self.quit())
        tick = QTimer()
        tick.timeout.connect(lambda: None)
        tick.start(200)
        return self.qapp.exec()


def jester_icon() -> QIcon:
    """Jester's three juggled balls: the tray's and the windows' icon."""
    return app_icon()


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


def _tidy_updates() -> None:
    from . import updater
    updater.tidy()


def run_resident(cfg: Config, *, router: Any = None, theme: str | None = None, reduce_motion: bool | None = None,
                 open_bar: bool = False, tools_page: str | None = None, tee: Callable[[dict[str, Any]], None] | None = None,
                 say: Callable[[str], None] = print) -> int:
    app = DesktopApp(cfg, router=router, theme=theme, reduce_motion=reduce_motion, tee=tee, resident=True)
    listening = app.session.start_listening()
    tray = app.add_tray()
    app.later(1200, app.start_agents)
    from jester_core import onboard

    setup_page = None
    needs_setup = onboard.needs_setup(cfg)
    if needs_setup:
        say("No model is set up yet: the setup window is open. Paste an OpenRouter or Gemini key there.")
        setup_page = ""
    elif not cfg.voice.get("hands_free") and not cfg.voice.get("asked"):
        say("How do you want to talk to Jester? The setup window is open.")
        setup_page = "voice"
    defer_bar = (setup_page is not None or bool(tools_page)) and not (listening or tray)

    def initial_tools() -> None:
        if app._closed:
            return
        app.open_tools(agents=tools_page == "external-agents", parallel=tools_page == "parallel")
        if not listening:
            app._tools.finished.connect(lambda _: app.bar.open() if not app._closed else None,
                                        Qt.ConnectionType.SingleShotConnection)

    if setup_page is not None:
        def first_setup() -> None:
            app.open_setup(setup_page)
            if tools_page:
                app._setup.finished.connect(lambda _: initial_tools(), Qt.ConnectionType.SingleShotConnection)
            elif defer_bar:
                # Setup takes focus. Opening the fallback bar before it would dismiss
                # the bar and quit the whole app before the user could save settings.
                app._setup.finished.connect(lambda _: app.bar.open() if not app._closed else None)
        app.later(100, first_setup)
    elif tools_page:
        app.later(0, initial_tools)
    hk = app.hotkeys
    note = app.session.recovery_note()
    if note:  # a crash cut a task off last time: offer it back, never re-run it on its own
        say(note)
        app.later(1800, lambda: app.session.show_card("Unfinished from last time", note, ["hide"]))
    if app.together is not None:
        app.later(1500, lambda: app.together.start())

    def up() -> None:                    # tells a waiting update that this version runs (updater.py)
        from . import updater
        told = updater.started()
        if told:
            app.session.show_card(told, "", ["hide"])
    app.later(2000, up)
    app.later(90_000, lambda: threading.Thread(target=_tidy_updates, name="jester-tidy", daemon=True).start())
    app.timer(3_600_000, lambda: app.look_for_updates()).start()
    app.later(20_000, lambda: app.look_for_updates())
    app.later(12_000 if note else 4000, lambda: app.start_schedules())    # let what is said at the start be read first
    app.later(1200, launcher.warm)       # so that "open Chrome" starts it at once
    app.later(2500, lambda: app.session.warm())       # and so that the first task starts like the others
    if not needs_setup and app.hands_free_wanted():
        app.prepare_voice()
        word, to = app.handsfree.wake_word.capitalize(), app.handsfree.clouds
        say(f"Starting hands-free: say “{word}, …”. This computer listens for that word; until it hears it, nothing goes to {names(to)}."
            if to else "Hands-free: just talk" + (f" (say “{word}, …” when the pill is away)." if word else ".")
            + " Speech becomes text on this computer.")
        say("“Stop listening” turns the microphone off.")
    if listening:
        say(f"Jester is ready.  {hotkey_label(hk['command_bar'])}: new task  ·  hold {hotkey_label(hk['talk'])}: talk"
            f"  ·  Esc Esc or {hotkey_label(hk['stop'])}: stop  ·  {hotkey_label(hk['panel'])}: details")
    else:
        say("The command bar will open when you close Tools." if tools_page else
            "The command bar will open after setup." if defer_bar else
            "Global hotkeys are unavailable on this desktop (see README: Wayland). The command bar is open instead.")
        open_bar = True
    say("Tray icon: click for a new task." if tray else "Ctrl+C here quits Jester.")
    if not (listening or tray):
        app.bar.closed.connect(lambda: None if app.session.running else app.quit())  # no other way back in
    if open_bar and not defer_bar and not tools_page:
        app.later(0, lambda: app.bar.open())
    return app.exec()
