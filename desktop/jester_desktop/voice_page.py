"""Setup → Voice: how you talk to Jester. Hold to talk (new installs), or hands-free if you choose it."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget

from jester_core import config as jconfig
from jester_core import my_voice, onboard, wake
from jester_core.voice import clouds, engine_for

from . import capacity
from .commandbar import hotkey_label
from .guard import DEFAULT_HOTKEYS
from .widgets import renamed

log = logging.getLogger(__name__)

HINDI_WHY = ("Jester then hears “ruko”, “ruk jao” and “band karo” better when you stop it by voice. In our test with real "
             "voices, “ruko” inside a sentence was heard 9 times in 10 instead of 3 in 4. It runs on this computer: no extra sound "
             "is sent. It takes about 100 MB more memory while Jester listens.")


EARLY_WHY = ("Say “Jester, open Chrome and …” and Chrome opens while you are still speaking. Only opening an app may begin early, never "
             "a click or typing. It runs on this computer: no extra sound is sent, and none sooner. It takes about 50 MB more memory "
             "while Jester listens. English commands only.")


MINE_WHY = ("In hands-free, Jester then leaves out sentences that are clearly someone else's: they aren't sent and nothing happens. You "
            "say five sentences once. This computer keeps a list of numbers about your voice, never the sound. It is a preference, not a "
            "lock: a voice like yours can pass, questions still need your click, and “stop” works for everyone. While it is on, apps no "
            "longer open before you finish the sentence.")


def answered(cfg: jconfig.Config, key: str) -> bool:
    """You said yes or no to this. Until then, Setup asks."""
    return (cfg.voice or {}).get(key) is not None


def is_on(cfg: jconfig.Config, key: str = "hands_free") -> bool:
    return str((cfg.voice or {}).get(key) or False).lower() not in ("false", "0", "no", "off", "")


def names(services: list[str]) -> str:
    return " or ".join(filter(None, (", ".join(services[:-1]), services[-1]))) if services else ""


def card(radio: QRadioButton, note: QLabel | None = None) -> QFrame:
    """One choice: brighter with a white border and a tick when it is chosen. A click anywhere on it chooses it."""
    box = Card()
    box.radio = radio
    lay = QVBoxLayout(box)
    lay.setContentsMargins(16, 6, 16, 6 if note is None else 16)
    lay.setSpacing(0)
    lay.addWidget(radio)
    if note is not None:
        lay.addWidget(note)
    radio.toggled.connect(lambda on: renamed(box, "picked" if on else "card"))
    return box


class Card(QFrame):
    radio: QRadioButton

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("card")

    def mouseReleaseEvent(self, e: Any) -> None:  # noqa: N802
        if self.rect().contains(e.position().toPoint()):
            self.radio.click()


class VoicePage(QWidget):
    _progress = Signal(float)
    _fetched = Signal(str, str)     # which files ("en", "hi", "early"), and "" when they are here, else what went wrong

    def __init__(self, get_cfg: Callable[[], jconfig.Config], saved: Callable[[Any], None],
                 say: Callable[[str, str], None], on_mic: Callable[[bool], None] = lambda on: None) -> None:
        super().__init__()
        self.setObjectName("pane")
        self.get_cfg, self.saved, self.say = get_cfg, saved, say
        self.on_mic = on_mic                              # the voice test needs the microphone for itself
        self._busy = self._want_hindi = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 20)
        lay.setSpacing(8)
        head = QLabel("How do you want to talk to Jester?")
        head.setObjectName("title")
        lay.addWidget(head)
        lay.addSpacing(8)
        group = QButtonGroup(self)
        self.hold, self.hands = QRadioButton("Hold a key to talk"), QRadioButton("Hands-free")
        self.hold_note, self.hands_note = QLabel(), QLabel()
        self.cards = []
        for radio, note in ((self.hold, self.hold_note), (self.hands, self.hands_note)):
            group.addButton(radio)
            note.setObjectName("dim")
            note.setWordWrap(True)
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setContentsMargins(30, 0, 0, 0)
            note.setBuddy(radio)
            self.cards.append(card(radio, note))
            lay.addWidget(self.cards[-1])
        lay.addSpacing(8)
        self.get = QPushButton("Try the download again")
        self.get.setAutoDefault(False)
        self.get.clicked.connect(lambda: self.choose(True))
        self.hindi = QWidget()                            # a question of its own: a tick box was easy to miss
        ask = QVBoxLayout(self.hindi)
        ask.setContentsMargins(0, 8, 0, 12)
        ask.setSpacing(8)
        q = QLabel("Do you also speak Hindi?")
        q.setObjectName("title")
        self.hindi_note = QLabel(HINDI_WHY)
        self.hindi_note.setObjectName("dim")
        self.hindi_note.setWordWrap(True)
        self.hindi_yes, self.hindi_no = QRadioButton(), QRadioButton("No, only English")
        self._hindi_group = QButtonGroup(self)
        ask.addWidget(q)
        ask.addWidget(self.hindi_note)
        ask.addSpacing(8)
        for radio in (self.hindi_yes, self.hindi_no):
            self.cards.append(card(radio))
            ask.addWidget(self.cards[-1])
        for radio in (self.hindi_yes, self.hindi_no):
            self._hindi_group.addButton(radio)
            radio.setAccessibleDescription(HINDI_WHY)
        lay.addWidget(self.hindi)
        self.hindi_yes.clicked.connect(lambda: self.choose_hindi(True))
        self.hindi_no.clicked.connect(lambda: self.choose_hindi(False))
        self.early = QWidget()
        sooner = QVBoxLayout(self.early)
        sooner.setContentsMargins(0, 0, 0, 12)
        sooner.setSpacing(8)
        q = QLabel("Open apps while you are still speaking")
        q.setObjectName("title")
        self.early_note = QLabel(EARLY_WHY)
        self.early_note.setObjectName("dim")
        self.early_note.setWordWrap(True)
        self.early_get = QPushButton()
        self.early_get.setAutoDefault(False)
        self.early_get.setAccessibleDescription(EARLY_WHY)
        self.early_get.clicked.connect(self.choose_early)
        for part in (q, self.early_note):
            sooner.addWidget(part)
        sooner.addWidget(self.early_get, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.early)
        self.mine = QWidget()
        own = QVBoxLayout(self.mine)
        own.setContentsMargins(0, 0, 0, 12)
        own.setSpacing(8)
        q = QLabel("Prefer my voice")
        q.setObjectName("title")
        self.mine_note = QLabel(MINE_WHY)
        self.mine_note.setObjectName("dim")
        self.mine_note.setWordWrap(True)
        own.addWidget(q)
        own.addWidget(self.mine_note)
        self.mine_get, self.mine_again, self.mine_del = QPushButton(), QPushButton("Teach it again"), QPushButton("Delete my voice")
        line = QHBoxLayout()
        for b, do in ((self.mine_get, self.choose_mine), (self.mine_again, self.learn_voice), (self.mine_del, self.forget_voice)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, do=do: do())
            line.addWidget(b)
        line.addStretch(1)
        own.addLayout(line)
        self.mine_get.setAccessibleDescription(MINE_WHY)
        lay.addWidget(self.mine)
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
        self.hindi.setVisible(here and self.hands.isChecked())
        self.hindi_yes.setText("Yes, I also speak Hindi" + ("" if wake.model_dir("hi") else
                                                            f" (downloads {wake.megabytes('hi')} MB once, from alphacephei.com)"))
        early = wake.model_dir("early") is not None
        problem = capacity.early_limit(cfg)
        self.early.setVisible(bool(problem) or bool(engine) and wake.lib_path() is not None)
        self.early_note.setText(EARLY_WHY + " Use the talk hotkey with the command bar closed"
                                + (" or hands-free with cloud transcription." if services else "."))
        self.early_get.setText(("Turn it off" if is_on(cfg, "early") else "Turn it on") if early else
                               f"Get the files ({wake.megabytes('early')} MB once, from alphacephei.com)")
        if problem:
            self.early_note.setText(problem)
            self.early_get.setText("Unavailable on this PC")
        self.early_get.setAccessibleDescription(self.early_note.text())
        self.early_get.setEnabled(not self._busy and not problem)
        known, missing = my_voice.saved() is not None, my_voice.problem()
        self.mine.setVisible(known or bool(engine) and wake.lib_path() is not None)
        self.mine_get.setText(f"Get the files ({my_voice.megabytes()} MB once, from alphacephei.com)" if missing else
                              "Teach it my voice" if not known else "Turn it off" if is_on(cfg, "mine") else "Turn it on")
        self.mine_get.setEnabled(not self._busy)
        self.mine_again.setVisible(known and not missing)
        self.mine_del.setVisible(known)
        yes = self._want_hindi or is_on(cfg, "hindi")
        self._hindi_group.setExclusive(False)             # until you answer, neither is chosen
        self.hindi_yes.setChecked(yes)
        self.hindi_no.setChecked(not yes and answered(cfg, "hindi"))
        self._hindi_group.setExclusive(True)
        for c in self.cards:
            renamed(c, "picked" if c.radio.isChecked() else "card")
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

    def on(self) -> bool:
        """Hands-free is on."""
        return is_on(self.get_cfg())

    def hindi_open(self) -> bool:
        """Hands-free is chosen, and you haven't said yet whether you speak Hindi."""
        return not self.hindi.isHidden() and not (self.hindi_yes.isChecked() or self.hindi_no.isChecked())

    def ask_hindi(self) -> None:
        self.say("One more question: do you also speak Hindi? You can change it here later.", "warn")
        self.hindi_yes.setFocus()

    def choose_hindi(self, on: bool) -> None:
        self._want_hindi = on and wake.model_dir("hi") is None
        if self._want_hindi:
            self._download("hi")                          # after the wake word files, if those are still coming
        else:
            self._save_hindi(on)

    def _save_hindi(self, on: bool) -> None:
        self.saved(onboard.save_values("voice", {"hindi": on}, self.get_cfg().source or None))
        self.say("Hindi stop words are on." if on else "Hindi stop words are off.", "ok")

    def choose_early(self) -> None:
        if wake.model_dir("early") is None:
            self._download("early")
        else:
            self._save_early(not is_on(self.get_cfg(), "early"))

    def _save_early(self, on: bool) -> None:
        self.saved(onboard.save_values("voice", {"early": on}, self.get_cfg().source or None))
        self.say("Apps now open while you are still speaking." if on else "Jester waits for the end of your sentence again.", "ok")

    def choose_mine(self) -> None:
        if my_voice.problem():
            self._download("voice")
        elif my_voice.saved() is None:
            self.learn_voice()
        else:
            self._save_mine(not is_on(self.get_cfg(), "mine"))

    def _save_mine(self, on: bool) -> None:
        self.saved(onboard.save_values("voice", {"mine": on}, self.get_cfg().source or None))
        self.say("Hands-free now prefers your voice." if on else "Hands-free listens to every voice again.", "ok")

    def learn_voice(self) -> None:
        from .my_voice_window import LearnVoice

        self.on_mic(True)
        try:
            w = LearnVoice(device=str((self.get_cfg().voice or {}).get("microphone") or ""), parent=self)
            w.begin()
            learned = w.exec() == w.DialogCode.Accepted
        finally:
            self.on_mic(False)
        if learned:
            self._save_mine(True)

    def forget_voice(self) -> None:
        self.saved(onboard.save_values("voice", {"mine": False}, self.get_cfg().source or None))
        try:
            my_voice.delete()
        except OSError as e:
            self.say(f"Not everything could be deleted: {e}", "error")
        else:
            self.say("Your voice and its files are deleted from this computer.", "ok")
        self.reload()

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

    def asked(self) -> None:
        """You have seen the question, so a start with hands-free off doesn't ask it again."""
        cfg = self.get_cfg()
        if (cfg.voice or {}).get("asked"):
            return
        cfg.voice = {**(cfg.voice or {}), "asked": True}
        try:
            onboard.save_values("voice", {"asked": True}, cfg.source or None)
        except (OSError, ValueError):
            log.debug("couldn't write down that the question was asked", exc_info=True)

    def _save(self, on: bool) -> None:
        self.saved(onboard.save_values("voice", {"hands_free": on}, self.get_cfg().source or None))
        self.say("Hands-free is on. The tray icon turns it off." if on else "Hands-free is off: hold the key to talk.", "ok")

    def busy(self) -> bool:
        return self._busy

    def _download(self, lang: str) -> None:
        if self._busy:
            return
        self._busy = True
        self.test.setEnabled(False)
        self.bar.setValue(0)
        self.bar.show()
        self.get.hide()
        self.early_get.setEnabled(False)
        self.mine_get.setEnabled(False)
        self.say({"hi": "Getting the Hindi stop word files…", "early": "Getting the files for early commands…",
                  "voice": "Getting the files that tell voices apart…"}
                 .get(lang, "Getting the wake word files…"), "info")

        def work() -> None:
            try:
                if lang == "voice":
                    my_voice.fetch(self._progress.emit)
                else:
                    wake.fetch_model(self._progress.emit, lang=lang)
                self._fetched.emit(lang, "")
            except Exception as e:  # noqa: BLE001 - offline, disk full…
                self._fetched.emit(lang, str(e) or type(e).__name__)
        threading.Thread(target=work, name="jester-wake-files", daemon=True).start()

    def _got_files(self, lang: str, error: str) -> None:
        self._busy = False
        if error:
            self._want_hindi = False
            self.reload()
            self.get.setVisible(lang == "en")
            self.say(error, "error")
        elif lang == "hi":
            wanted, self._want_hindi = self._want_hindi, False
            self._save_hindi(True) if wanted else self.reload()
        elif lang == "early":
            self._save_early(True)
        elif lang == "voice":
            self.reload()
            self.learn_voice()
        elif self.hands.isChecked():
            self._save(True)
        else:
            self.reload()                                 # you changed your mind while it was loading
        if lang == "en" and not error and self._want_hindi:
            self._download("hi")
