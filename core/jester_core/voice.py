"""Speech to text. The planner never receives audio: speech becomes text here, then goes to the planner.

Engines (``[voice] engine``):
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
import wave
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .config import Config, expand_url, split_ref
from .providers.base import AuthError, ProviderError, raise_for_status
from .secrets import get_secret

SAMPLE_RATE = 16_000
# Never "pip install jester": that name on PyPI is another project.
LOCAL_VOICE = "in a clone of Jester run uv sync --all-packages --extra voice"
SILENT_RMS = 60.0         # below this everywhere: no one spoke (no request, no cost)
SPEECH_FLOOR_RMS = 150.0  # the lowest level counted as speech when trimming


@dataclass
class Transcript:
    text: str
    engine: str
    language: str = ""
    seconds: float = 0.0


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
        return Transcript(text, "faster-whisper", info.language or "", len(pcm16) / 2 / SAMPLE_RATE)


class OpenAIAudioTranscriber:
    """OpenAI-compatible /audio/transcriptions (Groq whisper-large-v3-turbo)."""

    def __init__(self, provider_id: str, model: str, base_url: str, api_key: str | None,
                 client: httpx.Client | None = None, language: str = "") -> None:
        self.name = f"{provider_id}:{model}"
        self.provider_id, self.model, self.base_url = provider_id, model, base_url.rstrip("/")
        self.api_key, self.language = api_key, language
        self._client = client or httpx.Client(timeout=30)

    def warm(self) -> None:
        _warm_connection(self._client, self.base_url)

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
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
        text = (r.json().get("text") or "").strip()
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
        self._client = client or httpx.Client(timeout=30)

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
            want = reasoning.param(reasoning.model_meta(model))
            if want:
                body["reasoning"] = want
        return body

    def _once(self, model: str, audio: str) -> str:
        try:
            r = self._client.post(f"{self.base_url}/chat/completions", json=self._body(model, audio),
                                  headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.provider_id}: connection failed ({type(e).__name__})", self.provider_id) from e
        raise_for_status(r.status_code, r.text, self.provider_id, r.headers.get("retry-after"))
        try:
            return clean_transcript(r.json()["choices"][0]["message"].get("content") or "")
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
        self._client = client or httpx.Client(timeout=30)

    def warm(self) -> None:
        _warm_connection(self._client, self.base_url)

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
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
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise ProviderError("gemini: unexpected response shape", "gemini") from e
        if partial:
            partial(text)
        return Transcript(text, self.name, "", len(pcm16) / 2 / SAMPLE_RATE)


# 2.5 Flash-Lite first: no hidden reasoning (answers sooner) and ~40% cheaper audio than 3.1 Flash-Lite.
OPENROUTER_VOICE = ["google/gemini-2.5-flash-lite", "google/gemini-3.1-flash-lite", "mistralai/voxtral-small-24b-2507"]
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


def engine_for(cfg: Config) -> str:
    """The engine `auto` stands for right now: local, openrouter, gemini or groq ('' when none can work)."""
    engine = (cfg.voice or {}).get("engine", "auto")
    if engine != "auto":
        return engine
    if local_available():
        return "local"
    for pid in ("openrouter", "gemini", "groq"):
        if get_secret((cfg.providers.get(pid) or {}).get("key_env")):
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
        self.budget.check(est, 0.0, "sending speech to transcribe")
        out = self.inner.transcribe(pcm16, partial=partial)
        self.budget.record(est)
        return out


def make_transcriber(cfg: Config, client: httpx.Client | None = None) -> Transcriber:
    t = _make_transcriber(cfg, client)
    if isinstance(t, LocalWhisper):
        return t
    pid = str(getattr(t, "provider_id", "") or getattr(t, "name", "").split(":", 1)[0])
    if (cfg.providers.get(pid) or {}).get("billing") == "free":
        return t
    from .budget import Budget
    return BudgetedTranscriber(t, Budget(cfg.limits, task_limited=False))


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


def describe(cfg: Config) -> str:
    """One line for setup and doctor: what voice will use."""
    engine = engine_for(cfg)
    if engine == "local":
        return "Voice: on this computer (faster-whisper); audio never leaves it."
    if engine == "openrouter":
        return "Voice: Gemini Flash-Lite through OpenRouter, about $0.0001 for ten seconds. Audio is sent to transcribe."
    if engine == "gemini":
        return "Voice: Gemini (free tier) with your Gemini key. Audio is sent to Google to transcribe."
    if engine == "groq":
        return "Voice: Whisper on Groq with your Groq key. Audio is sent to Groq to transcribe."
    return "Voice: paste a key above to use it."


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


def is_halt(text: str, max_words: int = 6) -> bool:
    """A short sentence that asks to stop, wherever the word is: 'Jester stop', 'no no wait', 'arre ruko'."""
    t = " ".join((text or "").split())
    return bool(t) and len(t.split()) <= max_words and bool(_HALT.search(t))


def _wake_words(word: str) -> list[str]:
    w = word.strip().lower()
    return _WAKE_SOUNDALIKES.get(w, [w]) if w else []


def strip_wake(text: str, word: str = "jester") -> str | None:
    """'Hey Jester, open Chrome' -> 'open Chrome'; 'open Chrome, Jester' -> 'open Chrome'.

    None when the wake word isn't there. '' when you only said the wake word (it should listen).
    """
    names = _wake_words(word)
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
