"""Prefer my voice: hands-free leaves out sentences that are clearly someone else's. Off until you turn it on.

A small model on this computer turns a sentence into 128 numbers that depend on who speaks. You say five sentences once;
only the average of their numbers is kept (my-voice.json in the data folder, encrypted like Jester's other files), never the
sound. A later sentence is compared with it here, before anything is sent.

It is a preference, not a lock: a similar voice or a recording can pass, so it never approves anything and Jester's
questions still need your click. "Stop" is not checked at all.
"""
from __future__ import annotations

import array
import base64
import ctypes
import functools
import json
import logging
import math
import shutil
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import spec, vault, wake
from .paths import data_dir

log = logging.getLogger("jester.my_voice")

FILE = "my-voice.json"
SENTENCES = ("Jester, open my email and show me what is new today.",
             "Please find a quiet place for dinner on Friday evening.",
             "Jester, write a short note about the meeting this morning.",
             "Look for the photos from last summer and put them in one folder.",
             "Jester, what is the weather going to be like tomorrow afternoon?")
# How alike two sets of numbers are: 1 is the same.
ALIKE = 0.35
# How much closer a sentence has to be to you than to the crowd (spec/voice_crowd.json), and the hundredths of a second of speech these
# are for: a short sentence says less about who it is. docs/PHASE-7.md has the measurement.
CLOSER, CLOSER_FRAMES = (1.0, 1.6), (120, 250)
JUDGE_FRAMES, LEARN_FRAMES = 100, 180      # hundredths of a second of speech: less than this says too little about who it is


def _length(v: Sequence[float]) -> float:
    return math.sqrt(sum(x * x for x in v)) or 1.0


def alike(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (_length(a) * _length(b))


@functools.cache
def _crowd() -> list[list[float]]:
    out = []
    for text in spec.load_json("voice_crowd.json")["voices"]:
        v = array.array("b", base64.b64decode(text))
        size = _length(v)
        out.append([x / size for x in v])
    return out


def _above(score: float, others: list[float]) -> float:
    mean = sum(others) / len(others)
    return (score - mean) / (math.sqrt(sum((x - mean) ** 2 for x in others) / len(others)) or 1.0)


def closer(mine: Sequence[float], v: Sequence[float]) -> float:
    """By how much these two are more alike than each of them is to 80 other voices. Some voices are a little like everybody's, so one
    fixed limit is too low for them and too high for others."""
    score = alike(mine, v)
    return (_above(score, [alike(mine, c) for c in _crowd()]) + _above(score, [alike(v, c) for c in _crowd()])) / 2


def limit(frames: int) -> float:
    (low, high), (short, long) = CLOSER, CLOSER_FRAMES
    return low + (high - low) * min(1.0, max(0.0, (frames - short) / (long - short)))


def average(vectors: Sequence[Sequence[float]]) -> list[float]:
    ones = [[x / _length(v) for x in v] for v in vectors]
    return [sum(c) / len(ones) for c in zip(*ones, strict=True)]


# --------------------------------------------------------------------------- what is kept

def _path() -> Path:
    return data_dir() / FILE


def saved() -> list[float] | None:
    """Your voice's numbers, or None: never learned, deleted, or not readable."""
    try:
        v = json.loads(vault.read(_path()))["vector"]
        return [float(x) for x in v] if isinstance(v, list) and len(v) > 1 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(vectors: Sequence[Sequence[float]]) -> None:
    doc = {"version": 1, "sentences": len(vectors), "made": time.strftime("%Y-%m-%d"),
           "vector": [round(x, 5) for x in average(vectors)]}
    vault.write(_path(), json.dumps(doc))


def delete() -> None:
    """Forget your voice, and remove the files that were fetched for this. Raises OSError when something is left."""
    p = _path()
    for f in (p, *p.parent.glob(p.name + ".*")):
        f.unlink(missing_ok=True)
    d = data_dir() / wake.MODELS["voice"]["folder"]
    if d.exists():
        shutil.rmtree(d)


def problem() -> str:
    """What is missing here, in words for the user. "" when it can work."""
    if wake.lib_path() is None:
        return wake.INSTALL_HINT
    if wake.model_dir() is None or wake.model_dir("voice") is None:
        return "This needs its files first."
    return ""


def megabytes() -> int:
    """What still has to be fetched."""
    return sum(wake.megabytes(k) for k in ("en", "voice") if wake.model_dir(k) is None)


def fetch(on_progress: Any = lambda part: None) -> None:
    for k in ("en", "voice"):
        if wake.model_dir(k) is None:
            wake.fetch_model(on_progress, lang=k)


# --------------------------------------------------------------------------- the engine

class Voices:
    """Turns sound into the numbers of its speaker. Has its own copy of the engine, so it can be closed at any time."""

    def __init__(self, engine: Any = None) -> None:
        self._lock = threading.Lock()
        self._spk: Any = None
        self.engine = engine or wake._load("en")
        try:
            c = self.engine.c
            for name, res, args in (("vosk_spk_model_new", ctypes.c_void_p, [ctypes.c_char_p]),
                                    ("vosk_spk_model_free", None, [ctypes.c_void_p]),
                                    ("vosk_recognizer_set_spk_model", None, [ctypes.c_void_p, ctypes.c_void_p])):
                f = getattr(c, name)
                f.restype, f.argtypes = res, args
            self._spk = c.vosk_spk_model_new(wake._native_path(wake.checked_model("voice")))
            if not self._spk:
                raise wake.WakeUnavailable("The files for “Prefer my voice” can't be read. Get them again in Setup → Voice.")
        except Exception:
            self.close()
            raise

    def of(self, pcm16: bytes) -> tuple[list[float] | None, int]:
        """The numbers of the voice in this sound, and how many hundredths of a second of speech they come from."""
        with self._lock:
            if self._spk is None:
                return None, 0
            rec = self.engine.recognizer(["jester", *wake._EVERYDAY], other=False)      # it finds where there is speech
            try:
                self.engine.c.vosk_recognizer_set_spk_model(rec, self._spk)
                got = self.engine._final(rec, pcm16)
            finally:
                self.engine.free(rec)
        return got.get("spk"), int(got.get("spk_frames") or 0)

    def close(self) -> None:
        with self._lock:
            if self._spk:
                self.engine.c.vosk_spk_model_free(self._spk)
            self._spk = None
            self.engine.close(None)


class MyVoice:
    """Is this sentence yours? True, False, or None when that can't be told."""

    def __init__(self, mine: Sequence[float] | None = None, voices: Any = None) -> None:
        self.mine = mine if mine is not None else saved()
        if self.mine is None:
            raise wake.WakeUnavailable("it doesn't know your voice yet. Teach it in Setup → Voice")
        self.voices = voices or Voices()

    def is_mine(self, pcm16: bytes) -> bool | None:
        v, frames = self.voices.of(pcm16)
        if v is None or frames < JUDGE_FRAMES or len(v) != len(self.mine or ()):
            return None
        score = closer(self.mine or (), v)
        log.debug("voice check: %.2f from %d ms", score, frames * 10)
        return score >= limit(frames)

    def close(self) -> None:
        self.voices.close()


class Learn:
    """Collects the sentences. add() says what to tell you; nothing is kept before finish()."""

    def __init__(self, voices: Any) -> None:
        self.voices, self.vectors = voices, []

    @property
    def done(self) -> bool:
        return len(self.vectors) >= len(SENTENCES)

    def add(self, pcm16: bytes) -> str:
        """"" when it was good, else why it didn't count."""
        v, frames = self.voices.of(pcm16)
        if v is None or frames < LEARN_FRAMES:
            return "That was too short or too quiet. Say the whole sentence, please."
        if self.vectors and alike(v, average(self.vectors)) < ALIKE:
            return "That sounded like a different voice. Say it once more, close to the microphone."
        self.vectors.append(v)
        return ""

    def finish(self) -> None:
        save(self.vectors)
