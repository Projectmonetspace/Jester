"""Setup → Voice: how you talk to Jester. Hold to talk (new installs), or hands-free if you choose it."""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QLabel, QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget

from jester_core import config as jconfig
from jester_core import onboard, wake
from jester_core.voice import clouds, engine_for

from .commandbar import hotkey_label
from .guard import DEFAULT_HOTKEYS

STYLE = """
QRadioButton { color: #F4F4F6; font-size: 14px; font-weight: 600; spacing: 10px; padding: 6px 2px; }
QRadioButton:focus { border: 1px solid #FFFFFF; border-radius: 8px; }
QRadioButton:disabled { color: #A3A3B2; }
QRadioButton::indicator { width: 12px; height: 12px; border: 2px solid #A3A3B2; border-radius: 8px; background: transparent; }
QRadioButton::indicator:checked { width: 6px; height: 6px; border: 5px solid #FFFFFF; background: #12121A; }
QRadioButton::indicator:disabled { border-color: #55555F; }
QCheckBox { color: #F4F4F6; font-size: 14px; font-weight: 600; spacing: 10px; padding: 6px 2px; }
QCheckBox:focus { border: 1px solid #FFFFFF; border-radius: 8px; }
QCheckBox:disabled { color: #A3A3B2; }
QProgressBar { background: rgba(255,255,255,0.10); border: 0; border-radius: 4px; max-height: 8px; }
QProgressBar::chunk { background: #C4B5FD; border-radius: 4px; }
"""


def is_on(cfg: jconfig.Config, key: str = "hands_free") -> bool:
    return str((cfg.voice or {}).get(key, False)).lower() not in ("false", "0", "no", "off", "")


def names(services: list[str]) -> str:
    return " or ".join(filter(None, (", ".join(services[:-1]), services[-1]))) if services else ""


class VoicePage(QWidget):
    _progress = Signal(float)
    _fetched = Signal(str, str)     # which files ("en", "hi"), and "" when they are here, else what went wrong

    def __init__(self, get_cfg: Callable[[], jconfig.Config], saved: Callable[[Any], None],
                 say: Callable[[str, str], None], on_mic: Callable[[bool], None] = lambda on: None) -> None:
        super().__init__()
        self.setObjectName("pane")
        self.setStyleSheet(STYLE)
        self.get_cfg, self.saved, self.say = get_cfg, saved, say
        self.on_mic = on_mic                              # the voice test needs the microphone for itself
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 8, 4, 8)
        lay.setSpacing(4)
        head = QLabel("How do you want to talk to Jester?")
        head.setObjectName("title")
        lay.addWidget(head)
        lay.addSpacing(8)
        group = QButtonGroup(self)
        self.hold, self.hands = QRadioButton("Hold a key to talk"), QRadioButton("Hands-free")
        self.hold_note, self.hands_note = QLabel(), QLabel()
        for radio, note in ((self.hold, self.hold_note), (self.hands, self.hands_note)):
            group.addButton(radio)
            note.setObjectName("dim")
            note.setWordWrap(True)
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setContentsMargins(28, 0, 0, 12)
            note.setBuddy(radio)
            lay.addWidget(radio)
            lay.addWidget(note)
        self.get = QPushButton("Try the download again")
        self.get.setAutoDefault(False)
        self.get.clicked.connect(lambda: self.choose(True))
        self.hindi = QCheckBox("I also speak Hindi")
        self.hindi_note = QLabel()
        self.hindi_note.setObjectName("dim")
        self.hindi_note.setWordWrap(True)
        self.hindi_note.setContentsMargins(28, 0, 0, 12)
        self.hindi_note.setBuddy(self.hindi)
        lay.addWidget(self.hindi)
        lay.addWidget(self.hindi_note)
        self.hindi.clicked.connect(self.choose_hindi)
        self.test = QPushButton("Test my voice")
        self.test.setAutoDefault(False)
        self.test.clicked.connect(self.run_test)
        self.test_note = QLabel()
        self.test_note.setObjectName("dim")
        self.test_note.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        lay.addWidget(self.get, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.test, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.test_note)
        lay.addStretch(1)
        self.hold.clicked.connect(lambda: self.choose(False))
        self.hands.clicked.connect(lambda: self.choose(True))
        self._progress.connect(lambda x: self.bar.setValue(int(x * 100)))
        self._fetched.connect(self._got_files)
        self.reload()

    def reload(self) -> None:
        cfg = self.get_cfg()
        v = cfg.voice or {}
        word = str(v.get("wake_word") or "jester").strip().capitalize()
        talk = hotkey_label({**DEFAULT_HOTKEYS, **dict((cfg.desktop or {}).get("hotkeys") or {})}["talk"])
        engine, services = engine_for(cfg), clouds(cfg)
        to = names(services)
        self.hold_note.setText(f"Hold {talk} and speak, then let go. The microphone is off the rest of the time."
                               + (f" What you say goes to {to} to be turned into text." if to else ""))
        if not engine:
            text = "Needs a speech model: add an OpenRouter, Gemini or Groq key on the Providers page first."
        elif not services:
            text = (f"The microphone stays open while Jester runs. Say “{word}, …” and what you want. "
                    "Speech is turned into text on this computer, so no sound leaves it.")
        else:
            text = (f"The microphone stays open while Jester runs. Say “{word}, …” and what you want.\n"
                    f"This computer listens for “{word}” itself: until it hears that, no sound leaves the computer.\n"
                    f"Then that sentence goes to {to} to be turned into text, and so do follow-ups: what you say in the "
                    f"next {int(float(v.get('follow_s', 20) or 0))} seconds, while Jester waits for your next task, or when it "
                    "asks you something. Jester shows it while that is so.")
            if (why := wake.problem()) and wake.lib_path() is None:
                text += f"\n{why}"
            elif why:
                text += f"\nChoosing this downloads the wake word files once ({wake.megabytes()} MB, from alphacephei.com)."
        self.hands_note.setText(text)
        self.hands.setEnabled(bool(engine) and not (services and wake.lib_path() is None) or is_on(cfg))
        (self.hands if is_on(cfg) else self.hold).setChecked(True)
        here = bool(services) and wake.lib_path() is not None      # this computer listens for the words itself
        self.hindi.setVisible(here)
        self.hindi_note.setVisible(here)
        self.hindi.setChecked(is_on(cfg, "hindi"))
        self.hindi.setEnabled(not self._busy)
        self.hindi_note.setText("Hands-free also listens for “ruko”, “ruk jao”, “bas” and “band karo” the way Hindi speakers "
                                "say them, on this computer."
                                + ("" if wake.model_dir("hi") else f" Downloads {wake.megabytes('hi')} MB once, from alphacephei.com."))
        self.test.setVisible(here)
        self.test_note.setVisible(here)
        ready = here and not wake.problem()
        self.test.setEnabled(ready and not self._busy)
        self.test_note.setText(f"Say “{word}” and each stop word 5 times and see how many are heard. Nothing is sent or saved."
                               if ready else "The voice test needs the wake word files: choose Hands-free first.")
        self.bar.setVisible(self._busy)
        self.get.setVisible(is_on(cfg) and bool(services) and not self._busy and wake.lib_path() is not None
                            and wake.model_dir() is None)

    def choose(self, on: bool) -> None:
        cfg = self.get_cfg()
        if on and clouds(cfg) and wake.problem():
            if wake.lib_path() is not None:
                self.hands.setChecked(True)               # also when it is the second try
                self._download("en")
            return
        self._save(on)

    def choose_hindi(self, on: bool) -> None:
        if on and wake.model_dir("hi") is None:
            self._download("hi")
        else:
            self._save_hindi(on)

    def _save_hindi(self, on: bool) -> None:
        self.saved(onboard.save_values("voice", {"hindi": on}, self.get_cfg().source or None))
        self.say("Hindi stop words are on." if on else "Hindi stop words are off.", "ok")

    def run_test(self) -> None:
        from .voice_test import VoiceTest

        v = self.get_cfg().voice or {}
        self.on_mic(True)
        try:
            t = VoiceTest(str(v.get("wake_word") or "jester"), hindi=is_on(self.get_cfg(), "hindi") and bool(wake.model_dir("hi")),
                          pause_s=float(v.get("pause_s", 0.7) or 0.7), parent=self)
            t.begin()
            t.exec()
        finally:
            self.on_mic(False)

    def _save(self, on: bool) -> None:
        self.saved(onboard.save_values("voice", {"hands_free": on}, self.get_cfg().source or None))
        self.say("Hands-free is on. The tray icon turns it off." if on else "Hands-free is off: hold the key to talk.", "ok")

    def _download(self, lang: str) -> None:
        if self._busy:
            return
        self._busy = True
        self.hindi.setEnabled(False)
        self.test.setEnabled(False)
        self.bar.setValue(0)
        self.bar.show()
        self.get.hide()
        self.say("Getting the Hindi stop word files…" if lang == "hi" else "Getting the wake word files…", "info")

        def work() -> None:
            try:
                wake.fetch_model(self._progress.emit, lang=lang)
                self._fetched.emit(lang, "")
            except Exception as e:  # noqa: BLE001 - offline, disk full…
                self._fetched.emit(lang, str(e) or type(e).__name__)
        threading.Thread(target=work, name="jester-wake-files", daemon=True).start()

    def _got_files(self, lang: str, error: str) -> None:
        self._busy = False
        if error:
            self.reload()
            self.get.setVisible(lang == "en")
            self.say(error, "error")
        elif lang == "hi":
            self._save_hindi(True)
        elif self.hands.isChecked():
            self._save(True)
        else:
            self.reload()                                 # you changed your mind while it was loading
