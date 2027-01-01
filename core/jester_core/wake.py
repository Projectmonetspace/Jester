"""Hear the wake word and "stop" on this computer, so hands-free sends no audio before you say it.

The engine is Vosk (Apache-2.0) with a slimmed copy of its small US English model (Apache-2.0), and of its small Hindi one
if you choose "I also speak Hindi" (Hindi stop words). It is not used to write down what you say: it only looks for the
wake word and the stop words among everyday words, one sentence at a time, and nothing it hears is kept. The models leave
out Vosk's language graph, which is only needed for free dictation: that saves a third of the memory.

Early commands ("Jester, open Chrome and …", see clauses.py) are the one thing that needs dictation. They are optional: the
same model with its graph, in a folder of its own, which then does both jobs. Dictation runs only after the wake word, or in
the follow-up time, and only until it is clear that the sentence doesn't begin with opening an app.

What is downloaded, its fingerprints and the words are in spec/wake.json, shared with the phone. Every file is checked
again each time before it is loaded. The library is called directly (ctypes), so the Vosk package's other needs (requests,
tqdm, srt…) are not loaded.
"""
from __future__ import annotations

import contextlib
import ctypes
import importlib.util
import json
import logging
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import zipfile
from array import array
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import spec
from .fetch import BadDownload, fetch, intact
from .paths import data_dir

log = logging.getLogger("jester.wake")

SAMPLE_RATE = 16_000
INSTALL_HINT = "Hands-free needs the on-device wake word, which the downloads include. With Python: github.com/Projectmonetspace/Jester/blob/main/docs/SETUP.md#install-with-python"
SPEC = spec.load_json("wake.json")
MODELS: dict[str, dict[str, Any]] = SPEC["models"]
_FILES = {"en": "on-device wake word", "hi": "Hindi stop word", "early": "early command", "voice": "voice preference"}


def _model(lang: str) -> dict[str, Any]:
    if lang != "early":
        return MODELS[lang]
    en = MODELS["en"]
    return {**en, "folder": SPEC["early"]["folder"], "files": {**{k: v for k, v in en["files"].items() if k != "graph/words.txt"},
                                                               "graph/Gr.fst": SPEC["early"]["graph"]}}

_EN = SPEC["english"]
_NEAR: dict[str, list[str]] = _EN["near"]           # how the English model hears "Jester" when it opens a sentence
_MISHEARD: dict[str, list[str]] = _EN["misheard"]    # the same, but too common in ordinary speech: only before "stop"
_AFTER: list[str] = _EN["after"]                    # "Jester open …", "please Jester": the engine expects the wake word there
_BEFORE: list[str] = _EN["before"]
_MENTIONS = set(_EN["mentions"])                    # "the jester was funny" talks about one
_GREET = set(_EN["greet"])                          # "he", "air": a short "hey"
_FILL = set(_EN["fill"])
_ECHOES = set(_EN["echoes"])                        # the rest of a repeated "ruko ruko"
_STOP: list[str] = _EN["stop"]
_EVERYDAY: list[str] = _EN["everyday"].split()      # so that ordinary speech has something better to match
_PHRASES: list[str] = _EN["phrases"]
_SOUNDS: list[str] = _EN["hindi_sounds"]            # Hindi stop words, spelled the way the English model hears them
_SOUND_SET = set(_SOUNDS)
ORDERS: list[str] = _EN["orders"]                   # "Jester, new tab": understood here, word for word
_HI = SPEC["hindi"]                                 # for the Hindi model: stop words, and everyday words to tell them from
_SURE = set(_HI["sure"])


class WakeUnavailable(RuntimeError):
    """The on-device wake word can't run here; the message says why, in words for the user."""


@dataclass(frozen=True)
class Heard:
    """kind: "wake", "stop" or "" (not for Jester). start: where the audio that is for Jester begins, in seconds."""

    kind: str
    start: float = 0.0
    shortcut: str = field(default="", kw_only=True)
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


def _complete(d: Path | None, files: Iterable[str]) -> bool:
    return d is not None and all((d / f).is_file() for f in files)


def model_dir(lang: str = "en") -> Path | None:
    """The slimmed model: inside the downloads, or fetched once into Jester's data folder."""
    return next((d for d, _ in _found(lang)), None)


def _found(lang: str) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Where the files are, and which they are: those for early commands can do all that the slimmed ones can."""
    for m in (_model(lang), *([_model("early")] if lang == "en" else [])):
        for d in (_bundled(m["folder"]), data_dir() / m["folder"]):
            if d is not None and _complete(d, m["files"]):
                yield d, m


def checked_model(lang: str = "en") -> Path:
    """The model's folder, after checking every file in it. Changed files are never loaded; a downloaded copy is thrown away."""
    d, m = next(_found(lang), (None, {}))
    if d is None:
        raise WakeUnavailable(f"Hands-free needs its {_FILES[lang]} files "
                              f"({megabytes(lang)} MB, once).")
    if intact(d, m["files"]):
        return d
    if d == data_dir() / m["folder"]:
        shutil.rmtree(d, ignore_errors=True)
        raise WakeUnavailable("The wake word files on this computer were changed or damaged, so Jester deleted them. "
                              "Get them again in Setup → Voice.")
    raise WakeUnavailable("The wake word files in this installation were changed or damaged. Install Jester again.")


def megabytes(lang: str = "en") -> int:
    return round(_model(lang)["bytes"] / 1_000_000)


def problem(word: str = "jester") -> str:
    """Why the on-device wake word can't work here, in words for the user. "" when it can."""
    if lib_path() is None:
        return INSTALL_HINT
    if model_dir() is None:
        return f"Hands-free needs its on-device wake word files ({megabytes()} MB, once)."
    return ""


def fetch_model(on_progress: Callable[[float], None] = lambda part: None, dest: Path | None = None, lang: str = "en",
                client: Any = None) -> Path:
    """Download one of Vosk's small models, check it, and keep the parts the wake word needs."""
    m = _model(lang)
    dest = dest or data_dir() / m["folder"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="wake-") as tmp:
        try:
            z = fetch(m["url"], Path(tmp) / "model.zip", sha256=m["sha256"], size=m["bytes"], on_progress=on_progress,
                      client=client)
        except BadDownload as e:
            raise WakeUnavailable(str(e)) from e
        ready = (whole if lang in ("early", "voice") else slim)(z, Path(tmp) / "ready", m["name"])
        if not intact(ready, m["files"]):
            raise WakeUnavailable("The wake word files didn't unpack as expected, so Jester didn't use them. Try again.")
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(ready), str(dest))
    return dest


def whole(archive: Path, dest: Path, name: str) -> Path:
    """Unpack Vosk's model as it is."""
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="wake-") as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        shutil.move(str(Path(tmp) / name), str(dest))
    return dest


def slim(archive: Path, dest: Path, name: str) -> Path:
    """Unpack Vosk's model without its language graph (a third of it), keeping the word list that is inside it."""
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="wake-") as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)                             # zipfile drops absolute paths and ".."
        src = Path(tmp) / name
        graph = src / "graph" / "Gr.fst"
        (src / "graph" / "words.txt").write_bytes(_words(graph.read_bytes()))
        graph.write_bytes(_EMPTY_FST)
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
                                ("vosk_recognizer_new", p, [p, ctypes.c_float]),
                                ("vosk_recognizer_result", s, [p]), ("vosk_recognizer_partial_result", s, [p]),
                                ("vosk_recognizer_set_words", None, [p, i]),
                                ("vosk_recognizer_set_max_alternatives", None, [p, i]),
                                ("vosk_recognizer_accept_waveform", i, [p, s, i]),
                                ("vosk_recognizer_final_result", s, [p]), ("vosk_recognizer_reset", None, [p]),
                                ("vosk_recognizer_free", None, [p]), ("vosk_model_free", None, [p])):
            f = getattr(c, name)
            f.restype, f.argtypes = res, args
        c.vosk_set_log_level(-1)
        self.c = c
        self.before: dict[Any, float] = {}     # for each recogniser: seconds of sound it had before this one, and this one's
        self.last: dict[Any, float] = {}
        self.model = c.vosk_model_new(_native_path(model))
        if not self.model:
            raise WakeUnavailable("The on-device wake word files can't be read. Turn hands-free on again to fetch them.")

    def knows(self, word: str) -> bool:
        return self.c.vosk_model_find_word(self.model, word.encode()) >= 0

    def recognizer(self, phrases: Iterable[str], guesses: int = 0, other: bool = True) -> Any:
        """One that hears these phrases. other: anything else may be "something else", which counts as no speech."""
        known = [ph for ph in phrases if all(self.knows(w) for w in ph.split())]
        rec = self.c.vosk_recognizer_new_grm(self.model, SAMPLE_RATE, json.dumps([*known, "[unk]"] if other else known, ensure_ascii=False).encode())
        self.c.vosk_recognizer_set_words(rec, 1)
        if guesses:
            self.c.vosk_recognizer_set_max_alternatives(rec, guesses)
        return rec

    def _final(self, rec: Any, pcm16: bytes) -> dict[str, Any]:
        self.c.vosk_recognizer_reset(rec)
        self.before[rec] = self.before.get(rec, 0.0) + self.last.get(rec, 0.0)
        self.last[rec] = len(pcm16) / 2 / SAMPLE_RATE
        self.c.vosk_recognizer_accept_waveform(rec, pcm16, len(pcm16))
        return dict(json.loads(self.c.vosk_recognizer_final_result(rec)))

    def confident_words(self, rec: Any, pcm16: bytes) -> tuple[list[tuple[str, float]], bool]:
        """Use the same final decode for wake detection and an exact, high-confidence shortcut."""
        rows = self._final(rec, pcm16).get("result", [])
        words = [(w["word"], max(0.0, float(w["start"]) - self.before[rec])) for w in rows]
        return words, bool(rows) and all(float(w.get("conf", 0)) >= 0.95 for w in rows)

    def words(self, rec: Any, pcm16: bytes) -> list[tuple[str, float]]:
        """The words and when each began, in seconds from the start of this sound. (The library's own clock runs on over
        a reset: from the second sentence on, its times count from the first.)"""
        return [(w, at) for w, at, _ in self.timed(rec, pcm16)]

    def timed(self, rec: Any, pcm16: bytes) -> list[tuple[str, float, float]]:
        """The same, and when each ended."""
        got = self._final(rec, pcm16).get("result", [])
        return [(w["word"], *(max(0.0, float(w[k]) - self.before[rec]) for k in ("start", "end"))) for w in got]

    def dictation(self) -> Any:
        """A recogniser that can hear anything. It needs the model with its language graph (the "early" files)."""
        return self.c.vosk_recognizer_new(self.model, SAMPLE_RATE)

    def more(self, rec: Any, pcm16: bytes) -> tuple[str, bool]:
        """One more piece of a sentence that is still being said, each piece once: (the text so far, is that part over?)."""
        if self.c.vosk_recognizer_accept_waveform(rec, pcm16, len(pcm16)):     # a pause: what comes next starts afresh
            return str(json.loads(self.c.vosk_recognizer_result(rec)).get("text", "")), True
        return str(json.loads(self.c.vosk_recognizer_partial_result(rec)).get("partial", "")), False

    def rest(self, rec: Any) -> str:
        """The end of what more() was given."""
        return str(json.loads(self.c.vosk_recognizer_final_result(rec)).get("text", ""))

    def guesses(self, rec: Any, pcm16: bytes) -> list[tuple[str, float]]:
        """What it may have been, best first, with a score each."""
        return [(a["text"], float(a["confidence"])) for a in self._final(rec, pcm16).get("alternatives", [])]

    def free(self, rec: Any) -> None:
        if rec:
            self.before.pop(rec, None)
            self.last.pop(rec, None)
            self.c.vosk_recognizer_free(rec)

    def close(self, rec: Any) -> None:
        self.free(rec)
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


# A stop is short. Longer than STOP_S (the pause around it included) isn't one, and only in a GUESS_S one do the
# engine's second guesses count: for a word as short as "bas" its first guess is often "nothing".
STOP_S, GUESS_S = 4.0, 2.0
ORDER_S, ORDER_LEAD = 4.0, 2.0        # an order from ORDERS is short too, and this far ahead of everything else it may have been
_TURNED = {"don't", "not", "never", "no", "and", "then", "or", "wait", "cancel", "stop"}      # with one of these it is more than the order
NAMED_WORDS, NAMED_LEAD = 3, 1.5       # "Jester, stop" heard as "Jester, talk": this few words, this close to the first guess
EN_LEAD, HI_LEAD = 2.0, 3.0                          # how far behind the first guess a second one may be


class Stream:
    """A sentence while it is spoken, heard by one recogniser. It is made for one sentence and closed after it."""

    def __init__(self, engine: Any, rec: Any) -> None:
        self.engine, self._rec, self._done = engine, rec, ""

    def feed(self, pcm16: bytes) -> str:
        """One more piece of sound, each piece once. Returns all the words so far."""
        text, over = self.engine.more(self._rec, pcm16)
        so_far = f"{self._done} {text}".strip()
        if over:
            self._done = so_far
        return so_far

    def end(self) -> str:
        """Nothing more comes: what it was."""
        return f"{self._done} {self.engine.rest(self._rec)}".strip()

    def close(self) -> None:
        rec, self._rec = self._rec, None
        if rec:
            self.engine.free(rec)


class LocalEars:
    """Listens for the wake word and stop words in one sentence of 16 kHz mono audio. Nothing leaves the computer.

    hindi: also listen for stop words with the Hindi model ("I also speak Hindi"). early: use the model that can also take
    dictation, for commands that begin while you speak. orders: what needs no speech model when it is all you say after the
    wake word. They have a recogniser of their own, asked last, so they change nothing about waking and stopping."""

    def __init__(self, word: str = "jester", *, hindi: bool = False, engine: Any = None, hindi_engine: Any = None,
                 stops: Iterable[str] = (), early: bool = False, shortcuts: Iterable[str] = (), orders: Iterable[str] = ()) -> None:
        self.word = " ".join(re.findall(r"[a-z']+", word.lower())) or "jester"
        self._lock = threading.Lock()
        self._recs: list[tuple[Any, Any]] = []         # (engine, recogniser), to close
        engine = engine or _load("early" if early else "en")
        self.engine, self.early = engine, early
        missing = [w for w in self.word.split() if not engine.knows(w)]
        if missing or not re.fullmatch(r"[a-z' ]+", word.strip().lower()):
            engine.close(None)
            raise WakeUnavailable(f"This computer can't listen for “{word.strip()}”: it isn't in the on-device word list. "
                                  "Choose an English word or name, such as “Jester”.")
        # Your own stop words, as far as this computer knows them; the rest only count in text (see voice.is_halt).
        own = [" ".join(s.lower().split()) for s in stops if s.strip()]
        self.stops = [s for s in own if all(re.fullmatch("[a-z']+", w) and engine.knows(w) for w in s.split())]
        self.near = [w for w in _NEAR.get(self.word, []) if engine.knows(w)]
        used = set(self.word.split())
        phrases = [self.word, *(f"{g} {self.word}" for g in ("hey", "okay", "hello", *_BEFORE)),
                   *(f"{self.word} {a}" for a in _AFTER), *self.near, *_STOP, *self.stops,
                   *(w for w in _EVERYDAY if w not in used), *_PHRASES]
        shortcuts = tuple(shortcuts)
        self.shortcuts = {f"{self.word} {cmd}" for cmd in shortcuts}
        # Let negation, corrections and continuations compete with the shortcut.
        # Leave the streaming wake spotter unchanged.
        extra = [*sorted(self.shortcuts), "do not", "don't", "never", "cancel", "wait", "and", "then", "or",
                 "no", "why", "how", "is", "to", "please", "open", "now", "files", "folder", "tabs",
                 "the", "my", "this", "all", "close", "maximize", "new", "app", "window"] if self.shortcuts else []
        if self.shortcuts:
            # A standalone "don't" in a constrained vocabulary can disappear
            # between the name and the verb even with 1.0 reported confidence.
            # Give the decoder the competing transitions in their actual order.
            verbs = sorted({cmd.split()[0] for cmd in shortcuts if cmd.strip()})
            negatives = ("do not", "don't", "never", "no", "don't ever", "stop", "not", "cancel", "please don't", "do nothing")
            other = ("summarize", "summarise", "maximize", "open", "close", "organize", "customize", "synchronize", "recognize")
            extra.extend(f"{self.word} {prefix} {verb}" for prefix in negatives for verb in verbs)
            extra.extend(f"{self.word} {verb}" for verb in other)
        self._rec = self._open(engine, [*phrases, *extra])
        # A stop-only vocabulary can mistake a fast "minimize Chrome" for
        # "stop". Give it the exact alternatives. A close stop still wins.
        # Keep custom wake names and user-defined stop vocabularies unchanged.
        alternatives = sorted(self.shortcuts) if self.word == "jester" and not own else []
        self._stop_rec = self._open(engine, [*phrases, *_SOUNDS, *alternatives], guesses=10)
        self.orders = {" ".join(o.split()) for o in orders}
        self._orders_rec = self._open(engine, _order_phrases(self.word, sorted(self.orders)), guesses=6) if self.orders else None
        self._spot_rec = self._open(engine, phrases)
        self._spot_lock = threading.Lock()             # it runs while an earlier sentence may still be in hear()
        self.hindi = self._hindi_rec = None
        if hindi or hindi_engine is not None:
            try:
                self.hindi = hindi_engine or _load("hi")
            except WakeUnavailable:
                self.close()
                raise
            self.hindi_stops = [s for s in own if s not in self.stops and all(self.hindi.knows(w) for w in s.split())]
            self._hindi_rec = self._open(self.hindi, [*_HI["stop"], *self.hindi_stops, *_HI["everyday"].split()], guesses=10)

    def _open(self, engine: Any, phrases: list[str], guesses: int = 0) -> Any:
        rec = engine.recognizer(dict.fromkeys(phrases), guesses)
        self._recs.append((engine, rec))
        return rec

    def hear(self, pcm16: bytes) -> Heard:
        with self._lock:
            if not self._recs:
                return Heard("")
            sure = False
            if self.shortcuts:
                words, sure = self.engine.confident_words(self._rec, pcm16)
            else:
                words = self.engine.words(self._rec, pcm16)
            heard = decide(words, self.word, self.near, self.stops)
            if not heard.kind:
                return Heard("stop") if self._short_stop(pcm16) else heard
            if heard.kind == "wake" and len(words) <= NAMED_WORDS and self._named_stop(pcm16):
                return Heard("stop", 0.0, True)
            if sure and heard.kind == "wake" and heard.named:
                text = " ".join(w for w, _ in words)
                if text in self.shortcuts:
                    return Heard("wake", heard.start, True, shortcut=text)
            if heard.kind == "wake" and heard.named and (order := self._order([w for w, _ in words], pcm16)):
                return Heard("wake", heard.start, True, shortcut=f"{self.word} {order}")
            return heard

    def _order(self, words: list[str], pcm16: bytes) -> str:
        """The order that is all of this sentence after the wake word, or "". Both recognisers have a say: the first one may
        hear a "don't" or an "and" that the other missed."""
        if self._orders_rec is None or len(pcm16) / 2 / SAMPLE_RATE > ORDER_S or not _TURNED.isdisjoint(words):
            return ""
        got = self.engine.guesses(self._orders_rec, pcm16)
        if not got or any(t != got[0][0] and got[0][1] - c < ORDER_LEAD for t, c in got[1:]):
            return ""
        texts = got[0][0].split()
        n = named_at(texts, self.word)
        said = " ".join(texts[n:]) if n is not None else ""
        return said if said in self.orders else ""

    def spot(self, pcm16: bytes) -> bool:
        """Does the sentence you are still saying, as far as it goes, begin with the wake word?

        Only for showing at once that Jester heard you: what may be sent is decided by hear(), on the whole sentence."""
        with self._spot_lock:
            return bool(self._recs) and begins([w for w, _ in self.engine.words(self._spot_rec, pcm16)], self.word, self.near)

    def name_ends(self, pcm16: bytes) -> float | None:
        """spot(), and where in this sound the wake word ended, in seconds; None if it didn't begin with it."""
        with self._spot_lock:
            got = self.engine.timed(self._spot_rec, pcm16) if self._recs else []
        n = named_at([w for w, _, _ in got], self.word, self.near)
        return None if n is None else got[n - 1][2]

    def within(self, pcm16: bytes) -> float | None:
        """Where the wake word begins, anywhere in this sound, in seconds. Only for the moments that Jester's own voice is in it too:
        there it has no place of its own at the start of a sentence. Names that only sound like it don't count."""
        first = self.word.split()
        with self._spot_lock:
            got = self.engine.words(self._spot_rec, pcm16) if self._recs else []
        return next((at for i, (_, at) in enumerate(got) if [w for w, _ in got[i:i + len(first)]] == first), None)

    def streams(self, commands: Iterable[str]) -> tuple[Stream, Stream] | None:
        """(the small grammar with these commands, free dictation), for one sentence. None once closed."""
        with self._spot_lock:
            if not self._recs or not self.early:
                return None
            own = set(self.word.split())
            grammar = self.engine.recognizer(dict.fromkeys([*commands, *(w for w in _EVERYDAY if w not in own)]))
            return Stream(self.engine, grammar), Stream(self.engine, self.engine.dictation())

    def _named_stop(self, pcm16: bytes) -> bool:
        """"Jester, stop", heard as "Jester, talk": is a stop word right behind the first guess?"""
        if len(pcm16) / 2 / SAMPLE_RATE > GUESS_S:
            return False
        got = self.engine.guesses(self._stop_rec, louder(pcm16))
        return bool(got) and any(got[0][1] - c <= NAMED_LEAD and named_stop(t.split(), self.word, self.near) for t, c in got)

    def _short_stop(self, pcm16: bytes) -> bool:
        """A stop word the first look missed, most of all the Hindi ones."""
        seconds = len(pcm16) / 2 / SAMPLE_RATE
        if seconds > STOP_S:
            return False
        pcm, short = louder(pcm16), seconds <= GUESS_S
        if guessed(self.engine.guesses(self._stop_rec, pcm), lambda t: sounds_like_stop(t) or _is_stop(t, self.stops), _SOUND_SET, EN_LEAD if short else 0.0):
            return True
        if self.hindi is None:
            return False
        if guessed(self.hindi.guesses(self._hindi_rec, pcm), lambda t: hindi_stop(t, more=self.hindi_stops), _SURE, HI_LEAD if short else 0.0):
            return True
        # One short word is easier to recognise when the same sound comes twice in a row.
        return short and guessed(self.hindi.guesses(self._hindi_rec, pcm + pcm),
                                 lambda t: hindi_stop(t, 12, self.hindi_stops) and "नहीं" not in t, _SURE, HI_LEAD)

    def close(self) -> None:
        with self._lock, self._spot_lock:
            recs, self._recs = self._recs, []
            for engine, rec in recs:
                engine.free(rec)
            for engine in {id(e): e for e, _ in recs}.values():
                engine.close(None)


def louder(pcm16: bytes, peak: int = 14_000, most: float = 12.0) -> bytes:
    """The same sound at a normal level: quiet speech is recognised better."""
    a = array("h", pcm16[:len(pcm16) // 2 * 2])
    top = max(max(a, default=0), -min(a, default=0), 1)
    gain = min(most, peak / top)
    return array("h", [int(x * gain) for x in a]).tobytes()


def guessed(guesses: list[tuple[str, float]], is_stop: Callable[[list[str]], bool], sure: set[str], lead: float) -> bool:
    """The engine's first guess is a stop, or one of the `sure` words is at most `lead` behind it."""
    if not guesses:
        return False
    best = guesses[0][1]
    return is_stop(guesses[0][0].split()) or (lead > 0 and any(t in sure and best - c <= lead for t, c in guesses))


def _order_phrases(word: str, orders: list[str]) -> list[str]:
    """The orders, and what they must be told from: among it each order with one word changed for one that sounds like it."""
    other, near, verbs = _EN["orders_told_from"], {w: n.split() for w, n in _EN["orders_near"].items()}, sorted({o.split()[0] for o in orders})
    changed = [" ".join([*ws[:i], n, *ws[i + 1:]]) for ws in map(str.split, orders) for i, w in enumerate(ws) for n in near.get(w, [])]
    return [word, *(f"{g} {word}" for g in ("hey", "okay", "hello")), *(f"{word} {o}" for o in [*orders, *other["whole"], *changed]),
            *(f"{word} {n} {v}" for n in _EN["orders_not"] for v in verbs), *other["words"], *(n for ns in near.values() for n in ns), *_EVERYDAY]


def _load(lang: str) -> _Vosk:
    lib = lib_path()
    if lib is None:
        raise WakeUnavailable(INSTALL_HINT)
    return _Vosk(lib, checked_model(lang))


def dictation() -> _Vosk:
    """An engine that can write down English, for voice.LocalDictation."""
    return _load("early")


def decide(words: list[tuple[str, float]], word: str = "jester", near: Iterable[str] = (), stops: Iterable[str] = ()) -> Heard:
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
        lead = _leads(texts, i, whole)
        ends = whole and i > 0 and i + len(first) == len(texts)
        if lead or greeted or ends:
            at = i
            break
    stop = _is_stop(_unnamed(texts, word, names), stops)
    if at is None:
        return Heard("stop") if stop else Heard("")
    if stop:
        return Heard("stop", 0.0, True)
    if at + len(first) == len(texts) and at > 1 and texts[at - 1] not in _GREET:
        return Heard("wake", 0.0, True)                   # "open the settings, Jester": what came before is the task
    begin = at - 1 if at > 0 and texts[at - 1] in _GREET else at
    return Heard("wake", 0.0 if begin <= 1 else max(0.0, words[begin][1] - 0.25), True)   # leave the talk before it out


def _leads(texts: list[str], i: int, whole: bool) -> bool:
    """Is a name at place i at the start of the sentence? "Hey Jester" and "um, Jester" are too."""
    return i == 0 or (i == 1 and (texts[0] in _GREET or (whole and texts[0] in _FILL - _MENTIONS)))


def begins(texts: list[str], word: str = "jester", near: Iterable[str] = ()) -> bool:
    """The wake word is at the start of these words."""
    return named_at(texts, word, near) is not None


def named_at(texts: list[str], word: str = "jester", near: Iterable[str] = ()) -> int | None:
    """How many of these words the wake word at their start takes up, with a "hey" before it; None if it isn't there."""
    first, names = word.split(), set(near)
    for i in range(min(2, len(texts))):
        if texts[i:i + len(first)] == first and _leads(texts, i, True):
            return i + len(first)
        if texts[i] in names and _leads(texts, i, False):
            return i + 1
    return None


def _unnamed(texts: list[str], word: str, names: Iterable[str]) -> list[str]:
    """The sentence without the wake word, also where that was heard as something else ("yes to stop")."""
    for ph in sorted(_MISHEARD.get(word, []), key=lambda p: -len(p.split())):
        n = len(ph.split())
        if len(texts) == n + 1 and " ".join(texts[:n]) == ph:
            texts = texts[n:]
            break
    return [t for t in texts if t not in names and t not in word.split()]


def named_stop(texts: list[str], word: str = "jester", near: Iterable[str] = ()) -> bool:
    """The wake word and then nothing but a stop."""
    return bool(texts) and (texts[0] in near or texts[:len(word.split())] == word.split()) and \
        sounds_like_stop(_unnamed(texts, word, set(near)))


def _is_stop(texts: list[str], more: Iterable[str] = ()) -> bool:
    """The whole sentence is a stop: "stop", "no no wait", "ruko ruko". A longer one could be a video talking."""
    if not 0 < len(texts) <= 6:
        return False
    if len(texts) <= 2 and texts[-1] in ("stop", "wait", "cancel"):
        return True                                       # "stop, stop" heard as "saw stop"
    t, found, odd = f" {' '.join(texts)} ", False, "[unk]" in texts and "stop" not in texts
    for ph in sorted([*_STOP, *more], key=len, reverse=True):
        while f" {ph} " in t:
            t, found = t.replace(f" {ph} ", "  ", 1), True
    return found and not odd and not set(t.split()) - _FILL - {"no", "nah", "nay"} - _GREET - _ECHOES


def sounds_like_stop(texts: list[str]) -> bool:
    """The same with the Hindi stop words as the English model hears them."""
    return _is_stop(texts, _SOUNDS)


def hindi_stop(texts: list[str], most: int = 6, more: Iterable[str] = ()) -> bool:
    """The same for the Hindi model: nothing but stop words, a filler or two, and the wake word."""
    if not 0 < len(texts) <= most or "[unk]" in texts:
        return False
    t, found = f" {' '.join(texts)} ", False
    for ph in sorted([*_HI["stop"], *more], key=len, reverse=True):
        while f" {ph} " in t:
            t, found = t.replace(f" {ph} ", "  ", 1), True
    return found and not set(t.split()) - set(_HI["fill"])
