import httpx
import pytest

from jester_core import config, voice
from jester_core.providers.base import ProviderError


def test_groq_transcription_request(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-0000000000000")
    seen = []

    def handler(r):
        seen.append(r)
        return httpx.Response(200, json={"text": " open chrome and search for weather "})

    cfg = config.load(overrides={"voice": {"engine": "groq", "cloud_model": "groq:whisper-large-v3-turbo"}})
    t = voice.make_transcriber(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    partials = []
    out = t.transcribe(b"\x00\x00" * 1600, partial=partials.append)
    assert out.text == "open chrome and search for weather" and partials == [out.text]
    body = seen[0].read()
    assert seen[0].url.path.endswith("/audio/transcriptions")
    assert b"whisper-large-v3-turbo" in body and b"RIFF" in body  # a WAV file, not raw audio
    assert seen[0].headers["authorization"].startswith("Bearer ")


def test_cloud_voice_without_key_says_so():
    cfg = config.load(overrides={"voice": {"engine": "groq"}})
    with pytest.raises(ProviderError, match="GROQ_API_KEY"):
        voice.make_transcriber(cfg)


def test_local_voice_explains_missing_extra(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(RuntimeError, match="jester\\[voice\\]"):
        voice.make_transcriber(config.load())


def test_listening_text_fits_the_pill():
    assert voice.listening_text("") == "Listening…"
    s = voice.listening_text("open chrome and search for the weather in Paris tomorrow")
    assert s.startswith("Listening: open chrome") and s.endswith("…") and len(s) <= 40


def test_voice_defaults():
    v = config.load().voice
    assert (v["engine"], v["local_model"], v["compute_type"], v["device"], v["vad"]) == (
        "local", "base", "int8", "cpu", "silero")
