"""Hands-free privacy: no audio leaves the computer before the wake word, "stop" is heard here, and Jester says
who gets what you say while it can go to a service."""
from __future__ import annotations

import os
import queue
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from jester_core import voice, wake
from jester_core.config import load
from jester_core.wake import Heard
from test_listen import _blocks, _FakeMic, _sentence_blocks


class Ears:
    """The on-device detector, told what each sentence is."""

    def __init__(self, *heard: Heard) -> None:
        self.todo = list(heard)
        self.got: list[int] = []

    def hear(self, pcm: bytes) -> Heard:
        self.got.append(len(pcm))
        h = self.todo.pop(0) if self.todo else Heard("")
        if isinstance(h, Exception):
            raise h
        return h


class Cloud:
    """The online speech model: every byte that would leave the computer lands in `sent`."""

    def __init__(self, text: str = "") -> None:
        self.text, self.sent, self.warmed = text, [], 0

    def transcribe(self, pcm: bytes, partial=None):
        self.sent.append(pcm)
        return SimpleNamespace(text=self.text)

    def warm(self) -> None:
        self.warmed += 1


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr("jester_desktop.listen.clouds", lambda cfg: ["OpenRouter"])
    made = []

    def go(ears: Ears, cloud: Cloud, sentences: int = 1, *, engaged=False, busy=False, wake_word="jester", mic=None):
        from jester_desktop.listen import HandsFree
        cfg = load(None)
        cfg.voice = {**cfg.voice, "wake_word": wake_word}
        ev: queue.Queue = queue.Queue()
        blocks = _blocks(0.3, 0) + sum((_sentence_blocks() for _ in range(sentences)), [])
        hf = HandsFree(cfg, on_command=lambda t: ev.put(("command", t)), on_ignored=lambda t: ev.put(("ignored", t)),
                       on_wake=lambda: ev.put(("wake", "")), on_error=lambda m: ev.put(("error", m)),
                       on_sending=lambda: ev.put(("sending", "")),
                       engaged=lambda: engaged, busy=busy if callable(busy) else lambda: busy, mic=mic or _FakeMic(blocks), transcriber=cloud, ears=ears)
        made.append(hf)
        hf.events = ev
        assert hf.start()
        return hf
    yield go
    for hf in made:
        hf.stop()


def test_nothing_is_sent_before_the_wake_word(run):
    cloud, ears = Cloud("we are having pasta"), Ears()
    hf = run(ears, cloud, sentences=3)
    for _ in range(3):
        assert hf.events.get(timeout=5) == ("ignored", "")
    time.sleep(0.1)
    assert len(ears.got) == 3 and cloud.sent == []
    assert cloud.warmed == 0                       # not even a connection
    assert hf.sending_to() == []


def test_the_sentence_with_the_wake_word_is_sent_and_a_follow_up_needs_none(run):
    cloud, ears = Cloud("Jester, open my email"), Ears(Heard("wake", 0.0, True))
    hf = run(ears, cloud, sentences=2)
    assert hf.events.get(timeout=5) == ("sending", "")
    assert hf.events.get(timeout=5) == ("command", "open my email")
    assert hf.sending_to() == ["OpenRouter"]       # the pill and the tray say so for as long as this lasts
    assert hf.events.get(timeout=5)[0] == "command"
    assert len(cloud.sent) == 2
    hf.close_window()
    assert hf.sending_to() == []


def test_talk_before_the_wake_word_stays_here(run):
    cloud = Cloud("Hey Jester, open my email")
    hf = run(Ears(Heard("wake", 0.5, True)), cloud)
    assert hf.events.get(timeout=5)[0] == "sending"
    assert hf.events.get(timeout=5) == ("command", "open my email")
    assert len(cloud.sent[0]) < hf.ears.got[0] and hf.ears.got[0] - len(cloud.sent[0]) == int(0.5 * 16000) * 2


def test_a_false_alarm_is_not_a_task_and_closes_the_window_again(run):
    cloud = Cloud("he said yes to her offer")
    hf = run(Ears(Heard("wake", 0.0, True)), cloud, sentences=2)
    assert hf.events.get(timeout=5)[0] == "sending"
    assert hf.events.get(timeout=5) == ("ignored", "he said yes to her offer")
    assert hf.events.get(timeout=5) == ("ignored", "")
    time.sleep(0.1)
    assert len(cloud.sent) == 1 and hf.sending_to() == []


@pytest.mark.parametrize("engaged", [False, True])
def test_stop_is_heard_here_without_the_wake_word(run, engaged):
    cloud = Cloud("stop")
    hf = run(Ears(Heard("stop")), cloud, busy=True, engaged=engaged)
    assert hf.events.get(timeout=5) == ("command", "stop")
    time.sleep(0.05)
    assert cloud.sent == []


@pytest.mark.parametrize("heard", ["stop", "wake", ""])
def test_a_quick_stop_is_heard_and_never_sent(run, heard):
    """Too short to be a sentence (a click, a cough, a sharp "Stop!"): only this computer listens to it."""
    cloud, ears = Cloud("stop"), Ears(Heard(heard, 0.0, heard == "wake"))
    mic = _FakeMic(_blocks(0.3, 0) + _blocks(0.2, 4000) + _blocks(1.0, 0))
    hf = run(ears, cloud, busy=True, engaged=True, mic=mic)
    assert hf.events.get(timeout=5) == (("command", "stop") if heard == "stop" else ("ignored", ""))
    time.sleep(0.05)
    assert len(ears.got) == 1 and cloud.sent == []


def test_stop_with_nothing_running_is_not_for_jester(run):
    cloud = Cloud("stop")
    hf = run(Ears(Heard("stop")), cloud)
    assert hf.events.get(timeout=5) == ("ignored", "") and cloud.sent == []


def test_a_name_the_speech_model_spells_its_own_way_still_works(run):
    hf = run(Ears(Heard("wake", 0.0, True)), Cloud("Jessta, open Chrome"))
    assert hf.events.get(timeout=5)[0] == "sending"
    assert hf.events.get(timeout=5) == ("command", "open Chrome")


def test_if_the_detector_fails_nothing_is_sent(run):
    cloud = Cloud("anything")
    hf = run(Ears(RuntimeError("boom")), cloud)    # type: ignore[arg-type]
    assert hf.events.get(timeout=5) == ("ignored", "") and cloud.sent == []


def test_an_empty_wake_word_does_not_send_every_sentence(run):
    cloud = Cloud("anything")
    hf = run(Ears(), cloud, wake_word="")
    assert hf.events.get(timeout=5) == ("ignored", "") and cloud.sent == [] and hf.wake_word == "jester"


def test_a_sentence_begun_before_the_window_opened_needs_the_wake_word(run):
    """The TV is talking when you type or press the talk key: what began before that isn't sent."""
    talk = _blocks(0.6, 40) + _blocks(0.9, 4000)
    mic = _FakeMic(talk)
    cloud = Cloud("tv")
    hf = run(Ears(), cloud, mic=mic)
    for _ in range(200):
        if hf.segmenter.speaking and mic.q.empty():
            break
        time.sleep(0.01)
    hf.open_window(20)
    for b in _blocks(1.0, 40):
        mic.q.put(b)
    assert hf.events.get(timeout=5) == ("ignored", "") and cloud.sent == []


def test_without_the_detector_hands_free_does_not_start(monkeypatch):
    """No silent fall-back to sending everything."""
    from jester_desktop.listen import HandsFree
    monkeypatch.setattr("jester_desktop.listen.clouds", lambda cfg: ["Groq"])
    monkeypatch.setattr(wake, "lib_path", lambda: None)
    said: list[str] = []
    mic = _FakeMic([])
    hf = HandsFree(load(None), on_command=said.append, on_error=said.append, mic=mic, transcriber=Cloud())
    assert not hf.start() and not hf.active and mic.started == 0
    assert "pip install 'jester[handsfree]'" in said[0]


def test_a_speech_model_on_this_computer_needs_no_detector(monkeypatch):
    from jester_desktop.listen import HandsFree
    monkeypatch.setattr("jester_desktop.listen.clouds", lambda cfg: [])
    got: queue.Queue = queue.Queue()
    hf = HandsFree(load(None), on_command=got.put, mic=_FakeMic(_blocks(0.3, 0) + _sentence_blocks()),
                   transcriber=Cloud("Jester, open my email"))
    assert hf.start()
    assert got.get(timeout=5) == "open my email" and hf.sending_to() == []
    hf.stop()


def test_clouds_names_every_service_that_can_get_the_audio(monkeypatch):
    have = {"OPENROUTER_API_KEY": "k", "GROQ_API_KEY": "k"}
    monkeypatch.setattr(voice, "get_secret", lambda n: have.get(n or ""))
    monkeypatch.setattr(voice, "local_available", lambda: False)
    cfg = load(None)
    cfg.roles.pop("stt", None)
    assert voice.clouds(cfg) == ["OpenRouter"]
    cfg.roles["stt"] = ["openrouter:openai/whisper-large-v3-turbo", "groq:whisper-large-v3-turbo", "gemini:@free-flash"]
    assert voice.clouds(cfg) == ["OpenRouter", "Groq"]             # no Gemini key: it can't get anything
    monkeypatch.setattr(voice, "local_available", lambda: True)
    cfg.roles["stt"] = ["local:base", "groq:whisper-large-v3-turbo"]
    assert voice.clouds(cfg) == ["Groq"]                            # the fallback counts: audio can go there
    cfg.roles["stt"] = ["local:base"]
    assert voice.clouds(cfg) == []
    have.clear()
    cfg.roles.pop("stt")
    monkeypatch.setattr(voice, "local_available", lambda: False)
    assert voice.clouds(cfg) == []


@pytest.mark.skipif(not os.environ.get("JESTER_TEST_WAKE_MODEL") or wake.lib_path() is None,
                    reason="needs vosk and JESTER_TEST_WAKE_MODEL (a folder made by packaging/fetch_wake_model.py)")
def test_the_whole_way_with_the_real_engine(run, monkeypatch):
    """Recorded speech in at the microphone; what would leave the computer comes out."""
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": Path(os.environ["JESTER_TEST_WAKE_MODEL"]))

    def said(name: str) -> list[bytes]:
        with wave.open(str(Path(__file__).parent / "data" / f"{name}.wav")) as w:
            pcm = w.readframes(w.getnframes())
        return [pcm[i:i + 960] for i in range(0, len(pcm) - 959, 960)] + [b"\0" * 960] * 50
    mic, cloud = _FakeMic(_blocks(0.3, 0) + said("talk") + said("stop")), Cloud("Hey Jester, turn on dark mode.")
    busy = [False]
    hf = run(wake.LocalEars(), cloud, mic=mic, busy=lambda: busy[0])
    assert [hf.events.get(timeout=10) for _ in range(2)] == [("ignored", "")] * 2
    assert cloud.sent == []                                    # talk, and a "stop" with nothing to stop
    busy[0] = True
    for b in said("stop"):
        mic.q.put(b)
    assert hf.events.get(timeout=10) == ("command", "stop") and cloud.sent == []      # a sharp one, under 0.3 s
    busy[0] = False
    for b in said("wake"):
        mic.q.put(b)
    assert hf.events.get(timeout=10)[0] == "sending"
    assert hf.events.get(timeout=10) == ("command", "turn on dark mode.")
    assert len(cloud.sent) == 1
