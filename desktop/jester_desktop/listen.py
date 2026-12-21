"""Hands-free voice: the microphone stays open and every sentence you say becomes a task or a remark.

No key to hold and nothing to click. A small voice detector here on your computer finds where
each sentence starts and ends (a short pause ends it); only those sentences are transcribed, so
silence costs nothing. What you say goes through Session.submit, where the conductor decides
whether it is a new task, a correction to the running one, something for the queue, or "stop".

When it listens without a wake word:
- while the pill says it is waiting for your next task, or Jester has asked you a question;
- for a few seconds after anything you said to it (so a follow-up needs no wake word).
Otherwise start with the wake word: "Jester, open my email" (or "Hey Jester", or end with
", Jester"). A short "stop" always works. "Thanks" or "that's all" puts the pill away;
"stop listening" turns the microphone off.

On Windows the operating system's own speech recognition does the listening by default (see
winspeech.py), like Android's recogniser and Google Voice Access: free, and each sentence arrives the
moment you stop talking. If Windows can't (speech privacy setting off, no recogniser for your
language), it falls back to the voice detector + cloud transcription below.

Approvals stay click-only: a voice from a video or a call must never approve a payment.
Ideas from OpenSkydive (MIT) and Freefall (MIT): energy-based end-of-speech with a pause of about
a second, an optional wake word, and a short follow-up window. Reimplemented here.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from jester_core import conductor
from jester_core.config import Config
from jester_core.providers.base import ProviderError
from jester_core.voice import (
    SAMPLE_RATE,
    Transcriber,
    is_dismiss,
    is_halt,
    is_sleep,
    make_transcriber,
    strip_wake,
    suspicious,
)

from . import winspeech
from .ptt import INSTALL_HINT, VoiceUnavailable, rms_level

log = logging.getLogger(__name__)

BLOCK_S = 0.03


def _rms(pcm16: bytes) -> float:
    import array

    a = array.array("h")
    a.frombytes(pcm16[: len(pcm16) - len(pcm16) % 2])
    if not a:
        return 0.0
    return (sum(x * x for x in a) / len(a)) ** 0.5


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

    def _end(self) -> bytes | None:
        pcm, loud, levels = b"".join(self._buf), self._loud, sorted(self._levels)
        self.reset()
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

    def reset(self) -> None:
        self.speaking = False
        self._buf, self._levels, self._run = [], [], 0.0
        self._dur = self._loud = self._quiet = 0.0


class MicStream:
    """The default microphone as a stream of 30 ms blocks (sounddevice / PortAudio)."""

    def __init__(self, rate: int = SAMPLE_RATE) -> None:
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
                                             blocksize=int(self.rate * BLOCK_S), callback=cb)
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


def _cfg_float(v: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(v.get(key, default))
    except (TypeError, ValueError):
        return default


class HandsFree:
    """The always-open microphone. Callbacks run on worker threads: post to the GUI, don't touch it.

    engaged() says whether Jester is waiting on you right now (pill ready, or a question asked):
    then no wake word is needed. busy() says whether a task is running (a bare "stop" stops it).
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
                 engaged: Callable[[], bool] = lambda: False, busy: Callable[[], bool] = lambda: False,
                 mic: Any = None, transcriber: Transcriber | None = None,
                 ears: Callable[..., Any] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        v = dict(cfg.voice or {})
        self.cfg = cfg
        self.wake_word = str(v.get("wake_word", "jester") or "")
        self.follow_s = _cfg_float(v, "follow_s", 20.0)
        self.segmenter = Segmenter(pause_s=_cfg_float(v, "pause_s", 0.7))
        self.on_command, self.on_speech, self.on_level = on_command, on_speech, on_level
        self.on_wake, self.on_ignored, self.on_sleep, self.on_error = on_wake, on_ignored, on_sleep, on_error
        self.on_dismiss, self.on_hold = on_dismiss, on_hold
        self.engaged, self.busy = engaged, busy
        self._holding = False         # a task is waiting for you to finish speaking
        self._idle_holds = 0          # holds that turned out not to be for Jester (a TV, people talking)
        self._no_hold_until = 0.0
        self.mic = mic
        self._mic_given = mic is not None
        self._ears_factory = ears     # tests pass a fake; None: winspeech.WindowsEars on Windows
        self._ears: Any = None
        self._ear_deaths: list[float] = []
        self._speaking = False        # Windows heard speech and hasn't sent the sentence yet
        self._quiet_seq = 0
        self.engine = "cloud"         # "windows" while Windows' recogniser listens
        self.language = str(v.get("language", "") or "")
        self.notice = ""              # why Windows speech isn't used, if it was wanted
        self.quiet_wait_s = 6.0       # sound stopped and no words this long after (a safety net:
                                      # Windows sends an empty result itself)
        self.restart_wait_s = 1.0
        self._transcriber = transcriber
        self.clock = clock
        self.open_until = 0.0
        self._warmed_at = -1e9
        self.active = False
        self.muted = False   # push-to-talk has the mic, or Jester is typing your words
        self._gen = 0
        self._sentences: queue.Queue[tuple[int, bytes]] = queue.Queue()
        self._tx_lock = threading.Lock()

    # ---------------------------------------------------------------- lifecycle

    def wants_windows(self) -> bool:
        """Listen with Windows' own recogniser? (voice.hands_free_engine: auto or windows; cloud = no)"""
        choice = str((self.cfg.voice or {}).get("hands_free_engine", "auto") or "auto").lower()
        if choice not in ("auto", "windows", "system"):
            return False
        if self._ears_factory is not None:
            return True
        return not self._mic_given and winspeech.available()

    @property
    def speaking(self) -> bool:
        return self._speaking or self.segmenter.speaking

    def start(self) -> bool:
        if self.active:
            return True
        self._gen += 1
        if self.wants_windows():
            self.active = True
            self.engine = "windows"
            self._ear_deaths = []
            if self._start_ears(self._gen):
                return True
            self.active = False
            self.engine = "cloud"
            self._gen += 1
        return self._start_mic()

    def _start_mic(self) -> bool:
        mic = self.mic or MicStream()
        try:
            mic.start()
        except VoiceUnavailable as e:
            self.active = False
            self.on_error(str(e))
            return False
        self.mic = mic
        self.engine = "cloud"
        self.active = True
        self._gen += 1
        gen = self._gen
        self.segmenter.reset()
        threading.Thread(target=self._listen, args=(gen,), name="jester-handsfree", daemon=True).start()
        threading.Thread(target=self._transcribe_loop, args=(gen,), name="jester-handsfree-stt", daemon=True).start()
        threading.Thread(target=self._warm, name="jester-handsfree-warm", daemon=True).start()
        return True

    def stop(self) -> None:
        if not self.active:
            return
        self.active = False
        self._gen += 1
        self._sentences.put((-1, b""))
        ears, self._ears = self._ears, None
        if ears is not None:
            ears.stop()
        if self.mic is not None:
            self.mic.stop()
        self.segmenter.reset()
        self._speaking = False
        self.on_level(0.0)

    def open_window(self, seconds: float | None = None) -> None:
        """No wake word needed for the next few seconds (after Jester answers, or you spoke to it)."""
        self.open_until = max(self.open_until, self.clock() + (self.follow_s if seconds is None else seconds))

    def close_window(self) -> None:
        self.open_until = 0.0

    def listening_freely(self) -> bool:
        return not self.wake_word or self.clock() < self.open_until or self.engaged()

    # ---------------------------------------------------------------- workers

    def transcriber(self) -> Transcriber:
        with self._tx_lock:
            if self._transcriber is None:
                try:
                    self._transcriber = make_transcriber(self.cfg)
                except (RuntimeError, ProviderError) as e:
                    raise VoiceUnavailable(str(e)) from e
            return self._transcriber

    def _warm(self) -> None:
        try:
            warm = getattr(self.transcriber(), "warm", None)
            if warm is not None:
                warm()
        except Exception as e:  # noqa: BLE001
            log.debug("speech model warm-up failed: %s", e)

    def _listen(self, gen: int) -> None:
        was = False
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
            sentence = self.segmenter.feed(block)
            speaking = self.segmenter.speaking
            if speaking != was:
                was = speaking
                if speaking and self.clock() - self._warmed_at > 20:
                    self._warmed_at = self.clock()  # the connection is ready by the time you stop talking
                    threading.Thread(target=self._warm, daemon=True).start()
                if speaking:
                    self._maybe_hold()
                self.on_speech(speaking)
            if speaking:
                self.on_level(self.segmenter.level)
            if sentence:
                self._sentences.put((gen, sentence))
            elif speaking != was_before and not speaking:
                self._release(False)
                self.on_ignored("")  # a cough, a click or a hum: not a sentence

    def _transcribe_loop(self, gen: int) -> None:
        while self.active and gen == self._gen:
            g, pcm = self._sentences.get()
            if g != self._gen or not self.active:
                return
            seconds = len(pcm) / 2 / SAMPLE_RATE
            try:
                text = self.transcriber().transcribe(pcm).text.strip()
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
                self._resolve(text, seconds)

    def _maybe_hold(self) -> None:
        if self.busy() and not self._holding and self.clock() >= self._no_hold_until:
            self._holding = True   # you may be saying "stop": no clicks until we know
            self.on_hold(True)

    def _resolve(self, text: str, seconds: float) -> str:
        what = self.hear(text, seconds)
        if what == "stop":
            self._holding = False  # stay held: the stop is on its way, not one more click before it
            self._idle_holds = 0
        else:
            self._release(what in ("command", "wake"))
        return what

    # ---------------------------------------------------------------- Windows' own recogniser

    def _start_ears(self, gen: int) -> bool:
        def on_event(e: dict[str, Any]) -> None:
            self._on_ear(e, gen)

        try:
            if self._ears_factory is not None:
                ears = self._ears_factory(on_event)
            else:
                ears = winspeech.WindowsEars(on_event, language=self.language,
                                             pause_s=max(0.8, self.segmenter.pause_s))
            self._ears = ears
            ears.start()
        except Exception as e:  # noqa: BLE001
            log.warning("Windows speech recognition didn't start: %s", e)
            self._ears = None
            self.notice = f"Windows speech recognition didn't start ({e})"[:160]
            return False
        return True

    def _on_ear(self, e: dict[str, Any], gen: int) -> None:
        """One event from Windows' recogniser (reader thread)."""
        if gen != self._gen or not self.active or self.engine != "windows":
            return
        if "ready" in e:
            log.info("hands-free: Windows speech recognition is listening (%s)", e.get("ready") or "default language")
        elif "speech" in e:
            if self.muted or self._speaking:
                return
            self._speaking = True
            self._maybe_hold()
            self.on_speech(True)
            self.on_level(0.6)
        elif "quiet" in e:
            self._quiet_seq += 1
            seq = self._quiet_seq
            timer = threading.Timer(self.quiet_wait_s, self._quiet_check, args=(gen, seq))
            timer.daemon = True
            timer.start()
        elif "text" in e:
            self._ear_text(e)
        elif "fatal" in e:
            self._fall_back(gen, e)
        elif "exit" in e:
            self._ears_died(gen, e)
        elif "error" in e:
            log.warning("Windows speech recognition: %s (%s)", e.get("error"), e.get("hresult", ""))
        elif "restart" in e:
            log.debug("Windows speech session restarted (%s)", e.get("restart"))

    def _quiet_check(self, gen: int, seq: int) -> None:
        """The sound stopped and no sentence came: a cough or a door, not words."""
        if gen != self._gen or seq != self._quiet_seq or not self._speaking:
            return
        self._speaking = False
        self.on_speech(False)
        self._release(False)
        self.on_ignored("")

    def _ear_text(self, e: dict[str, Any]) -> None:
        self._quiet_seq += 1               # the sentence came: no "nothing heard" after all
        text = " ".join(str(e.get("text") or "").split())
        confidence = str(e.get("confidence") or "")
        was, self._speaking = self._speaking, False
        if was:
            self.on_speech(False)
        if self.muted:
            self._release(False)
            return
        addressed = bool(self.wake_word) and strip_wake(text, self.wake_word) is not None
        if confidence == "Rejected" or (confidence == "Low" and not addressed):
            log.info("hands-free: Windows wasn't sure it heard words (%s): %r", confidence, text[:60])
            self._release(False)
            self.on_ignored("")
            return
        self._resolve(text, 0.0)

    def _fall_back(self, gen: int, e: dict[str, Any]) -> None:
        """Windows can't listen here: use the voice detector + cloud transcription instead."""
        if e.get("privacy"):
            reason = winspeech.PRIVACY_HINT
        else:
            reason = (f"Windows speech recognition isn't working here ({str(e.get('fatal') or '')[:90]}). "
                      "Using cloud speech.")
        log.warning("hands-free: %s", reason)
        self.notice = reason
        ears, self._ears = self._ears, None
        if ears is not None:
            threading.Thread(target=ears.stop, args=(0.5,), daemon=True).start()
        if self._speaking:
            self._speaking = False
            self.on_speech(False)
        self._release(False)
        if gen != self._gen or not self.active:
            return
        if self._start_mic():
            self.on_error(reason)

    def _ears_died(self, gen: int, e: dict[str, Any]) -> None:
        now = self.clock()
        self._ear_deaths = [t for t in self._ear_deaths if now - t < 120.0] + [now]
        if len(self._ear_deaths) > 3:
            self._fall_back(gen, {"fatal": f"it stopped {len(self._ear_deaths)} times (code {e.get('exit')})"})
            return
        log.warning("hands-free: Windows speech helper stopped (code %s); starting it again", e.get("exit"))
        if self._speaking:
            self._speaking = False
            self.on_speech(False)
        self._release(False)
        time.sleep(self.restart_wait_s)
        if gen == self._gen and self.active and self.engine == "windows" and not self._start_ears(gen):
            self._fall_back(gen, {"fatal": self.notice or "it didn't start again"})

    def _release(self, for_jester: bool) -> None:
        """The sentence is over: let the task go on. Speech that wasn't for Jester three times running
        (a TV, people in the room) means no more holding for half a minute, so a task isn't slowed down."""
        if not self._holding:
            return
        self._holding = False
        self.on_hold(False)
        if for_jester:
            self._idle_holds = 0
            return
        self._idle_holds += 1
        if self._idle_holds >= 3:
            self._idle_holds = 0
            self._no_hold_until = self.clock() + 30.0

    # ---------------------------------------------------------------- what you said

    def hear(self, text: str, seconds: float = 0.0) -> str:
        """Decide what to do with one transcribed sentence. Returns what happened (for tests and logs)."""
        text = " ".join((text or "").split()).strip()
        if not text or not any(ch.isalnum() for ch in text):
            self.on_ignored(text)
            return "empty"
        if suspicious(text, seconds):
            log.info("hands-free: ignored a transcript that looks made up: %r", text[:60])
            self.on_ignored("")
            return "suspicious"
        rest = strip_wake(text, self.wake_word) if self.wake_word else None
        if self.busy() and is_halt(text if rest is None else rest):
            self.close_window()
            self.on_command("stop")  # "Jester stop", "no no wait", "ruko": stops at once, wake word or not
            return "stop"
        free = self.listening_freely()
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
        self.on_command(said)
        return "command"
