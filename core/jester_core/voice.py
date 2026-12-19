"""Speech to text. No model ever receives audio: speech becomes text here, then goes to the planner.

Desktop: push-to-talk → Silero VAD trims silence → faster-whisper (base by default, small optional; int8 on
CPU). Optional cloud: Groq whisper-large-v3-turbo, or Qwen-Audio-3.1-ASR Flash through OpenRouter.
The microphone, hotkey and HUD transcript are wired up by the desktop app (Phase 3); this module only turns
16 kHz mono audio into text. faster-whisper and Silero are optional extras, imported lazily.
"""

from __future__ import annotations

import base64
import io
import wave
from dataclasses import dataclass
from typing import Any, Callable, Protocol

import httpx

from .config import Config, expand_url, split_ref
from .providers.base import ProviderError, raise_for_status
from .secrets import get_secret

SAMPLE_RATE = 16_000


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


def to_wav(pcm16: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm16)
    return buf.getvalue()


class LocalWhisper:
    """faster-whisper on the CPU with int8 weights. Install with: pip install 'jester[voice]'."""

    name = "local"

    def __init__(self, model: str = "base", compute_type: str = "int8", device: str = "cpu",
                 vad: str = "silero", language: str = "") -> None:
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as e:
            raise RuntimeError("local speech-to-text needs faster-whisper: pip install 'jester[voice]'") from e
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


class ChatAudioTranscriber:
    """Audio-in chat model (OpenRouter qwen/qwen-audio-3.1-asr-flash). Experimental."""

    def __init__(self, provider_id: str, model: str, base_url: str, api_key: str | None,
                 client: httpx.Client | None = None) -> None:
        self.name = f"{provider_id}:{model}"
        self.provider_id, self.model, self.base_url, self.api_key = provider_id, model, base_url.rstrip("/"), api_key
        self._client = client or httpx.Client(timeout=30)

    def transcribe(self, pcm16: bytes, *, partial: Callable[[str], None] | None = None) -> Transcript:
        audio = base64.b64encode(to_wav(pcm16)).decode()
        body = {"model": self.model, "messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": audio, "format": "wav"}}]}]}
        try:
            r = self._client.post(f"{self.base_url}/chat/completions", json=body,
                                  headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.provider_id}: connection failed ({type(e).__name__})", self.provider_id) from e
        raise_for_status(r.status_code, r.text, self.provider_id, r.headers.get("retry-after"))
        try:
            text = (r.json()["choices"][0]["message"].get("content") or "").strip()
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise ProviderError(f"{self.provider_id}: unexpected response shape", self.provider_id) from e
        if partial:
            partial(text)
        return Transcript(text, self.name, "", len(pcm16) / 2 / SAMPLE_RATE)


def make_transcriber(cfg: Config, client: httpx.Client | None = None) -> Transcriber:
    v = cfg.voice
    if v.get("engine", "local") == "local":
        return LocalWhisper(v.get("local_model", "base"), v.get("compute_type", "int8"), v.get("device", "cpu"),
                            v.get("vad", "silero"), v.get("language", ""))
    pid, model = split_ref(v.get("cloud_model") or "groq:whisper-large-v3-turbo")
    p = cfg.providers.get(pid)
    if p is None:
        raise ValueError(f"unknown speech-to-text provider {pid!r}")
    key = get_secret(p.get("key_env"))
    if p.get("key_env") and not key:
        raise ProviderError(f"{pid}: no key (set {p['key_env']})", pid)
    url = expand_url(p.get("base_url", ""))
    if pid == "openrouter":
        return ChatAudioTranscriber(pid, model, url, key, client)
    return OpenAIAudioTranscriber(pid, model, url, key, client, v.get("language", ""))


def listening_text(partial: str, limit: int = 40) -> str:
    """HUD pill text while listening: 'Listening: open chrome and…' (≤ limit chars)."""
    head = "Listening: "
    if not partial:
        return "Listening…"
    room = limit - len(head)
    body = partial if len(partial) <= room else partial[:room - 1].rstrip() + "…"
    return head + body
