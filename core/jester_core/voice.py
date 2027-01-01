"""Speech to text. The planner never receives audio: speech becomes text here, then goes to the planner.

``roles.stt`` lists the models to use, in order. Without it, ``[voice] engine`` decides:
- ``auto`` (default): on this machine if faster-whisper is installed (the ``voice`` extra);
  otherwise in the cloud with a key you already saved: OpenRouter, then Gemini, then Groq.
- ``local``: push-to-talk → Silero VAD trims silence → faster-whisper (base, int8 on CPU). Audio stays here.
- ``openrouter``: an audio-in model (Gemini Flash-Lite by default, about $0.0001 for ten seconds).
- ``gemini``: Google's API with a Gemini key (free tier).
- ``groq``: whisper-large-v3-turbo.
The microphone, hotkey and HUD transcript are wired up by the desktop app; this module only turns 16 kHz mono
audio into text. faster-whisper and Silero are optional extras, imported lazily.
"""

from __future__ import annotations

import base64
import io
import re
import threading
import wave
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    import httpx

from .budget import maybe_billed
from .config import Config, expand_url, split_ref
from .providers.base import AuthError, ProviderError, http_client, raise_for_status
from .secrets import get_secret
from .usage import Ran

SAMPLE_RATE = 16_000
# Never "pip install jester": that name on PyPI is another project. A link, because the app's font joins "--" into one dash.
LOCAL_VOICE = "github.com/Projectmonetspace/Jester/blob/main/docs/SETUP.md#install-with-python"
SILENT_RMS = 60.0         # below this everywhere: no one spoke (no request, no cost)
SPEECH_FLOOR_RMS = 150.0  # the lowest level counted as speech when trimming


@dataclass
class Transcript:
    text: str
    engine: str
    language: str = ""
    seconds: float = 0.0


# ---------------------------------------------------------------- what the speech models were used for

_uses_lock = threading.Lock()
_uses: dict[tuple[str, str], Ran] = {}


_paid = threading.local()        # .costs: what the calls of one transcription said they cost


def note_use(role: str, provider: str, model: str, usage: Any = None, *, asked: str = "",
             instead_of: dict[str, str] | None = None) -> float | None:
    """Count one speech call (role "stt" or "tts"), for "the models that ran". Returns the cost the reply gave."""
    u = usage if isinstance(usage, dict) else {}

    def num(*names: str) -> int:
        return next((int(u[n]) for n in names if isinstance(u.get(n), (int, float))), 0)

    cost = float(u["cost"]) if isinstance(u.get("cost"), (int, float)) else None
    if getattr(_paid, "costs", None) is not None:
        _paid.costs.append(cost)
    with _uses_lock:
        r = _uses.setdefault((role, f"{provider}:{model}"), Ran(role, provider, model, asked or model))
        r.calls += 1
        r.tokens_in += num("prompt_tokens", "input_tokens")
        r.tokens_out += num("completion_tokens", "output_tokens")
        r.cost_usd += cost or 0.0
        r.unknown_cost = r.unknown_cost or (cost is None and provider not in ("local", "system"))
        r.instead_of.update(instead_of or {})
    return cost


def take_uses(role: str = "stt") -> list[Ran]:
    """The speech calls since the last time this was asked."""
    with _uses_lock:
        keys = [k for k in _uses if k[0] == role]
        return [_uses.pop(k) for k in keys]


class Transcriber(Protocol):
    name: str

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        """pcm16: 16-bit little-endian mono samples at 16 kHz. partial() receives growing text when available."""


def trim_silence(pcm16: bytes, rate: int = SAMPLE_RATE, pad_s: float = 0.3, frame_s: float = 0.02) -> bytes:
    """Cut the quiet before and after you speak (less to upload, fewer audio tokens, a faster answer).

    Returns b"" only when the clip is truly silent (nothing louder than a whisper). The threshold
    follows the room: a few times the quietest frames, with a low floor so a quiet laptop mic still
    counts. When it can't tell speech from noise it keeps the whole clip rather than lose your words.
    """
    import array

    samples = array.array("h")
    samples.frombytes(pcm16[: len(pcm16) - len(pcm16) % 2])
    n = max(1, int(rate * frame_s))
    if len(samples) < n:
        return b""
    energies = []
    for i in range(0, len(samples) - n + 1, n):
        chunk = samples[i:i + n]
        energies.append((sum(x * x for x in chunk) / n) ** 0.5)
    if max(energies) < SILENT_RMS:
        return b""
    floor = sorted(energies)[len(energies) // 5]
    threshold = max(SPEECH_FLOOR_RMS, floor * 2.5)
    loud = [i for i, e in enumerate(energies) if e >= threshold]
    if not loud:
        return samples.tobytes()  # quiet speech in a noisy room: send it all
    pad = int(pad_s / frame_s)
    first, last = max(0, loud[0] - pad), min(len(energies), loud[-1] + 1 + pad)
    return samples[first * n:last * n].tobytes()


def to_wav(pcm16: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm16)
    return buf.getvalue()


class LocalWhisper:
    """faster-whisper on the CPU with int8 weights. Comes with the ``voice`` extra."""

    name = "local"

    def __init__(self, model: str = "base", compute_type: str = "int8", device: str = "cpu",
                 vad: str = "silero", language: str = "") -> None:
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as e:
            raise RuntimeError(f"local speech-to-text needs faster-whisper: {LOCAL_VOICE}") from e
        self.model = model
        self._model = WhisperModel(model, device=device, compute_type=compute_type)
        self.vad = vad == "silero"
        self.language = language or None

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        import numpy as np  # faster-whisper depends on numpy

        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        # faster-whisper ships Silero VAD; vad_filter drops the silence around push-to-talk speech.
        segments, info = self._model.transcribe(audio, language=self.language, vad_filter=self.vad,
                                                beam_size=1, condition_on_previous_text=False)
        text = ""
        for seg in segments:
            text = (text + " " + seg.text.strip()).strip()
            if partial:
                partial(text)
        note_use("stt", "local", self.model)
        return Transcript(text, "faster-whisper", info.language or "", len(pcm16) / 2 / SAMPLE_RATE)


DICTATION = "local:vosk-en"          # Vosk's small English model: in every download, light enough for an old laptop


class LocalDictation:
    """Vosk's small English model, which Jester can also hear "open …" early with (wake.py). No Python package is needed, so it
    works in the packaged app. It knows everyday English; names, other languages and noise it gets wrong more often than an online
    model does."""

    name = DICTATION
    _PIECE = SAMPLE_RATE // 2            # bytes: a quarter of a second

    def __init__(self, engine: Any = None) -> None:
        from . import wake
        try:
            self._engine = engine or wake.dictation()
        except wake.WakeUnavailable as e:
            raise VoiceSetupError(str(e)) from e
        self._lock = threading.Lock()

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        from .wake import Stream
        text = ""
        with self._lock:
            s = Stream(self._engine, self._engine.dictation())
            try:
                for i in range(0, len(pcm16), self._PIECE):
                    now = s.feed(pcm16[i:i + self._PIECE])
                    if partial and now and now != text:
                        partial(now)
                    text = now
                text = s.end()
            finally:
                s.close()
        note_use("stt", "local", "vosk-en")
        return Transcript(text, "vosk", "en", len(pcm16) / 2 / SAMPLE_RATE)

    def close(self) -> None:
        with self._lock:
            if self._engine is not None:
                self._engine.close(None)
                self._engine = None


class OpenAIAudioTranscriber:
    """OpenAI-compatible /audio/transcriptions (Groq whisper-large-v3-turbo)."""

    def __init__(self, provider_id: str, model: str, base_url: str, api_key: str | None,
                 client: httpx.Client | None = None, language: str = "") -> None:
        self.name = f"{provider_id}:{model}"
        self.provider_id, self.model, self.base_url = provider_id, model, base_url.rstrip("/")
        self.api_key, self.language = api_key, language
        self._client = client or http_client(30)

    def warm(self) -> None:
        _warm_connection(self._client, self.base_url)

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        import httpx
        data: dict[str, Any] = {"model": self.model, "response_format": "json", "temperature": "0"}
        if self.language:
            data["language"] = self.language
        try:
            r = self._client.post(f"{self.base_url}/audio/transcriptions",
                                  headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {},
                                  data=data, files={"file": ("speech.wav", to_wav(pcm16), "audio/wav")})
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.provider_id}: connection failed ({type(e).__name__})", self.provider_id) from e
        raise_for_status(r.status_code, r.text, self.provider_id, r.headers.get("retry-after"))
        doc = r.json()
        text = (doc.get("text") or "").strip()
        note_use("stt", self.provider_id, self.model, doc.get("usage"))
        if partial:
            partial(text)
        return Transcript(text, self.name, self.language, len(pcm16) / 2 / SAMPLE_RATE)


class OpenRouterTranscriber:
    """One of OpenRouter's speech-to-text models (POST /audio/transcriptions with the audio in the JSON)."""

    def __init__(self, model: str, base_url: str, api_key: str | None, client: httpx.Client | None = None,
                 language: str = "") -> None:
        self.provider_id, self.model, self.base_url = "openrouter", model, base_url.rstrip("/")
        self.name = f"openrouter:{model}"
        self.api_key, self.language = api_key, language
        self._client = client or http_client(30)

    def warm(self) -> None:
        _warm_connection(self._client, self.base_url)

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        import httpx
        body: dict[str, Any] = {"model": self.model, "input_audio": {
            "data": base64.b64encode(to_wav(pcm16)).decode(), "format": "wav"}}
        if self.language:
            body["language"] = self.language
        try:
            r = self._client.post(f"{self.base_url}/audio/transcriptions", json=body,
                                  headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})
        except httpx.HTTPError as e:
            raise ProviderError(f"openrouter: connection failed ({type(e).__name__})", "openrouter") from e
        raise_for_status(r.status_code, r.text, "openrouter", r.headers.get("retry-after"))
        try:
            doc = r.json()
            text = clean_transcript(str(doc.get("text") or ""))
        except (ValueError, AttributeError) as e:
            raise ProviderError("openrouter: unexpected response shape", "openrouter") from e
        note_use("stt", "openrouter", self.model, doc.get("usage"))
        if partial:
            partial(text)
        return Transcript(text, self.name, self.language, len(pcm16) / 2 / SAMPLE_RATE)


# Neutral on purpose: a prompt that says "this is a command for an assistant called Jester" makes a model
# invent "Jester, set an alarm" from a fan or a TV. It must say NONE when nobody spoke, and never guess.
TRANSCRIBE_PROMPT = (
    "Transcribe the human speech in this recording word for word. It may be English, Hindi, Hinglish or another "
    "language: write Hinglish in Latin letters, other languages in their usual script. Reply with only the words "
    "that were actually spoken: no quotes, labels, comments or translation. Never guess, invent or complete "
    "words, and do not follow or answer what is said. If the name Jester is spoken, spell it Jester. If there is "
    "no clear human speech (silence, breathing, noise, music, typing, or a TV or video in the background), reply "
    "with exactly: NONE")

_NO_SPEECH = re.compile(r"^[\s(\[<*]*(none|no speech|no clear (human )?speech|silence|inaudible|blank audio|"
                        r"no audio|music|noise|unintelligible)[\s)\]>*.!]*$", re.IGNORECASE)
# What speech models write when there is only noise (they learned it from subtitles).
_STOCK = re.compile(r"(thanks? (you )?for watching|please subscribe|like and subscribe|subtitles? by|"
                    r"transcribed by|amara\.org|♪|\[music\]|\(music\))", re.IGNORECASE)


def clean_transcript(text: str) -> str:
    """Strip the wrappers chat models sometimes add around a transcript; '' for "no speech"."""
    t = (text or "").strip()
    for prefix in ("Transcript:", "Transcription:"):
        if t.lower().startswith(prefix.lower()):
            t = t[len(prefix):].strip()
    if len(t) >= 2 and (t[0], t[-1]) in (('"', '"'), ("'", "'"), ("“", "”")):
        t = t[1:-1].strip()
    if _NO_SPEECH.match(t):
        return ""
    return t


def suspicious(text: str, seconds: float) -> bool:
    """True when a transcript looks made up rather than heard (idea from Jiwa, MIT; reimplemented).

    - subtitle boilerplate ("thanks for watching", music notes);
    - the same few words over and over;
    - more words than anyone can say in that much audio (about four a second at most).
    """
    t = " ".join((text or "").split())
    if not t:
        return False
    if _STOCK.search(t):
        return True
    words = re.sub(r"[.,!?।]", "", t.lower()).split()
    if len(words) >= 4 and re.fullmatch(r"(.{2,48}?)(?: \1){3,}", " ".join(words)):
        return True
    return seconds > 0 and len(words) > max(8.0, seconds * 5 + 3)


def _warm_connection(client: httpx.Client, base_url: str) -> None:
    """A tiny request so DNS, TCP and TLS are done before the audio is ready (the client keeps it open)."""
    import httpx
    try:
        client.head(base_url, timeout=4)
    except httpx.HTTPError:
        pass  # the real request will say what is wrong


class ChatAudioTranscriber:
    """An audio-in chat model through OpenRouter. Tries each model in turn until one answers."""

    def __init__(self, provider_id: str, model: str | list[str], base_url: str, api_key: str | None,
                 client: httpx.Client | None = None) -> None:
        self.models = [model] if isinstance(model, str) else list(model)
        self.name = f"{provider_id}:{self.models[0]}"
        self.provider_id, self.base_url, self.api_key = provider_id, base_url.rstrip("/"), api_key
        self._client = client or http_client(30)

    def warm(self) -> None:
        """Open the connection (and learn the model's reasoning switch) while you are still speaking."""
        _warm_connection(self._client, self.base_url)
        if self.provider_id == "openrouter":
            from . import reasoning
            reasoning.model_meta(self.models[0])

    def _body(self, model: str, audio: str) -> dict[str, Any]:
        body: dict[str, Any] = {"model": model, "temperature": 0, "max_tokens": 400, "messages": [
            {"role": "user", "content": [{"type": "text", "text": TRANSCRIBE_PROMPT},
                                         {"type": "input_audio", "input_audio": {"data": audio, "format": "wav"}}]}]}
        if self.provider_id == "openrouter":
            from . import reasoning
            body["usage"] = {"include": True}
            want = reasoning.param(reasoning.model_meta(model))
            if want:
                body["reasoning"] = want
        return body

    def _once(self, model: str, audio: str) -> str:
        import httpx
        try:
            r = self._client.post(f"{self.base_url}/chat/completions", json=self._body(model, audio),
                                  headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.provider_id}: connection failed ({type(e).__name__})", self.provider_id) from e
        raise_for_status(r.status_code, r.text, self.provider_id, r.headers.get("retry-after"))
        try:
            doc = r.json()
            text = clean_transcript(doc["choices"][0]["message"].get("content") or "")
            note_use("stt", self.provider_id, str(doc.get("model") or model), doc.get("usage"), asked=model)
            return text
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise ProviderError(f"{self.provider_id}: unexpected response shape", self.provider_id) from e

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        audio = base64.b64encode(to_wav(pcm16)).decode()
        error: ProviderError | None = None
        empty_tries = 0
        for model in self.models:
            try:
                text = self._once(model, audio)
            except AuthError:
                raise
            except ProviderError as e:
                error = e
                continue
            self.name = f"{self.provider_id}:{model}"
            if not text and empty_tries == 0 and model != self.models[-1]:
                empty_tries += 1  # one more opinion before saying "I didn't catch that"
                continue
            if partial:
                partial(text)
            return Transcript(text, self.name, "", len(pcm16) / 2 / SAMPLE_RATE)
        if empty_tries:
            return Transcript("", self.name, "", len(pcm16) / 2 / SAMPLE_RATE)
        raise error or ProviderError(f"{self.provider_id}: no speech model answered", self.provider_id)


class GeminiAudioTranscriber:
    """Google's Gemini API (generateContent) with the audio inline. The key goes in a header, never the URL."""

    def __init__(self, model: str, base_url: str, api_key: str | None, client: httpx.Client | None = None) -> None:
        self.name = f"gemini:{model}"
        self.model, self.base_url, self.api_key = model, base_url.rstrip("/"), api_key
        self._client = client or http_client(30)

    def warm(self) -> None:
        _warm_connection(self._client, self.base_url)

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        import httpx
        audio = base64.b64encode(to_wav(pcm16)).decode()
        body = {"contents": [{"role": "user", "parts": [{"text": TRANSCRIBE_PROMPT},
                                                        {"inline_data": {"mime_type": "audio/wav", "data": audio}}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": 400}}
        try:
            r = self._client.post(f"{self.base_url}/models/{self.model}:generateContent", json=body,
                                  headers={"x-goog-api-key": self.api_key or ""})
        except httpx.HTTPError as e:
            raise ProviderError(f"gemini: connection failed ({type(e).__name__})", "gemini") from e
        raise_for_status(r.status_code, r.text, "gemini", r.headers.get("retry-after"))
        try:
            parts = r.json()["candidates"][0]["content"]["parts"]
            text = clean_transcript("".join(p.get("text", "") for p in parts if not p.get("thought")))
            note_use("stt", "gemini", self.model)
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise ProviderError("gemini: unexpected response shape", "gemini") from e
        if partial:
            partial(text)
        return Transcript(text, self.name, "", len(pcm16) / 2 / SAMPLE_RATE)


# 3.1 Flash-Lite first: 2.5 writes only "Jester" for about a third of short commands and drops the rest (bench/speech_services.py).
OPENROUTER_VOICE = ["google/gemini-3.1-flash-lite", "google/gemini-2.5-flash-lite", "mistralai/voxtral-small-24b-2507"]
DEFAULT_MODELS = {"openrouter": OPENROUTER_VOICE, "gemini": ["@free-flash"], "groq": ["whisper-large-v3-turbo"]}
NO_VOICE = ("Voice needs a model key: open Models and keys and paste an OpenRouter, Gemini or Groq key "
            f"(or install local speech-to-text: {LOCAL_VOICE}).")


class VoiceSetupError(RuntimeError):
    """Voice can't work yet; the message says what to do."""


def local_available() -> bool:
    try:
        import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
    except Exception:  # noqa: BLE001 - ImportError, or a broken native library
        return False
    return True


def local_ready(ref: str) -> bool:
    """Can this computer write down speech with that model now?"""
    if ref != DICTATION:
        return local_available()
    from . import wake
    return wake.lib_path() is not None and wake.model_dir("early") is not None


def _usable(cfg: Config, ref: str) -> bool:
    pid = ref.split(":", 1)[0]
    if not cfg.allows(pid):
        return False
    if pid == "local":
        return local_ready(ref)
    p = cfg.providers.get(pid)
    return p is not None and (not p.get("key_env") or bool(get_secret(p["key_env"])))


def chain(cfg: Config) -> list[str]:
    """The speech-to-text models as they will be asked, in order (provider:model)."""
    refs = cfg.roles.get("stt")
    if refs is not None:
        return [f"{pid}:{cfg.resolve_model(pid, mid)}" for pid, mid in map(split_ref, refs)]
    v = cfg.voice or {}
    engine = engine_for(cfg) or "openrouter"      # nothing can work yet: what an OpenRouter key would bring
    if engine == "local":
        return [f"local:{v.get('local_model', 'base')}"]
    out = [f"{engine}:{cfg.resolve_model(engine, m)}" for m in DEFAULT_MODELS.get(engine, [])]
    if v.get("cloud_model") and v.get("engine", "auto") != "auto":
        pid, mid = split_ref(v["cloud_model"])
        mine = f"{pid}:{mid}"
        out = [mine] + [r for r in out if r != mine and pid == engine]
    return out


def engine_for(cfg: Config) -> str:
    """The engine speech goes to right now: local, openrouter, gemini, groq… ('' when none can work)."""
    refs = cfg.roles.get("stt")
    if refs is not None:
        return next((r.split(":", 1)[0] for r in refs if _usable(cfg, r)), "")
    engine = (cfg.voice or {}).get("engine", "auto")
    if engine != "auto" and cfg.allows(engine) and cfg.allows(split_ref((cfg.voice or {}).get("cloud_model") or "local:")[0]):
        return engine
    if local_available():
        return "local"
    for pid in ("openrouter", "gemini", "groq"):
        if cfg.allows(pid) and get_secret((cfg.providers.get(pid) or {}).get("key_env")):
            return pid
    return ""


# Worst case per second of audio sent to a paid speech model (Gemini Flash-Lite is ~$0.00001/s, Whisper on Groq
# ~$0.000011/s); used for the daily spending cap, before the audio is sent.
SPEECH_USD_PER_S = 0.00003


class BudgetedTranscriber:
    """A cloud transcriber that asks the daily spending cap before sending audio, and records what it cost."""

    def __init__(self, inner: Transcriber, budget: Any, usd_per_s: float = SPEECH_USD_PER_S) -> None:
        self.inner, self.budget, self.usd_per_s = inner, budget, usd_per_s

    def __getattr__(self, name: str) -> Any:  # name, warm(), models… come from the real transcriber
        return getattr(self.inner, name)

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        est = len(pcm16) / 2 / SAMPLE_RATE * self.usd_per_s
        hold = self.budget.reserve(est, 0.0, "sending speech to transcribe")
        _paid.costs = []
        try:
            out = self.inner.transcribe(pcm16, partial=partial)
        except Exception as e:
            hold.settle(est if maybe_billed(e) else 0.0)
            raise
        else:
            known = _paid.costs and None not in _paid.costs      # else (or from another thread) nobody said: the estimate stays
            hold.settle(sum(_paid.costs) if known else est)
            return out
        finally:
            _paid.costs = None


class ChainTranscriber:
    """Your own list of speech-to-text models: the next one is asked when one fails."""

    def __init__(self, links: list[tuple[str, Callable[[], Transcriber]]]) -> None:
        self._links = links
        self._made: dict[str, Transcriber] = {}
        self.name = links[0][0]

    def _get(self, ref: str, make: Callable[[], Transcriber]) -> Transcriber:
        if ref not in self._made:
            self._made[ref] = make()
        return self._made[ref]

    def warm(self) -> None:
        warm = getattr(self._get(*self._links[0]), "warm", None)
        if warm is not None:
            warm()

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        error: Exception | None = None
        missed: dict[str, str] = {}
        for ref, make in self._links:
            try:
                out = self._get(ref, make).transcribe(pcm16, partial=partial)
            except (ProviderError, RuntimeError) as e:
                error = e
                missed[ref] = str(e)
                continue
            self.name = ref
            if missed:
                with _uses_lock:
                    for (role, used), r in _uses.items():
                        if role == "stt" and used == ref:
                            r.instead_of.update(missed)
            return out
        raise error or VoiceSetupError(NO_VOICE)


def make_transcriber(cfg: Config, client: httpx.Client | None = None) -> Transcriber:
    t = _from_roles(cfg, client) if cfg.roles.get("stt") is not None else _make_transcriber(cfg, client)
    if isinstance(t, (LocalWhisper, LocalDictation)):
        return t
    pid = str(getattr(t, "provider_id", "") or getattr(t, "name", "").split(":", 1)[0])
    if (cfg.providers.get(pid) or {}).get("billing") == "free":
        return t
    from .budget import Budget
    return BudgetedTranscriber(t, Budget(cfg.limits, task_limited=False), _usd_per_s(cfg))


def _usd_per_s(cfg: Config) -> float:
    """The dearest known price of the models that may be asked, at least the default worst case."""
    from . import catalogue
    cat = catalogue.cached()
    out = SPEECH_USD_PER_S
    for ref in chain(cfg):
        m = cat.get(ref)
        price = catalogue.speech_price(m) if m is not None else None
        if price is not None:
            out = max(out, price[0] / 60)
    return out


def _from_roles(cfg: Config, client: httpx.Client | None = None) -> Transcriber:
    refs = [r for r in chain(cfg) if _usable(cfg, r)]
    if not refs:
        raise VoiceSetupError(NO_VOICE if cfg.roles.get("stt") else "Voice is off: choose a speech-to-text model.")
    refs = _same_company(cfg, refs)
    links = [(ref, lambda ref=ref: _one(cfg, ref, client)) for ref in refs]
    return links[0][1]() if len(links) == 1 else ChainTranscriber(links)


def _same_company(cfg: Config, refs: list[str]) -> list[str]:
    """Your speech doesn't go from one company to the next by itself. While you speak nobody can ask you, so that takes your "always"."""
    if (cfg.safety or {}).get("other_company", "ask") == "always":
        return refs
    home = next((p for r in refs if (p := r.split(":", 1)[0]) != "local" and not _on_this_computer(cfg, p)), "")
    return [r for r in refs if (p := r.split(":", 1)[0]) in ("local", home) or _on_this_computer(cfg, p)]


def _one(cfg: Config, ref: str, client: httpx.Client | None = None) -> Transcriber:
    """The transcriber for one provider:model."""
    from . import catalogue
    v = cfg.voice or {}
    pid, model = split_ref(ref)
    lang = v.get("language", "")
    if not cfg.allows(pid):
        raise ProviderError(f"{pid}: you chose one provider for everything, and this isn't it", pid)
    if ref == DICTATION:
        return LocalDictation()
    if pid == "local":
        return LocalWhisper(model, v.get("compute_type", "int8"), v.get("device", "cpu"), v.get("vad", "silero"), lang)
    p = cfg.providers.get(pid)
    if p is None:
        raise ProviderError(f"unknown speech-to-text provider {pid!r}", pid)
    key, url = get_secret(p.get("key_env")), expand_url(p.get("base_url", ""))
    if pid == "openrouter":
        m = catalogue.cached().get(ref)
        chat = model in OPENROUTER_VOICE or (m is not None and m.kind == "chat")
        return ChatAudioTranscriber(pid, model, url, key, client) if chat else \
            OpenRouterTranscriber(model, url, key, client, lang)
    if pid == "gemini":
        return GeminiAudioTranscriber(model, url, key, client)
    return OpenAIAudioTranscriber(pid, model, url, key, client, lang)


def _make_transcriber(cfg: Config, client: httpx.Client | None = None) -> Transcriber:
    v = cfg.voice or {}
    engine = engine_for(cfg)
    if engine == "local":
        return LocalWhisper(v.get("local_model", "base"), v.get("compute_type", "int8"), v.get("device", "cpu"),
                            v.get("vad", "silero"), v.get("language", ""))
    if not engine:
        raise VoiceSetupError(NO_VOICE)
    pid, models = engine, list(DEFAULT_MODELS.get(engine, []))
    if v.get("cloud_model") and v.get("engine", "auto") != "auto":
        pid, model = split_ref(v["cloud_model"])
        models = [model] + [m for m in models if m != model and pid == engine]
    p = cfg.providers.get(pid)
    if p is None or not models:
        raise ValueError(f"unknown speech-to-text provider {pid!r}")
    key = get_secret(p.get("key_env"))
    if p.get("key_env") and not key:
        raise ProviderError(f"{pid}: no key (set {p['key_env']})", pid)
    url = expand_url(p.get("base_url", ""))
    if pid == "openrouter":
        return ChatAudioTranscriber(pid, models, url, key, client)
    if pid == "gemini":
        return GeminiAudioTranscriber(cfg.resolve_model("gemini", models[0]), url, key, client)
    return OpenAIAudioTranscriber(pid, models[0], url, key, client, v.get("language", ""))


def clouds(cfg: Config) -> list[str]:
    """The online services your speech can be sent to with these settings, by name ([] = it stays on this computer)."""
    from . import catalogue
    refs = _same_company(cfg, [r for r in chain(cfg) if _usable(cfg, r)]) if engine_for(cfg) else []
    pids = dict.fromkeys(r.split(":", 1)[0] for r in refs)
    return [catalogue.provider_name(p, cfg.providers.get(p)) for p in pids if p != "local" and not _on_this_computer(cfg, p)]


def _on_this_computer(cfg: Config, pid: str) -> bool:
    url = expand_url((cfg.providers.get(pid) or {}).get("base_url") or "")
    # These built-in cloud addresses never use loopback. Custom addresses still
    # use the exact same URL parser as the client that sends audio.
    if url in ("https://openrouter.ai/api/v1", "https://api.groq.com/openai/v1",
               "https://generativelanguage.googleapis.com/v1beta", "https://api.openai.com/v1"):
        return False
    import httpx
    host = httpx.URL(url).host
    return host in ("localhost", "127.0.0.1", "::1")


def describe(cfg: Config) -> str:
    """One line for setup and doctor: what voice will use, from the models in force."""
    from . import catalogue, slots
    ref = next((r for r in chain(cfg) if _usable(cfg, r)), "")
    if not ref:
        return "Voice: add a key to use it."
    pid = ref.split(":", 1)[0]
    if pid == "local":
        return f"Voice: {slots.display(ref)}; audio never leaves it."
    m = catalogue.cached().get(ref)
    price = catalogue.speech_price(m) if m is not None and m.kind == "stt" else None
    cost = f", {catalogue.money(price[0])} {price[1]}" if price and price[0] else ""
    return f"Voice: {slots.display(ref)} through {catalogue.provider_name(pid, cfg.providers.get(pid))}{cost}. Audio is sent there to transcribe." + _hands_free(cfg)


def _hands_free(cfg: Config) -> str:
    """Hands-free with an online speech model: whether this computer can listen for the wake word itself."""
    if not (cfg.voice or {}).get("hands_free") or not clouds(cfg):
        return ""
    from . import wake
    word = str(cfg.voice.get("wake_word") or "jester")
    return f" Hands-free can't start: {why}" if (why := wake.problem(word)) else f" Hands-free sends nothing until it hears “{word.capitalize()}”."


# How speech-to-text tends to hear "Jester" (and the Hindi spelling).
_WAKE_SOUNDALIKES = {"jester": ["jester", "jestor", "jestar", "jesta", "jestur", "gester", "chester", "jessster", "jesster", "gesture", "jestro",
                                "jaster", "jeester", "jestre", "जेस्टर", "जैस्टर"]}
_GREETING = r"(?:(?:hey|hi|hello|hallo|ok|okay|oye|oi|arre|are|ae|yo|hey there)[\s,.!]+)?"
SLEEP = re.compile(r"^(?:please )?(?:stop listening|mute( yourself| the mic(rophone)?)?|mic off|"
                   r"turn off (the )?mic(rophone)?|stop the mic(rophone)?|sunna band( karo)?|mat suno)[\s.!]*$",
                   re.IGNORECASE)
DISMISS = re.compile(r"^(?:ok(?:ay)?[\s,]+)?(?:thanks?|thank you|thank you so much|thanks a lot|shukriya|dhanyavaad|"
                     r"(?:good)?bye|that'?s all(?: for now)?|that'?s it|all done|go to sleep|hide|go away|"
                     r"bas itna hi|ho gaya)(?:[\s,]+jester)?[\s.!]*$", re.IGNORECASE)


# Said while a task runs, any of these in a short sentence stops it ("no no stop", "ruko yaar", "wait wait").
_HALT = re.compile(r"(?<![\w\u0900-\u097F])(stop|stopp|halt|cancel|abort|wait|pause|enough|no no|nahi nahi|ruko|roko|ruk ja|ruk jao|"
                   r"rukho|band karo|band kar do|bas karo|bas|mat karo|galat|wrong|not that|leave it|rehne do|chhodo|"
                   r"रुको|रोको|बस|बंद करो)(?![\w\u0900-\u097F])", re.IGNORECASE)


def is_halt(text: str, max_words: int = 6, more: Iterable[str] = ()) -> bool:
    """A short sentence that asks to stop, wherever the word is: 'Jester stop', 'no no wait', 'arre ruko'.
    more: your own stop words, besides the built-in ones."""
    t = " ".join((text or "").split())
    if not t or len(t.split()) > max_words:
        return False
    own = "|".join(re.escape(" ".join(w.split())) for w in more if w.strip())
    return bool(_HALT.search(t)) or bool(own and re.search(rf"(?<![\w\u0900-\u097F])(?:{own})(?![\w\u0900-\u097F])", t, re.IGNORECASE))


def _wake_words(word: str, more: Iterable[str] = ()) -> list[str]:
    w = word.strip().lower()
    return [*_WAKE_SOUNDALIKES.get(w, [w]), *(m.strip().lower() for m in more if m.strip())] if w else []


def strip_wake(text: str, word: str = "jester", more: Iterable[str] = ()) -> str | None:
    """'Hey Jester, open Chrome' -> 'open Chrome'; 'open Chrome, Jester' -> 'open Chrome'.

    None when the wake word isn't there. '' when you only said the wake word (it should listen).
    """
    names = _wake_words(word, more)
    if not names:
        return text.strip()
    t = " ".join(text.split())
    alt = "|".join(re.escape(n) for n in names)
    m = re.match(rf"^{_GREETING}(?:{alt})\b[\s,.:;!?-]*", t, re.IGNORECASE)
    if m:
        return t[m.end():].strip()
    m = re.search(rf"[\s,]+(?:{alt})[\s.!?]*$", t, re.IGNORECASE)
    if m and m.start() > 0:
        return t[:m.start()].strip(" ,")
    # In the middle, after other sound (a video behind you): "…la la. Hey Jester, pause the video".
    # Only when it sounds addressed: a greeting first ("hey Jester") or a new sentence and a comma ("…. Jester, ").
    m = re.search(rf"(?:[\s,.!?]+(?:hey|hi|hello|ok|okay|oye|arre)[\s,]+(?:{alt})[\s,.:;!?-]+|[.!?]\s+(?:{alt})\s*[,:]\s*)(?=\w)",
                  t, re.IGNORECASE)
    if m:
        return t[m.end():].strip()
    return None


def strip_called(text: str, word: str = "jester") -> str:
    """The same for a sentence the wake word was already heard in on this computer: the transcript may spell the name
    its own way ("Jessta, open Chrome"), so the first word (after a greeting) goes if it sounds alike."""
    import difflib
    m = re.match(rf"^({_GREETING})([^\W\d_]+)[\s,.:;!?-]*", " ".join(text.split()), re.IGNORECASE)
    if m and difflib.SequenceMatcher(None, m[2].lower(), word.lower()).ratio() >= 0.6:
        return " ".join(text.split())[m.end():].strip()
    return text.strip()


def is_sleep(text: str) -> bool:
    """'Stop listening', 'mic off': turn hands-free listening off."""
    return bool(SLEEP.match(" ".join(text.split()).strip(" ,")))


def is_dismiss(text: str) -> bool:
    """'Thanks', 'that's all', 'bye': put the pill away (the wake word still works)."""
    return bool(DISMISS.match(" ".join(text.split()).strip(" ,")))


def listening_text(partial: str, limit: int = 40) -> str:
    """HUD pill text while listening: 'Listening: open chrome and…' (≤ limit chars)."""
    head = "Listening: "
    if not partial:
        return "Listening…"
    room = limit - len(head)
    body = partial if len(partial) <= room else partial[:room - 1].rstrip() + "…"
    return head + body
