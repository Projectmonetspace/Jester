"""Setup → Voice → Prefer my voice: five sentences to say, so that Jester can tell your voice from others.

The sound is turned into numbers on this computer and dropped. Nothing is sent, and nothing is kept before the last sentence."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from jester_core import my_voice
from jester_core.wake import WakeUnavailable

from .listen import MicStream, Segmenter
from .ptt import VoiceUnavailable

log = logging.getLogger(__name__)


class LearnVoice(QDialog):
    """accepted() when your voice was learned and saved."""

    _said = Signal(str)                  # "" when a sentence counted, else why not
    _level = Signal(float)
    _failed = Signal(str)

    def __init__(self, *, mic: Any = None, make: Callable[[], Any] = my_voice.Voices, device: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Teach Jester your voice")
        self.setMinimumWidth(460)
        self.mic, self.make, self.device = mic, make, device
        self.learn: my_voice.Learn | None = None
        self._run: threading.Event | None = None         # set to end the listening thread
        self._thread: threading.Thread | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)
        self.step, self.ask, self.note = QLabel(), QLabel(), QLabel()
        self.step.setObjectName("dim")
        self.ask.setObjectName("title")
        for label in (self.ask, self.note):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("Microphone level")
        privacy = QLabel("Your voice becomes a list of numbers on this computer. The sound isn't kept or sent. Say the sentences the way "
                         "you usually talk to Jester. Another voice can be similar to yours, so this never approves anything.")
        privacy.setObjectName("dim")
        privacy.setWordWrap(True)
        for part in (self.step, self.ask, self.note, self.bar, privacy):
            lay.addWidget(part)
        self.again, self.shut = QPushButton("Start again"), QPushButton("Cancel")
        row = QHBoxLayout()
        for b, do in ((self.again, self.begin), (self.shut, self.reject)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        lay.addLayout(row)
        self._said.connect(self._after)
        self._level.connect(lambda x: self.bar.setValue(int(x * 100)))
        self._failed.connect(self._stopped)
        self._show("")

    def begin(self) -> None:
        self.end()
        self.learn = None
        self._show("Starting…")
        self._run = threading.Event()
        self._thread = threading.Thread(target=self._listen, args=(self._run,), name="jester-learn-voice", daemon=True)
        self._thread.start()

    def end(self) -> None:
        if self._run is not None:
            self._run.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(3)
        self._run = self._thread = None
        self.bar.setValue(0)

    def done(self, result: int) -> None:                 # every way of closing it ends here
        self.end()
        super().done(result)

    # ---------------------------------------------------------------- worker thread

    def _listen(self, stop: threading.Event) -> None:
        voices, mic = None, self.mic or MicStream(device=self.device)
        try:
            voices = self.make()
            learn = self.learn = my_voice.Learn(voices)
            mic.start()
            self._said.emit("Listening. Read the sentence aloud.")
            seg = Segmenter(pause_s=0.9)                 # reading aloud has longer pauses
            while not stop.is_set() and not learn.done:
                block = mic.read(0.2)
                if block is None:
                    continue
                sound = seg.feed(block)
                self._level.emit(seg.level if seg.speaking else 0.0)
                if sound:
                    why = learn.add(sound)
                    if not stop.is_set():
                        self._said.emit(why)
        except (WakeUnavailable, VoiceUnavailable) as e:
            self._failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            log.exception("learning your voice stopped")
            self._failed.emit(f"It stopped: {type(e).__name__}")
        finally:
            mic.stop()
            if voices is not None:
                voices.close()

    # ---------------------------------------------------------------- what you see

    def _after(self, note: str) -> None:
        if self._run is None or self.learn is None:
            return
        if self.learn.done:
            self.end()
            try:
                self.learn.finish()
            except OSError as e:
                self._show(f"Your voice couldn't be saved: {e}")
                return
            self.accept()
            return
        self._show(note or "✓ Good. Now the next one.")

    def _stopped(self, why: str) -> None:
        self.end()
        self._show(why)

    def _show(self, note: str) -> None:
        n = len(self.learn.vectors) if self.learn is not None else 0
        n = min(n, len(my_voice.SENTENCES) - 1)
        self.step.setText(f"Sentence {n + 1} of {len(my_voice.SENTENCES)}")
        self.ask.setText(f"“{my_voice.SENTENCES[n]}”")
        self.note.setText(note)
