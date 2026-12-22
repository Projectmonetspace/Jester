"""Hear the wake word and "stop" on this computer, so hands-free sends no audio before you say it.

The engine is Vosk (Apache-2.0) with a slimmed copy of its small US English model (Apache-2.0). It is not used to
write down what you say: it only looks for the wake word and the stop words among everyday words, one sentence at a
time, and nothing it hears is kept. The model leaves out Vosk's language graph, which is only needed for free
dictation: that saves a third of the download and of the memory.

The library is called directly (ctypes), so the Vosk package's other needs (requests, tqdm, srt…) are not loaded.
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import data_dir

SAMPLE_RATE = 16_000
MODEL_NAME = "vosk-model-small-en-us-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
MODEL_SHA256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
MODEL_BYTES = 41_205_931
FOLDER = "wake-model"
INSTALL_HINT = "Hands-free needs the on-device wake word: pip install 'jester[handsfree]'"

# How the small English model hears "Jester" when it opens a sentence. Anywhere else these are ordinary words.
_NEAR = {"jester": ["tester", "gesture", "esther", "chester", "nestor", "lester"]}
_GREET = {"hey", "hello", "hi", "okay", "ok", "oh", "yo", "hay", "he", "air"}          # "he", "air": a short "hey"
_FILL = {"the", "a", "oh", "please", "now", "it", "that", "this", "just", "jest", "yes", "guest", "[unk]"}
_ECHOES = {"rue", "co", "go", "could", "who", "good", "roko"}      # the rest of a repeated "ruko ruko"

# Stop words, as English words. Hindi ones are spelled the way the English model hears them.
_STOP = ("stop", "halt", "cancel", "abort", "wait", "pause", "enough", "no no", "not that", "leave it", "wrong",
         # ruko, roko
         "rico", "rocco", "roko", "rue co", "rue could", "who could", "rue caro",
         # band karo; bas; nahi nahi
         "bunt caro", "bund caro", "banned caro", "band caro", "bun caro", "bun girl", "bas", "buss",
         "nah he", "nay he", "no he")

# Everyday words, so that ordinary speech has something better to match than the wake word or a stop word.
_EVERYDAY = """
the of and to in is you that it he was for on are as with his they i at be have from or one had by word but what all
were we when your can said there use an each which she do how their if will up other about out many then them these so
some her would make like him into time has look two more write go see number way could people my than first water been
call who oil its find long down day did get come made may part over new sound take only little work know place year
live me back give most very after thing our name good sentence man think say great where help through much before line
right too mean old any same tell boy follow came want show also around form three small set put end does another well
large must big even such because turn here why ask went men read need land different home us move try kind hand picture
again change off play spell air away animal house point page letter mother answer found study still learn should world
high every near add food between own below country plant last school father keep tree never start city earth eye light
thought head under story saw left don't few while along might close something seem next hard open example begin life
always those both paper together got group often run important until children side feet car mile night walk white sea
began grow took river four carry state once book hear without second later miss idea eat face watch far really almost
let above girl sometimes mountain cut young talk soon list song being family it's yesterday register suggest suggested
best rest chest chess jessica investor semester sister master disaster december minister yet jet chapter chatter jazz
adjust justice western eastern festival digest gently general easter assume offer rude thinking weather
minute sorry thanks today tomorrow message email music video screen window button search
""".split()
_PHRASES = ("just a second", "just a minute", "just a", "yes to her", "said yes to", "suggest a", "chest of drawers",
            "bus stop", "stopped at", "waited for", "waiting for", "no one", "no i", "wait for me to", "can't wait")


class WakeUnavailable(RuntimeError):
    """The on-device wake word can't run here; the message says why, in words for the user."""


@dataclass(frozen=True)
class Heard:
    """kind: "wake", "stop" or "" (not for Jester). start: where the audio that is for Jester begins, in seconds."""

    kind: str
    start: float = 0.0
    named: bool = False       # the wake word was in it ("Jester, stop"): a call too, when there is nothing to stop


# --------------------------------------------------------------------------- the files

def _bundled(name: str) -> Path | None:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / name if base else None


def lib_path() -> Path | None:
    """Vosk's native library, or None when it isn't installed."""
    name = {"win32": "libvosk.dll", "darwin": "libvosk.dyld"}.get(sys.platform, "libvosk.so")
    places = [_bundled("vosk")]
    with contextlib.suppress(ImportError, ValueError):
        found = importlib.util.find_spec("vosk")          # finds the folder; the package itself is not imported
        places += [Path(p) for p in (found.submodule_search_locations or [])] if found else []
    return next((p / name for p in places if p is not None and (p / name).is_file()), None)


def _complete(d: Path | None) -> bool:
    return d is not None and all((d / f).is_file() for f in ("am/final.mdl", "graph/HCLr.fst", "graph/words.txt"))


def model_dir() -> Path | None:
    """The slimmed model: inside the downloads, or fetched once into Jester's data folder."""
    return next((d for d in (_bundled(FOLDER), data_dir() / FOLDER) if _complete(d)), None)


def problem(word: str = "jester") -> str:
    """Why the on-device wake word can't work here, in words for the user. "" when it can."""
    if lib_path() is None:
        return INSTALL_HINT
    if model_dir() is None:
        return "Hands-free needs its on-device wake word files (41 MB, once)."
    return ""


def fetch_model(on_progress: Callable[[float], None] = lambda part: None, dest: Path | None = None,
                url: str = MODEL_URL, sha256: str = MODEL_SHA256) -> Path:
    """Download Vosk's small English model, check it, and keep the parts the wake word needs."""
    import httpx

    dest = dest or data_dir() / FOLDER
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="wake-") as tmp:
        z, digest, got = Path(tmp) / "model.zip", hashlib.sha256(), 0
        try:
            with httpx.stream("GET", url, timeout=30, follow_redirects=True) as r, open(z, "wb") as f:
                r.raise_for_status()
                total = int(r.headers.get("content-length") or MODEL_BYTES)
                for chunk in r.iter_bytes(1 << 16):
                    f.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    on_progress(min(1.0, got / total))
        except httpx.HTTPError as e:
            raise WakeUnavailable(f"Couldn't download the wake word files: {e}") from e
        if digest.hexdigest() != sha256:
            raise WakeUnavailable("The wake word files didn't arrive intact, so Jester threw them away. Try again.")
        return slim(z, dest)


def slim(archive: Path, dest: Path) -> Path:
    """Unpack Vosk's model without its language graph (24 of 68 MB), keeping the word list that is inside it."""
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="wake-") as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)                             # zipfile drops absolute paths and ".."
        src = Path(tmp) / MODEL_NAME
        graph = src / "graph" / "Gr.fst"
        (src / "graph" / "words.txt").write_bytes(_words(graph.read_bytes()))
        graph.write_bytes(_EMPTY_FST)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(src), str(dest))
    return dest


# An OpenFst graph with no states: Vosk reads it at start, and the wake word never uses it.
_EMPTY_FST = (struct.pack("<i", 2125659606) + struct.pack("<i", 6) + b"vector" + struct.pack("<i", 8) + b"standard"
              + struct.pack("<iiQqqq", 2, 0, 0x3, -1, 0, 0))


def _words(fst: bytes) -> bytes:
    """The word list stored in an OpenFst file, as "word number" lines."""
    at = 0

    def num(fmt: str) -> int:
        nonlocal at
        v = struct.unpack_from(fmt, fst, at)[0]
        at += struct.calcsize(fmt)
        return int(v)

    def text() -> bytes:
        nonlocal at
        n = num("<i")
        v = fst[at:at + n]
        at += n
        return v

    if num("<i") != 2125659606:
        raise WakeUnavailable("The wake word files are not what Jester expects.")
    text(), text()
    at += 4 + 4 + 8 + 3 * 8                               # version, flags, properties, start, states, arcs
    if num("<i") != 2125658996:
        raise WakeUnavailable("The wake word files are not what Jester expects.")
    text()
    num("<q")
    return b"".join(text() + b" %d\n" % num("<q") for _ in range(num("<q")))


# --------------------------------------------------------------------------- the engine

class _Vosk:
    """The few calls Jester needs from libvosk."""

    def __init__(self, lib: Path, model: Path) -> None:
        if sys.platform == "win32":
            os.add_dll_directory(str(lib.parent))         # libstdc++, libgcc and winpthread are next to it
        try:
            c = ctypes.CDLL(str(lib))
        except OSError as e:
            raise WakeUnavailable(f"The on-device wake word can't start on this computer: {e}") from e
        p, s, i = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
        for name, res, args in (("vosk_set_log_level", None, [i]), ("vosk_model_new", p, [s]),
                                ("vosk_model_find_word", i, [p, s]),
                                ("vosk_recognizer_new_grm", p, [p, ctypes.c_float, s]),
                                ("vosk_recognizer_set_words", None, [p, i]),
                                ("vosk_recognizer_accept_waveform", i, [p, s, i]),
                                ("vosk_recognizer_final_result", s, [p]), ("vosk_recognizer_reset", None, [p]),
                                ("vosk_recognizer_free", None, [p]), ("vosk_model_free", None, [p])):
            f = getattr(c, name)
            f.restype, f.argtypes = res, args
        c.vosk_set_log_level(-1)
        self.c = c
        self.model = c.vosk_model_new(_native_path(model))
        if not self.model:
            raise WakeUnavailable("The on-device wake word files can't be read. Turn hands-free on again to fetch them.")

    def knows(self, word: str) -> bool:
        return self.c.vosk_model_find_word(self.model, word.encode()) >= 0

    def recognizer(self, phrases: Iterable[str]) -> Any:
        known = [ph for ph in phrases if all(self.knows(w) for w in ph.split())]
        rec = self.c.vosk_recognizer_new_grm(self.model, SAMPLE_RATE, json.dumps([*known, "[unk]"]).encode())
        self.c.vosk_recognizer_set_words(rec, 1)
        return rec

    def words(self, rec: Any, pcm16: bytes) -> list[tuple[str, float]]:
        self.c.vosk_recognizer_reset(rec)
        self.c.vosk_recognizer_accept_waveform(rec, pcm16, len(pcm16))
        doc = json.loads(self.c.vosk_recognizer_final_result(rec))
        return [(w["word"], float(w["start"])) for w in doc.get("result", [])]

    def close(self, rec: Any) -> None:
        if rec:
            self.c.vosk_recognizer_free(rec)
        if self.model:
            self.c.vosk_model_free(self.model)
            self.model = None


def _native_path(p: Path) -> bytes:
    """A path the library can open. On Windows it takes the system code page, so a name in another script goes in
    short (8.3) form."""
    s = str(p)
    if sys.platform != "win32" or s.isascii():
        return os.fsencode(s)
    short = ctypes.create_unicode_buffer(1024)
    if ctypes.windll.kernel32.GetShortPathNameW(s, short, len(short)) and short.value.isascii():
        return short.value.encode("ascii")
    return s.encode("mbcs", "replace")


class LocalEars:
    """Listens for the wake word and stop words in one sentence of 16 kHz mono audio. Nothing leaves the computer."""

    def __init__(self, word: str = "jester", *, engine: Any = None) -> None:
        self.word = " ".join(re.findall(r"[a-z']+", word.lower())) or "jester"
        self._lock = threading.Lock()
        if engine is None:
            lib, model = lib_path(), model_dir()
            if lib is None or model is None:
                raise WakeUnavailable(problem(word))
            engine = _Vosk(lib, model)
        self.engine = engine
        missing = [w for w in self.word.split() if not engine.knows(w)]
        if missing or not re.fullmatch(r"[a-z' ]+", word.strip().lower()):
            self.engine.close(None)
            raise WakeUnavailable(f"This computer can't listen for “{word.strip()}”: it isn't in the on-device word list. "
                                  "Choose an English word or name, such as “Jester”.")
        self.near = [w for w in _NEAR.get(self.word, []) if engine.knows(w)]
        used = set(self.word.split())
        phrases = [self.word, *(f"{g} {self.word}" for g in ("hey", "okay", "hello")), *self.near, *_STOP,
                   *(w for w in _EVERYDAY if w not in used), *_PHRASES]
        self._rec = engine.recognizer(dict.fromkeys(phrases))

    def hear(self, pcm16: bytes) -> Heard:
        with self._lock:
            if self._rec is None:
                return Heard("")
            return decide(self.engine.words(self._rec, pcm16), self.word, self.near)

    def close(self) -> None:
        with self._lock:
            rec, self._rec = self._rec, None
            if rec is not None:
                self.engine.close(rec)


def decide(words: list[tuple[str, float]], word: str = "jester", near: Iterable[str] = ()) -> Heard:
    """What a sentence was, from the words heard and when. The same places count as in voice.strip_wake: the start,
    after a greeting, or the end; so "he said yes to her" is not a call."""
    names, first = set(near), word.split()
    texts = [w for w, _ in words]
    at = None
    for i in range(len(texts)):
        whole = texts[i:i + len(first)] == first
        if not whole and texts[i] not in names:
            continue
        greeted = i > 0 and texts[i - 1] in _GREET
        lead = all(t in _FILL or t in _GREET for t in texts[:i]) and i <= 1
        ends = whole and i > 0 and i + len(first) == len(texts)
        if lead or greeted or ends:
            at = i
            break
    stop = _is_stop([t for i, t in enumerate(texts) if t not in names and not (t in first)])
    if at is None:
        return Heard("stop") if stop else Heard("")
    if stop:
        return Heard("stop", 0.0, True)
    if at + len(first) == len(texts) and at > 1 and texts[at - 1] not in _GREET:
        return Heard("wake", 0.0, True)                   # "open the settings, Jester": what came before is the task
    begin = at - 1 if at > 0 and texts[at - 1] in _GREET else at
    return Heard("wake", 0.0 if begin <= 1 else max(0.0, words[begin][1] - 0.25), True)   # leave the talk before it out


def _is_stop(texts: list[str]) -> bool:
    """The whole sentence is a stop: "stop", "no no wait", "ruko ruko". A longer one could be a video talking."""
    if not 0 < len(texts) <= 6:
        return False
    if len(texts) <= 2 and texts[-1] in ("stop", "wait", "cancel"):
        return True                                       # "stop, stop" heard as "saw stop"
    t, found, odd = f" {' '.join(texts)} ", False, "[unk]" in texts and "stop" not in texts
    for ph in sorted(_STOP, key=len, reverse=True):
        while f" {ph} " in t:
            t, found = t.replace(f" {ph} ", "  ", 1), True
    return found and not odd and not set(t.split()) - _FILL - {"no", "nah", "nay"} - _GREET - _ECHOES
