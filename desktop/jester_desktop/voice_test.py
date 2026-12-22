"""Setup → Voice → Test my voice: say "Jester" and each stop word a few times and see how many were heard.

Everything stays here: the same cutter and the same on-device detector as hands-free, and no speech model at all.
Nothing is sent, and no sound or result is written to disk."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from jester_core.wake import SPEC, LocalEars, WakeUnavailable

from .listen import MicStream, Segmenter
from .ptt import VoiceUnavailable

log = logging.getLogger(__name__)

TIMES = 5
STOPS: list[str] = SPEC["try_words"]


@dataclass
class Word:
    say: str
    kind: str                # what the detector must answer: "wake" or "stop"
    tries: int = 0
    heard: int = 0

    def text(self) -> str:
        return f"{self.heard} of {self.tries}" if self.tries else "–"


class Count:
    """Which word is next, and how many of each were heard. No sound, no Qt."""

    def __init__(self, wake_word: str = "jester", times: int = TIMES) -> None:
        self.times, self.at = times, 0
        self.words = [Word(wake_word.strip().capitalize() or "Jester", "wake"), *(Word(w, "stop") for w in STOPS)]

    @property
    def now(self) -> Word | None:
        return self.words[self.at] if self.at < len(self.words) else None

    def add(self, kind: str) -> bool:
        """One try at the word that is up; kind is what the detector heard ("" for nothing). True when it was right."""
        w = self.now
        if w is None:
            return False
        w.tries += 1
        w.heard += kind == w.kind
        if w.tries >= self.times:
            self.at += 1
        return kind == w.kind

    def skip(self) -> None:
        self.at += self.now is not None

    def summary(self) -> str:
        done = [w for w in self.words if w.tries]
        return f"Heard {sum(w.heard for w in done)} of {sum(w.tries for w in done)}."


class VoiceTest(QDialog):
    _heard = Signal(str)
    _level = Signal(float)
    _failed = Signal(str)

    def __init__(self, wake_word: str, *, hindi: bool = False, pause_s: float = 0.7, mic: Any = None,
                 make_ears: Callable[..., Any] = LocalEars, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Test my voice")
        self.setMinimumWidth(420)
        self.wake_word, self.hindi, self.pause_s = wake_word, hindi, pause_s
        self.mic, self.make_ears = mic, make_ears
        self._run: threading.Event | None = None         # set to end the listening thread
        self._thread: threading.Thread | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)
        self.ask = QLabel()
        self.ask.setObjectName("title")
        self.ask.setWordWrap(True)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("Microphone level")
        lay.addWidget(self.ask)
        lay.addWidget(self.note)
        lay.addWidget(self.bar)
        self.grid = QGridLayout()
        self.grid.setColumnStretch(1, 1)
        lay.addLayout(self.grid)
        privacy = QLabel("This computer listens by itself. Nothing is sent and nothing is saved."
                         + ("" if hindi else " For Hindi stop words, “I also speak Hindi” on the Voice page hears more of them."))
        privacy.setObjectName("dim")
        privacy.setWordWrap(True)
        lay.addWidget(privacy)
        self.missed, self.skip = QPushButton("It didn't react"), QPushButton("Skip this word")
        self.again, self.shut = QPushButton("Start again"), QPushButton("Close")
        row = QHBoxLayout()
        for b, do in ((self.missed, lambda: self._count("")), (self.skip, self._skip), (self.again, self.begin),
                      (self.shut, self.close)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        lay.addLayout(row)
        self.rows: list[QLabel] = []
        self.count = Count(wake_word)
        for i, w in enumerate(self.count.words):
            n = QLabel()
            self.rows.append(n)
            self.grid.addWidget(QLabel(w.say), i, 0)
            self.grid.addWidget(n, i, 1)
        self._heard.connect(self._count)
        self._level.connect(lambda x: self.bar.setValue(int(x * 100)))
        self._failed.connect(self._stopped)
        self._show("")

    def begin(self) -> None:
        self.end()
        self.count = Count(self.wake_word)
        self._show("Starting…")
        self._run = threading.Event()
        self._thread = threading.Thread(target=self._listen, args=(self._run,), name="jester-voice-test", daemon=True)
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
        ears, mic = None, self.mic or MicStream()
        try:
            ears = self.make_ears(self.wake_word, hindi=self.hindi)
            mic.start()
            self._level.emit(0.0)
            seg, was = Segmenter(pause_s=self.pause_s), False
            while not stop.is_set():
                block = mic.read(0.2)
                if block is None:
                    continue
                sound = seg.feed(block)
                if seg.speaking:
                    self._level.emit(seg.level)
                if was and not seg.speaking:
                    sound = sound or seg.short             # a quick "Stop!" counts in hands-free too
                    self._level.emit(0.0)
                    if sound:
                        kind = ears.hear(sound).kind
                        if not stop.is_set():
                            self._heard.emit(kind)
                was = seg.speaking
        except (WakeUnavailable, VoiceUnavailable) as e:
            self._failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            log.exception("the voice test stopped")
            self._failed.emit(f"The test stopped: {type(e).__name__}")
        finally:
            mic.stop()
            if ears is not None:
                ears.close()

    # ---------------------------------------------------------------- what you see

    def _count(self, kind: str) -> None:
        if self._run is None or self.count.now is None:
            return
        right = self.count.add(kind)
        self._after("✓ Heard it." if right else "✗ Not heard as that word.")

    def _skip(self) -> None:
        self.count.skip()
        self._after("Skipped.")

    def _after(self, note: str) -> None:
        if self.count.now is None:
            self.end()
        self._show(note)

    def _stopped(self, why: str) -> None:
        self.end()
        self._show(why)

    def _show(self, note: str) -> None:
        w, on = self.count.now, self._run is not None
        if w is None:
            self.ask.setText(self.count.summary())
        else:
            self.ask.setText(f"Say “{w.say}” ({w.tries + 1} of {self.count.times})")
        self.note.setText(note)
        for label, word in zip(self.rows, self.count.words, strict=True):
            label.setText(word.text() + ("  ←" if word is w and on else ""))
            label.setAccessibleName(f"{word.say}: {word.text()}")
        for b in (self.missed, self.skip):
            b.setEnabled(on and w is not None)
