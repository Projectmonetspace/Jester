"""Hands-free voice: the microphone stays open and every sentence you say becomes a task or a remark.

No key to hold and nothing to click. A small voice detector here on your computer finds where
each sentence starts and ends (a short pause ends it). What you say goes through Session.submit,
where the conductor decides whether it is a new task, a correction to the running one, something
for the queue, or "stop".

What leaves the computer, when speech is turned into text by an online service:
- Before the wake word: nothing. Each sentence is checked here (jester_core.wake), then forgotten.
- A sentence with the wake word ("Jester, open my email", "Hey Jester…", or "…, Jester").
- Follow-ups, after you have spoken to Jester: for a few seconds after what you said, while the
  pill waits for your next task, or when Jester asks you something. These need no wake word.
- A short "stop" while a task runs is heard here too, with or without the wake word.
- With early commands on, this computer also takes dictation itself after "Jester", to open an app while you are still
  speaking (early.py). Nothing more is sent for that, and nothing sooner.
A speech model on this computer (faster-whisper) hears every sentence: nothing leaves it.
"Thanks" or "that's all" puts the pill away; "stop listening" turns the microphone off.

Approvals stay click-only: a voice from a video or a call must never approve a payment.
Ideas from OpenSkydive (MIT) and Freefall (MIT): energy-based end-of-speech with a pause of about
a second, an optional wake word, and a short follow-up window. Reimplemented here.
"""
from __future__ import annotations

import logging
import re
import queue
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from jester_core import conductor, speech
from jester_core.config import Config
from jester_core.memory import words
from jester_core.my_voice import MyVoice
from jester_core.providers.base import ProviderError
from jester_core.providers.router import warm_models
from jester_core.stats import Moments, Said, new_sentence
from jester_core.voice import (
    SAMPLE_RATE,
    Transcriber,
    clouds,
    is_dismiss,
    is_halt,
    is_sleep,
    make_transcriber,
    strip_called,
    strip_wake,
    suspicious,
)
from jester_core.wake import ORDER_S, Heard, LocalEars, WakeUnavailable, model_dir

from .early import EarlyListener
from .ptt import INSTALL_HINT, VoiceUnavailable, find_device, rms_level

log = logging.getLogger(__name__)

BLOCK_S = 0.03


def _rms(pcm16: bytes) -> float:
    import array

    a = array.array("h")
    a.frombytes(pcm16[: len(pcm16) - len(pcm16) % 2])
    if not a:
        return 0.0
    return (sum(x * x for x in a) / len(a)) ** 0.5


# How loud speech must be at least: a low sensitivity needs more, so a noisy room is ignored.
FLOORS = {"low": 420.0, "normal": 260.0, "high": 150.0}


class Segmenter:
    """Cuts a stream of audio blocks into sentences by loudness. Pure: feed() blocks, get sentences.

    The threshold follows the room's noise (a few times the background level, never below a floor),
    with hysteresis so a soft word in the middle of a sentence doesn't end it.
    """

    def __init__(self, rate: int = SAMPLE_RATE, *, pause_s: float = 0.7, min_speech_s: float = 0.3,
                 max_s: float = 15.0, preroll_s: float = 0.3, start_s: float = 0.09, floor: float = 260.0) -> None:
        self.rate = rate
        self.pause_s, self.min_speech_s, self.max_s = pause_s, min_speech_s, max_s
        self.preroll_s, self.start_s, self.floor = preroll_s, start_s, floor
        self.noise: float | None = None
        self.speaking = False
        self._pre: deque[bytes] = deque()
        self._pre_s = 0.0
        self._buf: list[bytes] = []
        self._levels: list[float] = []
        self._dur = self._loud = self._quiet = self._run = 0.0
        self.level = 0.0
        self.short = b""   # the sound just thrown away as too short for a sentence: a click, a cough, or a quick "stop"
        self.tail = 0.0    # how long it had been quiet when the last sentence was cut
        self.dropped = 0   # sentences thrown away as steady noise (a fan, a hum)

    def _secs(self, block: bytes) -> float:
        return len(block) / 2 / self.rate

    def threshold(self) -> float:
        noise = self.noise if self.noise is not None else self.floor / 3
        t = max(self.floor, noise * 3.0)
        return max(self.floor * 0.6, noise * 2.0, t * 0.55) if self.speaking else t

    def feed(self, block: bytes) -> bytes | None:
        """Add one block; returns a finished sentence (16 kHz PCM) or None."""
        secs = self._secs(block)
        if secs <= 0:
            return None
        rms = _rms(block)
        self.level = rms_level(block)
        loud = rms > self.threshold()
        if not loud and not self.speaking:
            self.noise = rms if self.noise is None else 0.95 * self.noise + 0.05 * rms
        if not self.speaking:
            self._pre.append(block)
            self._pre_s += secs
            while self._pre and self._pre_s - self._secs(self._pre[0]) >= self.preroll_s:
                self._pre_s -= self._secs(self._pre.popleft())
            self._run = self._run + secs if loud else 0.0
            if self._run >= self.start_s:
                self.speaking = True
                self._buf = list(self._pre)
                self._levels = [_rms(b) for b in self._pre]
                self._dur, self._loud, self._quiet = self._pre_s, self._run, 0.0
                self._pre.clear()
                self._pre_s = 0.0
            return None
        self._buf.append(block)
        self._levels.append(rms)
        self._dur += secs
        if loud:
            self._loud += secs
            self._quiet = 0.0
        else:
            self._quiet += secs
        if self._quiet >= self.pause_s or self._dur >= self.max_s:
            return self._end()
        return None

    @property
    def size(self) -> int:
        """Bytes of the sentence that is going on."""
        return int(self._dur * self.rate) * 2 if self.speaking else 0

    def so_far(self) -> bytes:
        """The sound of the sentence that is going on."""
        return b"".join(self._buf)

    @property
    def quiet(self) -> float:
        """How long it has been quiet inside the sentence that is going on, in seconds."""
        return self._quiet if self.speaking else 0.0

    def cut(self) -> bytes | None:
        """End the sentence now, without waiting for the whole pause."""
        return self._end() if self.speaking else None

    def _end(self) -> bytes | None:
        pcm, loud, levels, self.tail = b"".join(self._buf), self._loud, sorted(self._levels), self._quiet
        self.reset()
        self.short = pcm if self.start_s < loud < self.min_speech_s else b""
        if loud < self.min_speech_s:
            return None
        if levels:
            low, high = levels[len(levels) // 5], levels[min(len(levels) - 1, len(levels) * 9 // 10)]
            if high < low * 2.2:
                # Speech rises and falls with every syllable; a fan, a hum or traffic stays level. Don't send it
                # anywhere (a speech model would invent words for it), and learn it as the new background.
                self.noise = max(self.noise or 0.0, low)
                self.dropped += 1
                return None
        return pcm

    def keep(self, seconds: float) -> None:
        """Forget all but the last seconds of the sentence that is going on."""
        while len(self._buf) > 1 and self._dur - self._secs(self._buf[0]) >= seconds:
            self._dur -= self._secs(self._buf.pop(0))
            self._levels.pop(0)
        self._loud = min(self._loud, self._dur)

    def reset(self) -> None:
        self.speaking = False
        self._buf, self._levels, self._run = [], [], 0.0
        self._dur = self._loud = self._quiet = 0.0


class MicStream:
    """The default microphone as a stream of 30 ms blocks (sounddevice / PortAudio)."""

    def __init__(self, rate: int = SAMPLE_RATE, device: str = "") -> None:
        self.device = device
        self.rate = rate
        self.blocks: queue.Queue[bytes] = queue.Queue(maxsize=2000)
        self._stream: Any = None

    def start(self) -> None:
        try:
            import sounddevice as sd  # type: ignore[import-not-found]
        except (ImportError, OSError) as e:
            raise VoiceUnavailable(INSTALL_HINT) from e

        def cb(indata: Any, frames: int, t: Any, status: Any) -> None:
            try:
                self.blocks.put_nowait(bytes(indata))
            except queue.Full:
                pass

        try:
            self._stream = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16",
                                             blocksize=int(self.rate * BLOCK_S), callback=cb,
                                             device=find_device(self.device, "input"))
            self._stream.start()
        except Exception as e:
            self._stream = None
            raise VoiceUnavailable(f"No microphone: {e}") from e

    def read(self, timeout: float = 0.2) -> bytes | None:
        try:
            return self.blocks.get(timeout=timeout)
        except queue.Empty:
            return None

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                log.debug("closing the mic failed", exc_info=True)
            self._stream = None


def _yes(x: Any) -> bool:
    return str(x).lower() not in ("false", "0", "no", "off", "", "none")


def _cfg_float(v: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(v.get(key, default))
    except (TypeError, ValueError):
        return default


@dataclass
class _Sentence:
    """One thing you said, on its way from the microphone to a task."""

    gen: int = -1
    pcm: bytes = b""
    free: bool | None = False      # it began when no wake word was needed; None: only this computer listens to it
    call: int = 0                  # the call that let it go without the wake word, if one did
    began: float = 0.0
    id: int = 0
    over: bool = False             # its wake word was heard under Jester's own voice, whose last words may still be in front of it
    moments: Moments = field(default_factory=Moments)
    heard: Heard | None = None     # what this computer already made of it


class _Spotter:
    """The wake word at the start of a sentence, heard while you are still speaking. It decides nothing (see
    LocalEars.spot) and looks only a few times, at the first seconds: a TV in the room costs next to nothing."""

    LOOKS = tuple(int(s * SAMPLE_RATE) * 2 for s in (0.9, 1.4, 2.0))

    def __init__(self) -> None:
        self._ears: Any = None
        self._next = 0

    def begin(self, ears: Any) -> None:
        """A sentence begins (or, with None, it ends or needs no wake word)."""
        self._ears, self._next = ears if hasattr(ears, "spot") else None, 0

    @property
    def looks(self) -> int:
        """How often it has looked in this sentence."""
        return self._next

    def heard(self, seg: Segmenter) -> float | None:
        """One more block of the sentence. Once, when it began with the wake word: where that ended, in seconds (0: not known)."""
        if self._ears is None or seg.size < self.LOOKS[self._next]:
            return None
        at: float | None = None
        try:
            if getattr(self._ears, "early", False):
                at = self._ears.name_ends(seg.so_far())
            elif self._ears.spot(seg.so_far()):
                at = 0.0
        except Exception:  # noqa: BLE001 - the whole sentence is still checked at its end
            log.debug("the early look for the wake word failed", exc_info=True)
            self._next = len(self.LOOKS)
        self._next += 1
        if at is not None or self._next >= len(self.LOOKS):
            self._ears = None
        return at


class _Sooner:
    """“Jester, new tab” needs no whole pause to be understood: after a short one this computer already listens to what you said
    so far. If that is exactly one of the everyday orders and you stay quiet, the sentence ends there. Anything else, or one more
    word, and it goes on as if nobody had looked."""

    LOOK_S, ENOUGH_S = 0.21, 0.42

    def __init__(self) -> None:
        self._found: list[Heard] | None = None     # None: not looked in this pause; empty: still looking

    def understood(self, ears: Any, seg: Segmenter) -> Heard | None:
        """One more block of a sentence that began with the wake word."""
        if seg.quiet < self.LOOK_S:
            self._found = None
            return None
        if self._found is None:
            self._found = []
            if seg.size <= ORDER_S * SAMPLE_RATE * 2:
                threading.Thread(target=self._look, args=(ears, seg.so_far(), self._found), daemon=True, name="jester-sooner").start()
        found = self._found[0] if self._found and seg.quiet >= self.ENOUGH_S else None
        return found if found is not None and found.shortcut else None

    @staticmethod
    def _look(ears: Any, pcm: bytes, found: list[Heard]) -> None:
        try:
            found.append(ears.hear(pcm))
        except Exception:  # noqa: BLE001 - the whole sentence is still heard at its end
            log.debug("the early look for an order failed", exc_info=True)


class _Caller:
    """The wake word while Jester itself is speaking: both voices are in one sound, so it can be anywhere in it."""

    WINDOW, STEP = (int(s * SAMPLE_RATE) * 2 for s in (1.3, 0.36))

    def __init__(self) -> None:
        self._next = 0

    def heard(self, ears: Any, seg: Segmenter) -> float | None:
        """One more block. How many seconds ago the wake word began, if it was just said."""
        if seg.size < self._next - self.WINDOW:
            self._next = 0                         # a new sentence
        if seg.size < max(self._next, self.STEP * 2):
            return None
        self._next = seg.size + self.STEP
        pcm = seg.so_far()[-self.WINDOW:]
        try:
            at = ears.within(pcm) if hasattr(ears, "within") else None
        except Exception:  # noqa: BLE001 - the whole sentence is still checked at its end
            log.debug("listening for the wake word under Jester's voice failed", exc_info=True)
            return None
        return None if at is None else len(pcm) / 2 / SAMPLE_RATE - at


class HandsFree:
    """The always-open microphone. Callbacks run on worker threads: post to the GUI, don't touch it.

    engaged() says whether Jester is waiting on you right now (pill ready, or a question asked):
    then no wake word is needed. busy() says whether a task is running (a bare "stop" stops it).
    on_called() is called while you are still speaking, when your sentence seems to begin with the wake word: show it, no more.
    on_sending() is called when a sentence with the wake word is about to go to the speech model.
    While Jester speaks (speaking(), and said() is what), its name is listened for all the time: it ends its voice, and only
    what comes from there on is your sentence.
    on_early(app) is called, also while you are still speaking, when your sentence begins with opening one of `apps`: a Said
    with the number of the sentence, whose whole text follows as a command, or not at all.
    mine() opens what tells your voice from others (jester_core.my_voice), when "Prefer my voice" is on. on_other() is called
    when a sentence for Jester was left out because it wasn't yours. Stopping is never checked.
    """

    def __init__(self, cfg: Config, *, on_command: Callable[[str], None],
                 on_speech: Callable[[bool], None] = lambda on: None,
                 on_level: Callable[[float], None] = lambda x: None,
                 on_wake: Callable[[], None] = lambda: None,
                 on_ignored: Callable[[str], None] = lambda t: None,
                 on_sleep: Callable[[], None] = lambda: None,
                 on_dismiss: Callable[[], None] = lambda: None,
                 on_error: Callable[[str], None] = lambda m: None,
                 on_hold: Callable[[bool], None] = lambda on: None,
                 on_barge: Callable[[], None] = lambda: None,
                 on_sending: Callable[[], None] = lambda: None, on_called: Callable[[], None] = lambda: None,
                 on_early: Callable[[Said], None] | None = None, on_words: Callable[[str], None] | None = None,
                 apps: Callable[[], Sequence[str]] = list,
                 mine: Callable[[], Any] = MyVoice, on_other: Callable[[], None] = lambda: None,
                 said: Callable[[], str] = lambda: "", speaking: Callable[[], bool] = lambda: False,
                 engaged: Callable[[], bool] = lambda: False, busy: Callable[[], bool] = lambda: False,
                 mic: Any = None, transcriber: Transcriber | None = None, ears: Any = None,
                 clock: Callable[[], float] = time.monotonic, shortcuts: Sequence[str] = (), orders: Sequence[str] = ()) -> None:
        v = dict(cfg.voice or {})
        self.cfg = cfg
        self.wake_word = str(v.get("wake_word", "jester") or "").strip()
        self.clouds = clouds(cfg)     # who can get your audio ([]: speech becomes text on this computer)
        if self.clouds and not self.wake_word:
            self.wake_word = "jester"  # "every sentence counts" would send every sentence away
        self.ears = ears
        self._own_ears = ears is None
        self.shortcuts, self.orders = tuple(shortcuts), tuple(orders)     # understood here: window commands, everyday orders
        self.hindi = _yes(v.get("hindi") or False)
        self.prefers_mine = _yes(v.get("mine") or False)
        self._open_mine, self.on_other, self._mine = mine, on_other, None
        # An app must not open before it is known whose voice asks for it.
        opens = on_early if _yes(v.get("early") or False) and not self.prefers_mine else None
        words = on_words if _yes(v.get("live_words", True)) else None
        self.early = EarlyListener(apps, opens, words) if opens is not None or words is not None else None
        self.follow_s = _cfg_float(v, "follow_s", 20.0)
        self.spellings = [str(w) for w in v.get("wake_spellings") or []]
        self.stop_words = [str(w) for w in v.get("stop_words") or []]
        self.segmenter = Segmenter(pause_s=_cfg_float(v, "pause_s", 0.7), max_s=_cfg_float(v, "max_sentence_s", 15.0),
                                   floor=FLOORS.get(str(v.get("sensitivity")), 260.0))
        self.on_command, self.on_speech, self.on_level = on_command, on_speech, on_level
        self.on_wake, self.on_ignored, self.on_sleep, self.on_error = on_wake, on_ignored, on_sleep, on_error
        self.on_dismiss, self.on_hold = on_dismiss, on_hold
        self.on_sending, self.on_called = on_sending, on_called
        self.on_barge = on_barge                    # you talked over Jester's voice
        self.said, self.speaking = said, speaking   # what it says or has just said, and whether it is saying it now
        self.engaged, self.busy = engaged, busy
        self.holding = False         # a task is waiting for you to finish speaking
        self._idle_holds = 0          # holds that turned out not to be for Jester (a TV, people talking)
        self._no_hold_until = 0.0
        self.mic = mic
        self._transcriber = transcriber
        self.clock = clock
        self.open_until = 0.0
        self._called = False          # the window is open because the wake word was heard here
        self._called_at = 0.0
        self._calls = 0               # sentences taken as "Jester, …" here, until the speech model answered
        self._false_call = -1         # the last of them that wasn't you after all
        self._crashes = 0             # times in a row that the detector broke
        self._warmed_at = -1e9
        self.active = False
        self.muted = False   # push-to-talk has the mic, or Jester is typing your words
        self._gen = 0
        self._sentences: queue.Queue[_Sentence] = queue.Queue()
        self._id = 0                  # of the sentence you are saying, or said last
        self._now: _Sentence | None = None     # the one being turned into text
        self._tx_lock = threading.Lock()

    # ---------------------------------------------------------------- lifecycle

    def start(self) -> bool:
        if self.active:
            return True
        if self.clouds and self.ears is None:
            try:
                self.ears = self._open_ears()
            except WakeUnavailable as e:   # never fall back to sending everything
                self.on_error(str(e))
                return False
        mic = self.mic or MicStream(device=str((self.cfg.voice or {}).get("microphone") or ""))
        try:
            mic.start()
        except VoiceUnavailable as e:
            self.on_error(str(e))
            return False
        self.mic = mic
        self.active = True
        self._gen += 1
        gen = self._gen
        self.segmenter.reset()
        threading.Thread(target=self._listen, args=(gen,), name="jester-handsfree", daemon=True).start()
        threading.Thread(target=self._transcribe_loop, args=(gen,), name="jester-handsfree-stt", daemon=True).start()
        # With an online speech model this only gets things ready here: it isn't contacted before you call.
        threading.Thread(target=self._prepare if self.clouds else self._warm, name="jester-handsfree-warm", daemon=True).start()
        return True

    def _open_ears(self) -> LocalEars:
        """The on-device detector, with the Hindi stop words if you speak Hindi and early commands if you want them, as far as
        their files are here."""
        want = [k for k, on in (("hindi", self.hindi), ("early", self.early is not None and model_dir("early") is not None)) if on]
        options = {k: v for k, v in (("shortcuts", self.shortcuts), ("orders", self.orders)) if v}
        problem: WakeUnavailable | None = None
        for use in (want, *([k] for k in want if len(want) > 1)):
            if use:
                try:
                    ears = LocalEars(self.wake_word, stops=self.stop_words, **dict.fromkeys(use, True), **options)
                except WakeUnavailable as e:
                    problem = problem or e
                    continue
                break
        else:
            use, ears = [], LocalEars(self.wake_word, stops=self.stop_words, **options)   # its own files may be the problem: then this raises
        for k in want:
            if k not in use:
                self.on_error(f"{'Hindi stop words' if k == 'hindi' else 'Early commands'} are off for now: {problem}")
        return ears

    def _ears_failed(self) -> bool:
        """The detector broke. Nothing was sent. Start it afresh once; if it breaks again, turn listening off and say so."""
        self._crashes += 1
        self.close_window()
        if self._crashes < 2 and self._own_ears:
            old, self.ears = self.ears, None
            try:
                old.close()
            except Exception:  # noqa: BLE001
                log.debug("closing the broken detector failed", exc_info=True)
            try:
                self.ears = self._open_ears()
                return True
            except Exception as e:  # noqa: BLE001
                log.warning("the on-device wake word didn't start again: %s", e)
        self.stop()
        self.on_error("Hands-free stopped: this computer can't listen for the wake word any more. Hold the key to talk.")
        return False

    def stop(self) -> None:
        if not self.active:
            return
        self.active = False
        self._gen += 1
        self._sentences.put(_Sentence())
        if self.mic is not None:
            self.mic.stop()
        self.segmenter.reset()
        self.on_level(0.0)

    def _of_other(self, pcm: bytes, over: bool = False) -> bool:
        """This sentence is clearly someone else's. over: Jester's own voice may be in it, so nobody can tell."""
        if self._mine is None or over:
            return False
        try:
            return self._mine.is_mine(pcm) is False
        except Exception:  # noqa: BLE001
            log.exception("“Prefer my voice” failed")
            return False

    def _left_out(self) -> None:
        log.info("hands-free: not your voice; left out")
        self.on_ignored("")
        self.on_other()

    def open_window(self, seconds: float | None = None) -> None:
        """No wake word needed for the next few seconds (after Jester answers, or you spoke to it)."""
        self.open_until = max(self.open_until, self.clock() + (self.follow_s if seconds is None else seconds))

    def close_window(self) -> None:
        self.open_until = 0.0
        self._called = False

    def listening_freely(self) -> bool:
        return not self.wake_word or self.clock() < self.open_until or self.engaged()

    def sending_to(self) -> list[str]:
        """The services that get what you say right now ([]: nobody, it stays on this computer)."""
        return self.clouds if self.active and not self.muted and self.listening_freely() else []

    # ---------------------------------------------------------------- workers

    def transcriber(self) -> Transcriber:
        with self._tx_lock:
            if self._transcriber is None:
                try:
                    self._transcriber = make_transcriber(self.cfg)
                except (RuntimeError, ProviderError) as e:
                    raise VoiceUnavailable(str(e)) from e
            return self._transcriber

    def _prepare(self) -> None:
        try:
            self.transcriber()
        except Exception as e:  # noqa: BLE001 - said when you speak
            log.debug("no speech model yet: %s", e)

    def _warm_soon(self) -> None:
        """The connection is ready by the time you stop talking. No sound is sent."""
        if self.clock() - self._warmed_at > 20:
            self._warmed_at = self.clock()
            threading.Thread(target=self._warm, daemon=True).start()

    def _warm(self) -> None:
        warm_models(self.cfg)                    # the model that will read the words
        try:
            warm = getattr(self.transcriber(), "warm", None)
            if warm is not None:
                warm()
        except Exception as e:  # noqa: BLE001
            log.debug("speech model warm-up failed: %s", e)

    def _listen(self, gen: int) -> None:
        was = free = over = False
        ahead: EarlyListener | None = None       # for commands that begin while you speak
        call, began = 0, 0.0          # the call that let this sentence go without the wake word, if one did
        spot = _Spotter()             # listens for the wake word while you are still speaking
        sooner, by_name = _Sooner(), False
        caller = _Caller()            # the same while Jester speaks too
        while self.active and gen == self._gen:
            block = self.mic.read(0.2)
            if block is None:
                continue
            if self.muted:
                if was:
                    self.segmenter.reset()
                    was = False
                    self.on_speech(False)
                continue
            was_before = was
            sentence, known = self.segmenter.feed(block), None
            if sentence is None and self.orders and self.clouds and (by_name or free) and not over and not self.busy():
                known = sooner.understood(self.ears, self.segmenter)
                if known is not None:
                    sentence = self.segmenter.cut()
            speaking = self.segmenter.speaking
            if speaking != was:
                was = speaking
                if speaking:
                    self._id, over, by_name = new_sentence(), False, False
                    free = not self.clouds or self.listening_freely()   # as you were told when you began to speak
                    began = self.clock()
                    call = self._calls if self._called and not self.engaged() else 0
                if speaking and free:
                    self._warm_soon()
                ahead = self.early if self.early is not None and getattr(self.ears, "early", False) and not self.busy() else None
                spot.begin(self.ears if speaking and (not free or ahead is not None) else None)
                if self.early is not None and not speaking:
                    self.early.end()
                if speaking and self.busy() and not self.holding and self.clock() >= self._no_hold_until:
                    self.holding = True   # you may be saying "stop": no clicks until we know
                    self.on_hold(True)
                self.on_speech(speaking)
            if speaking and self.clouds and self.speaking() and not self._names_itself():
                ago = caller.heard(self.ears, self.segmenter)
                if ago is not None:
                    self.on_barge()                    # it stops talking at once
                    self.segmenter.keep(ago + 0.25)    # its own words before that are not part of yours
                    began, over = self.clock(), True
                    spot.begin(self.ears)              # from here on as if you had just begun
                    if self.early is not None:
                        self.early.end()
                    self._warm_soon()
                    self.on_called()
            if speaking:
                if self.early is not None and self.early.listening:
                    self.early.feed(block)
                looks = spot.looks
                named = spot.heard(self.segmenter)
                by_name = by_name or named is not None
                if named is not None and self.speaking() and not self._names_itself():
                    self.on_barge()
                if named is not None and not free:
                    self._warm_soon()
                    self.on_called()
                if ahead is not None and (named is not None or (free and looks == 0 and spot.looks == 1)):
                    # In the follow-up time there may be no "Jester": after the first look for it, the sentence is taken to
                    # begin with the command, unless a later look still finds it.
                    ahead.begin(self.ears, self._id, self.segmenter.so_far()[int((named or 0.0) * SAMPLE_RATE) * 2:])
                    if named is not None:
                        ahead = None
                self.on_level(self.segmenter.level)
            if sentence:
                now = self.clock()
                self._sentences.put(_Sentence(gen, sentence, free, call, began, self._id, over,
                                              Moments(spoken=now - self.segmenter.tail, heard=now), known))
            elif speaking != was_before and not speaking and self.clouds and self.segmenter.short and self.busy():
                self._sentences.put(_Sentence(gen, self.segmenter.short, None, id=self._id))    # a quick "Stop!"? Only this computer listens to it
            elif speaking != was_before and not speaking:
                self._release(False)
                self.on_ignored("")  # a cough, a click or a hum: not a sentence

    def _transcribe_loop(self, gen: int) -> None:
        mine = None
        if self.prefers_mine:
            try:
                mine = self._open_mine()
            except Exception as e:  # noqa: BLE001 - it is a preference: without it Jester listens as before, and says so
                log.warning("“Prefer my voice” didn't start: %s", e)
                self.on_error(f"“Prefer my voice” is off for now: {e}")
        self._mine = mine
        try:
            self._sentences_to_text(gen)
        finally:
            if mine is not None:
                mine.close()

    def _sentences_to_text(self, gen: int) -> None:
        while self.active and gen == self._gen:
            this = self._now = self._sentences.get()
            g, pcm, free, call, began = this.gen, this.pcm, this.free, this.call, this.began
            if g != self._gen or not self.active:
                return
            local, before = Heard(""), self.open_until
            if free and call and call == self._false_call:
                free = False     # it came after what sounded like "Jester" but wasn't: it stays here
            if free is not None and self._called and began <= self._called_at and self.clock() < self.open_until:
                free = True      # it came right after "Jester", before that was understood
            if self.clouds:
                try:
                    local = this.heard or self.ears.hear(pcm)
                    self._crashes = 0
                except Exception:  # noqa: BLE001 - this sentence is not sent, also not in the follow-up time
                    log.exception("the on-device wake word failed")
                    self._release(False)
                    self.on_ignored("")
                    if not self._ears_failed():
                        return
                    continue
                if g != self._gen or not self.active:
                    return
                if this.over and not local.kind:
                    local = Heard("wake", 0.0, True)
                if local.kind == "stop" and self.busy():
                    self.close_window()
                    self.on_barge()
                    self.on_command("stop")
                    self.holding, self._idle_holds = False, 0
                    continue
                if free is None or (not free and not local.named):
                    log.debug("hands-free: not for Jester; stayed on this computer")
                    self.on_ignored("")
                    self._release(False)
                    continue
                if self._of_other(pcm[int(local.start * SAMPLE_RATE) * 2:], this.over):
                    self._left_out()                      # nothing of it was sent
                    self._release(False)
                    continue
                if not free:
                    self._called, self._called_at = True, self.clock()
                    self._calls += 1
                    self.open_window()                    # you may go on talking right after "Jester"
                    pcm = pcm[int(local.start * SAMPLE_RATE) * 2:]
            shortcut = getattr(local, "shortcut", "") if (self.shortcuts or self.orders) and not self.busy() and not this.over else ""
            if self.clouds and not free and not shortcut:
                self.on_sending()
            seconds = len(pcm) / 2 / SAMPLE_RATE
            other = not self.clouds and self._of_other(pcm)     # a "stop" still counts, and only the text can tell
            try:
                text = shortcut or self.transcriber().transcribe(pcm).text.strip()
            except VoiceUnavailable as e:
                self._release(False)
                self.on_error(str(e))
                continue
            except Exception as e:  # noqa: BLE001
                self._release(False)
                log.warning("hands-free transcription failed: %s", e)
                self.on_error(f"Couldn't transcribe: {e}"[:120])
                continue
            if g == self._gen and self.active:
                this.moments.mark("text", self.clock())
                what = self.hear(text, seconds, called=local.named, free=free if self.clouds else None, other=other)
                if not free and self.clouds and what not in ("command", "wake", "stop", "sleep", "dismiss"):
                    self._false_call = self._calls
                    self._called, self.open_until = False, before     # it wasn't you after all: back to waiting for the wake word
                if what == "stop":
                    self.holding = False  # stay held: the stop is on its way, not one more click before it
                    self._idle_holds = 0
                else:
                    self._release(what in ("command", "wake"))

    def _release(self, for_jester: bool) -> None:
        """The sentence is over: let the task go on. Speech that wasn't for Jester three times running
        (a TV, people in the room) means no more holding for half a minute, so a task isn't slowed down."""
        if not self.holding:
            return
        self.holding = False
        self.on_hold(False)
        if for_jester:
            self._idle_holds = 0
            return
        self._idle_holds += 1
        if self._idle_holds >= 3:
            self._idle_holds = 0
            self._no_hold_until = self.clock() + 30.0

    # ---------------------------------------------------------------- what you said

    def hear(self, text: str, seconds: float = 0.0, *, called: bool = False,
             free: bool | None = None, other: bool = False) -> str:
        """Decide what to do with one transcribed sentence. Returns what happened (for tests and logs).

        called: the wake word was heard in it on this computer. free: no wake word was needed when it began.
        other: it isn't your voice, so only a stop counts."""
        text = " ".join((text or "").split()).strip()
        if not text or not any(ch.isalnum() for ch in text):
            self.on_ignored(text)
            return "empty"
        if suspicious(text, seconds):
            log.info("hands-free: ignored a transcript that looks made up: %r", text[:60])
            self.on_ignored("")
            return "suspicious"
        whole, text = text, speech.yours(text, self.said(), self.wake_word, self.spellings)
        if not text:
            text = whole
            log.info("hands-free: ignored Jester's own voice: %r", text[:60])
            self.on_ignored("")
            return "echo"
        what = self._decide(text, called, self.listening_freely() if free is None else free, other)
        if what in ("stop", "wake", "sleep", "dismiss", "command"):
            self.on_barge()  # you spoke to Jester: it stops talking
        return what

    def _names_itself(self) -> bool:
        """Is the wake word in what Jester is saying? ("Say “Jester, …” for the next task.") Then hearing it means nothing."""
        return words(self.wake_word)[:1] == [] or words(self.wake_word)[0] in words(self.said())

    def _decide(self, text: str, called: bool, free: bool, other: bool = False) -> str:
        rest = strip_wake(text, self.wake_word, self.spellings) if self.wake_word else None
        if rest is None and called and (said := strip_called(text, self.wake_word)) != text:
            rest = said
        spoken = text if rest is None else rest
        scope = conductor.stop_scope(spoken)
        if scope and (rest is not None or free or self.busy() or scope == "all"):
            self.close_window()
            self.on_command(spoken)
            return "stop" if scope == "all" else "command"
        if other and (rest is not None or free) and not (self.busy() and is_halt(spoken, more=self.stop_words)):
            self._left_out()
            return "ignored"
        if (rest is not None or free) and re.fullmatch(r"(?:pause|resume) (?:swarm )?task (?:one|two|three|four|five|[1-5])[.!?]?", spoken, re.I):
            self.close_window()
            self.on_command(spoken)
            return "command"
        if self.busy() and is_halt(spoken, more=self.stop_words):
            self.close_window()
            self.on_command("stop")  # "Jester stop", "no no wait", "ruko": stops at once, wake word or not
            return "stop"
        if rest is None and not free:
            r = conductor.quick(text, True, []) if self.busy() and len(text.split()) <= 3 else None
            if r is not None and r.intent == "clear":
                self.on_command(text)  # "stop everything" always works
                return "stop"
            self.on_ignored(text)
            return "ignored"
        said = text if rest is None else rest
        if not said:
            self.open_window()
            self.on_wake()
            return "wake"
        if is_sleep(said):
            self.close_window()
            self.on_sleep()
            self.stop()
            return "sleep"
        if is_dismiss(said) and not self.busy():
            self.close_window()
            self.on_dismiss()
            return "dismiss"
        self.open_window()
        self.on_command(Said(said, self._now.id, self._now.moments) if self._now is not None else said)
        return "command"
