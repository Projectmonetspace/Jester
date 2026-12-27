"""Push-to-talk: record while the talk hotkey (or the mic button) is held, then transcribe.

Audio stays on this machine with the default local engine (faster-whisper + Silero VAD).
With the local engine the HUD gets a live partial transcript about every 0.8 s; cloud
engines (Groq, OpenRouter) transcribe once on release, so partials never cost money.

The microphone needs sounddevice (bundled in the downloads; on Linux also the system's PortAudio:
``sudo apt install libportaudio2``). Speech-to-text runs locally with the ``voice`` extra
(``uv sync --all-packages --extra voice`` in a clone),
otherwise in the cloud with a key you saved (see jester_core.voice).
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from jester_core.config import Config
from jester_core.providers.base import ProviderError
from jester_core.stats import Moments, Said, new_sentence
from jester_core.voice import SAMPLE_RATE, Transcriber, engine_for, make_transcriber, trim_silence

from .early import EarlyListener

log = logging.getLogger(__name__)

MAX_SECONDS = 30
MIN_SECONDS = 0.35   # shorter than this is a tap, not speech
INSTALL_HINT = ("The microphone library is missing. On Linux: sudo apt install libportaudio2. "
                "With Python: github.com/Projectmonetspace/Jester/blob/main/docs/SETUP.md#install-with-python")


class VoiceUnavailable(RuntimeError):
    pass


def find_device(name: str, kind: str) -> int | None:
    """The sound device with this name, or None (the system's own) when it isn't plugged in now."""
    if not name:
        return None
    import sounddevice as sd  # type: ignore[import-not-found]

    for i, d in enumerate(sd.query_devices()):
        if d["name"] == name and d[f"max_{kind}_channels"] > 0:
            return i
    log.info("%r isn't connected: using the system's %s", name, "microphone" if kind == "input" else "speaker")
    return None


def devices(kind: str) -> list[str]:
    """The names of the microphones ("input") or speakers ("output") of this computer."""
    try:
        import sounddevice as sd  # type: ignore[import-not-found]
        return list(dict.fromkeys(d["name"] for d in sd.query_devices() if d[f"max_{kind}_channels"] > 0))
    except Exception:  # noqa: BLE001 - no sound system: nothing to choose
        return []


class Recorder:
    """16 kHz mono int16 from the default microphone (sounddevice / PortAudio)."""

    def __init__(self, rate: int = SAMPLE_RATE, max_s: float = MAX_SECONDS, device: str = "") -> None:
        self.device = device
        self.rate = rate
        self.max_bytes = int(rate * max_s) * 2
        self._chunks: list[bytes] = []
        self._size = 0
        self._lock = threading.Lock()
        self._stream: Any = None
        self.level = 0.0

    def start(self) -> None:
        try:
            import sounddevice as sd  # type: ignore[import-not-found]
        except (ImportError, OSError) as e:  # OSError: PortAudio library missing
            raise VoiceUnavailable(INSTALL_HINT) from e
        self._chunks, self._size, self.level = [], 0, 0.0

        def cb(indata: Any, frames: int, t: Any, status: Any) -> None:
            data = bytes(indata)
            with self._lock:
                if self._size < self.max_bytes:
                    self._chunks.append(data)
                    self._size += len(data)
            self.level = rms_level(data)

        try:
            self._stream = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16",
                                             blocksize=int(self.rate * 0.05), callback=cb,
                                             device=find_device(self.device, "input"))
            self._stream.start()
        except Exception as e:
            self._stream = None
            raise VoiceUnavailable(f"No microphone: {e}") from e

    def pcm(self) -> bytes:
        with self._lock:
            return b"".join(self._chunks)

    def since(self, index: int) -> tuple[int, bytes]:
        """Only new microphone blocks. Never copy the whole sentence on every tick."""
        with self._lock:
            end, chunks = len(self._chunks), self._chunks[index:]
        return end, b"".join(chunks)

    @property
    def seconds(self) -> float:
        return self._size / 2 / self.rate

    @property
    def full(self) -> bool:
        return self._size >= self.max_bytes

    def stop(self) -> bytes:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                log.debug("closing the mic failed", exc_info=True)
            self._stream = None
        self.level = 0.0
        return self.pcm()


def rms_level(pcm16: bytes) -> float:
    """0..1 loudness for the HUD's level ring (square-root shaped so quiet speech still shows)."""
    n = len(pcm16) // 2
    if n == 0:
        return 0.0
    import array
    a = array.array("h")
    a.frombytes(pcm16[: n * 2])
    mean_sq = sum(x * x for x in a[::4]) / max(1, len(a[::4]))
    return min(1.0, (mean_sq ** 0.5 / 6000.0) ** 0.5)


class PushToTalk:
    """Start on press, stop on release. Callbacks run on a worker thread: post to the GUI, don't touch it."""

    def __init__(self, cfg: Config, *, on_level: Callable[[float], None], on_partial: Callable[[str], None],
                 on_final: Callable[[str], None], on_error: Callable[[str], None],
                 on_status: Callable[[str], None] | None = None, recorder: Recorder | None = None,
                 transcriber: Transcriber | None = None, partial_every_s: float = 0.8,
                 early: EarlyListener | None = None, ears: Callable[[], Any] = lambda: None) -> None:
        self.cfg = cfg
        self.on_level, self.on_partial, self.on_final, self.on_error = on_level, on_partial, on_final, on_error
        self.on_status = on_status or (lambda s: None)
        self._own_recorder = recorder is None
        self.recorder = recorder or self._recorder(cfg)
        self._transcriber = transcriber
        self.partial_every_s = partial_every_s
        self.local = engine_for(cfg) == "local"
        self.early, self.ears = early, ears      # commands that begin while you speak; the detector that hears them, or None
        self._id = 0                             # of what you are saying now
        self.active = False
        self._released = 0.0
        self._gen = 0
        self._tx_lock = threading.Lock()

    @staticmethod
    def _recorder(cfg: Config) -> Recorder:
        v = cfg.voice or {}
        return Recorder(max_s=float(v.get("max_talk_s") or MAX_SECONDS), device=str(v.get("microphone") or ""))

    def configure(self, cfg: Config) -> None:
        """Use these settings from the next recording on."""
        if self._own_recorder and not self.active:
            self.recorder = self._recorder(cfg)
        with self._tx_lock:
            self.cfg, self._transcriber = cfg, None
            self.local = engine_for(cfg) == "local"

    def transcriber(self) -> Transcriber:
        with self._tx_lock:
            if self._transcriber is None:
                if self.local:
                    self.on_status("Loading the speech model…")
                try:
                    self._transcriber = make_transcriber(self.cfg)
                except (RuntimeError, ProviderError) as e:
                    raise VoiceUnavailable(str(e)) from e
            return self._transcriber

    def start(self) -> bool:
        if self.active:
            return False
        try:
            self.recorder.start()
        except VoiceUnavailable as e:
            self.on_error(str(e))
            return False
        self.active = True
        self._gen += 1
        gen = self._gen
        self._id = new_sentence()
        threading.Thread(target=self._monitor, args=(gen,), name="jester-ptt", daemon=True).start()
        # While you speak: load the local model, or open the connection to the cloud one.
        threading.Thread(target=self._warm, name="jester-ptt-load", daemon=True).start()
        return True

    def _warm(self) -> None:
        try:
            t = self.transcriber()
            warm = getattr(t, "warm", None)
            if warm is not None:
                warm()
        except Exception as e:
            log.debug("speech model failed to load: %s", e)

    def _monitor(self, gen: int) -> None:
        last_partial = time.monotonic()
        busy = threading.Event()
        ready: list[Any] = []
        seen = 0
        threading.Thread(target=lambda: ready.append(self._ears()), name="jester-ptt-early", daemon=True).start()
        while self.active and gen == self._gen:
            self.on_level(self.recorder.level)
            ahead = ready[0] if ready else None
            if ahead is not None and self.early is not None and (not seen or self.early.listening):
                if hasattr(self.recorder, "since"):
                    end, block = self.recorder.since(seen)
                else:
                    whole = self.recorder.pcm()
                    end, block = len(whole), whole[seen:]
                if block and self.active and gen == self._gen:
                    if seen == 0:
                        self.early.begin(ahead, self._id, block)
                    else:
                        self.early.feed(block)
                    seen = end
            if self.recorder.full:
                self.on_status(f"That's {self.recorder.max_bytes / 2 / self.recorder.rate:.0f} seconds: transcribing")
                self.stop()
                return
            now = time.monotonic()
            if (self.local and not busy.is_set() and now - last_partial >= self.partial_every_s
                    and self.recorder.seconds >= MIN_SECONDS and self._transcriber is not None):
                last_partial = now
                busy.set()
                threading.Thread(target=self._partial, args=(gen, self.recorder.pcm(), busy), daemon=True).start()
            time.sleep(0.05)
        if self.early is not None and not self.active and self.early.listening:
            self.early.drop()             # if it began in the moment you let go

    def _ears(self) -> Any:
        try:
            ears = self.ears() if self.early is not None else None
            return ears if getattr(ears, "early", False) else None
        except Exception:  # noqa: BLE001 - the whole sentence is still to come
            log.debug("no early commands", exc_info=True)
            return None

    def _partial(self, gen: int, pcm: bytes, busy: threading.Event) -> None:
        try:
            text = self.transcriber().transcribe(pcm).text.strip()
            if text and self.active and gen == self._gen:
                self.on_partial(text)
        except Exception:
            log.debug("partial transcript failed", exc_info=True)
        finally:
            busy.clear()

    def stop(self) -> None:
        """Release: transcribe what was said and hand it to on_final (empty text → on_error)."""
        if not self.active:
            return
        self.active = False
        self._released = time.monotonic()
        gen = self._gen
        if self.early is not None:
            self.early.end()
        pcm = self.recorder.stop()
        self.on_level(0.0)
        threading.Thread(target=self._final, args=(gen, pcm, self._id), name="jester-ptt-final", daemon=True).start()

    def cancel(self) -> None:
        self.active = False
        self._gen += 1
        if self.early is not None:
            self.early.drop()
        self.recorder.stop()
        self.on_level(0.0)

    def _final(self, gen: int, pcm: bytes, sentence: int = 0) -> None:
        if len(pcm) / 2 / SAMPLE_RATE < MIN_SECONDS:
            self.on_error("Hold the talk key while you speak")
            return
        if not self.local:  # the local engine has its own voice detector
            pcm = trim_silence(pcm)
            if not pcm:
                self.on_error("I didn't catch that")  # nothing but quiet: no request, no cost
                return
        try:
            text = self.transcriber().transcribe(pcm).text.strip()
        except VoiceUnavailable as e:
            self.on_error(str(e))
            return
        except Exception as e:
            log.warning("transcription failed: %s", e)
            self.on_error(f"Couldn't transcribe: {e}"[:120])
            return
        if gen != self._gen:
            return
        if text:
            self.on_final(Said(text, sentence, moments=Moments(spoken=self._released, text=time.monotonic())))
        else:
            self.on_error("I didn't catch that")
