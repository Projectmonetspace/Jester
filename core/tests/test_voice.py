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
        voice.make_transcriber(config.load(overrides={"voice": {"engine": "local"}}))


def test_auto_voice_without_local_or_key_says_what_to_do(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(voice.VoiceSetupError, match="Models and keys"):
        voice.make_transcriber(config.load())
    assert "paste a key" in voice.describe(config.load())


def test_auto_voice_uses_the_openrouter_key(monkeypatch):
    import json
    import sys
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test0000000000000000")
    seen = []

    def handler(r):
        body = json.loads(r.read())
        seen.append(body)
        if body["model"] == voice.OPENROUTER_VOICE[0]:
            return httpx.Response(404, text="no such model")        # retired: the next one answers
        return httpx.Response(200, json={"choices": [{"message": {"content": '"kholo chrome aur weather search karo"'}}]})

    cfg = config.load()
    assert voice.engine_for(cfg) == "openrouter" and "OpenRouter" in voice.describe(cfg)
    t = voice.make_transcriber(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = t.transcribe(b"\x00\x00" * 1600)
    assert out.text == "kholo chrome aur weather search karo"
    assert out.engine == "openrouter:" + voice.OPENROUTER_VOICE[1]
    content = seen[0]["messages"][0]["content"]
    assert content[0]["text"] == voice.TRANSCRIBE_PROMPT and content[1]["type"] == "input_audio"
    assert seen[0]["reasoning"]["effort"] == "none"


def test_gemini_key_transcribes_with_gemini(monkeypatch):
    import json
    import sys
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test-000000000000000000000")
    seen = []

    def handler(r):
        seen.append(r)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": "thinking about it", "thought": True}, {"text": "open settings"}]}}]})

    t = voice.make_transcriber(config.load(), client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert t.transcribe(b"\x00\x00" * 1600).text == "open settings"
    assert seen[0].headers["x-goog-api-key"].startswith("AIza") and "key=" not in str(seen[0].url)
    assert json.loads(seen[0].read())["contents"][0]["parts"][1]["inline_data"]["mime_type"] == "audio/wav"


@pytest.mark.parametrize("raw,clean", [('"open chrome"', "open chrome"), ("Transcript: open chrome", "open chrome"),
                                       ("“open chrome”", "open chrome"), ("it's fine", "it's fine")])
def test_clean_transcript(raw, clean):
    assert voice.clean_transcript(raw) == clean


def test_listening_text_fits_the_pill():
    assert voice.listening_text("") == "Listening…"
    s = voice.listening_text("open chrome and search for the weather in Paris tomorrow")
    assert s.startswith("Listening: open chrome") and s.endswith("…") and len(s) <= 40


def test_voice_defaults():
    v = config.load().voice
    assert (v["engine"], v["local_model"], v["compute_type"], v["device"], v["vad"]) == (
        "auto", "base", "int8", "cpu", "silero")


def test_trim_silence_keeps_speech_and_a_little_padding():
    from jester_core.voice import SAMPLE_RATE, trim_silence
    import array
    quiet = array.array("h", [20, -20] * (SAMPLE_RATE // 2)).tobytes()          # 1 s of room noise
    speech = array.array("h", [6000, -6000] * (SAMPLE_RATE // 4)).tobytes()     # 0.5 s of speech
    out = trim_silence(quiet + speech + quiet)
    secs = len(out) / 2 / SAMPLE_RATE
    assert 0.5 <= secs <= 1.1                                                   # speech + ~0.25 s each side
    assert trim_silence(quiet * 2) == b""
    assert trim_silence(b"") == b""


def test_openrouter_voice_starts_with_the_cheaper_non_reasoning_model():
    from jester_core.voice import OPENROUTER_VOICE
    assert OPENROUTER_VOICE[0] == "google/gemini-2.5-flash-lite"
