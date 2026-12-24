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
    with pytest.raises(RuntimeError, match="#install-with-python"):
        voice.make_transcriber(config.load(overrides={"voice": {"engine": "local"}}))


def test_auto_voice_without_local_or_key_says_what_to_do(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(voice.VoiceSetupError, match="Models and keys"):
        voice.make_transcriber(config.load())
    assert "add a key" in voice.describe(config.load())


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
    assert seen[0]["reasoning"] == {"enabled": False}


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
    import array

    from jester_core.voice import SAMPLE_RATE, trim_silence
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


def test_trim_silence_keeps_a_quiet_voice_and_drops_true_silence():
    import array

    from jester_core.voice import SAMPLE_RATE, trim_silence
    room = array.array("h", [15, -15] * (SAMPLE_RATE // 2)).tobytes()
    soft = array.array("h", [260, -260] * (SAMPLE_RATE // 4)).tobytes()      # a quiet laptop mic
    out = trim_silence(room + soft + room)
    assert 0.5 <= len(out) / 2 / SAMPLE_RATE <= 1.2
    # loud steady noise with speech barely above it: keep everything rather than lose the words
    fan = array.array("h", [400, -400] * (SAMPLE_RATE // 2)).tobytes()
    voice = array.array("h", [700, -700] * (SAMPLE_RATE // 4)).tobytes()
    assert len(trim_silence(fan + voice + fan)) == len(fan + voice + fan)
    assert trim_silence(array.array("h", [30, -30] * SAMPLE_RATE).tobytes()) == b""


def test_wake_word_variants():
    from jester_core.voice import strip_wake
    assert strip_wake("Hey Jester, open Chrome") == "open Chrome"
    assert strip_wake("okay jestor open my mail") == "open my mail"
    assert strip_wake("Chester. Play music.") == "Play music."
    assert strip_wake("open YouTube, Jester.") == "open YouTube"
    assert strip_wake("जेस्टर youtube kholo") == "youtube kholo"
    assert strip_wake("Jester") == "" and strip_wake("hey jester!") == ""
    assert strip_wake("the court jester was funny") is None
    assert strip_wake("open chrome") is None
    assert strip_wake("open chrome", "") == "open chrome"


def test_sleep_and_dismiss_phrases():
    from jester_core.voice import is_dismiss, is_sleep
    assert is_sleep("Stop listening.") and is_sleep("mic off") and is_sleep("sunna band karo")
    assert not is_sleep("stop the music")
    assert is_dismiss("Thanks!") and is_dismiss("okay thank you Jester") and is_dismiss("that's all")
    assert not is_dismiss("thanks, now open my email")


def test_empty_transcript_asks_the_next_model_once():
    import httpx
    from jester_core.voice import ChatAudioTranscriber
    seen = []

    def handler(req):
        import json as _j
        model = _j.loads(req.content)["model"]
        seen.append(model)
        text = "" if model == "a" else "open chrome"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    t = ChatAudioTranscriber("groq", ["a", "b", "c"], "https://x.test/v1", "k",
                             httpx.Client(transport=httpx.MockTransport(handler)))
    assert t.transcribe(b"\x00\x10" * 8000).text == "open chrome" and seen == ["a", "b"]
    seen.clear()
    t2 = ChatAudioTranscriber("groq", ["a"], "https://x.test/v1", "k",
                              httpx.Client(transport=httpx.MockTransport(handler)))
    assert t2.transcribe(b"\x00\x10" * 8000).text == "" and seen == ["a"]


def test_no_speech_answers_become_empty_and_the_prompt_does_not_prime_a_command():
    from jester_core.voice import TRANSCRIBE_PROMPT, clean_transcript
    for none in ("NONE", "none.", "(no speech)", "[silence]", "<none>", "No clear speech"):
        assert clean_transcript(none) == "", none
    assert clean_transcript("Jester, open Notepad") == "Jester, open Notepad"
    assert "NONE" in TRANSCRIBE_PROMPT
    assert "command" not in TRANSCRIBE_PROMPT.lower()   # "a command for Jester" made models invent one from noise


def test_made_up_transcripts_and_halts():
    from jester_core.voice import is_halt, suspicious
    assert suspicious("Thank you for watching.", 3.0)
    assert suspicious("set an alarm set an alarm set an alarm set an alarm", 2.0)
    assert suspicious(" ".join(["word"] * 30), 2.0)       # 30 words in 2 s: nobody talks that fast
    assert not suspicious("Jester open Notepad and type hello world", 2.5)
    assert is_halt("Jester stop") and is_halt("no no wait") and is_halt("रुको")
    assert not is_halt("open notepad") and not is_halt("stop the video and open my email please")


def test_wake_word_after_other_sound_counts():
    from jester_core.voice import strip_wake
    assert strip_wake("la la la. Hey Jester, pause the video") == "pause the video"
    assert strip_wake("so what are we having for dinner") is None
    assert strip_wake("open chrome, Jester") == "open chrome"
