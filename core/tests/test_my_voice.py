"""Prefer my voice: what is kept, what counts as yours, and that deleting leaves nothing."""
from __future__ import annotations

import json
import os

import pytest

from jester_core import my_voice, vault, wake
from jester_core.paths import data_dir

ME, OTHER = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]


@pytest.fixture(autouse=True)
def small_crowd(monkeypatch):
    monkeypatch.setattr(my_voice, "_crowd", lambda: [[0.1, 0.9, 0.4], [0.2, 0.1, 1.0], [0.0, 0.5, 0.8], [0.3, 0.8, 0.5]])


class Voices:
    """The engine, told whose voice each sound is."""

    def __init__(self, *said: tuple) -> None:
        self.said, self.closed = list(said), False

    def of(self, pcm):
        return self.said.pop(0)

    def close(self):
        self.closed = True


def test_five_good_sentences_are_learned_and_only_numbers_are_kept():
    v = Voices((ME, 300), (None, 0), ([0.9, 0.1, 0], 90), (OTHER, 300), *[([0.9, 0.2, 0.1], 300)] * 4)
    learn = my_voice.Learn(v)
    assert [bool(learn.add(b"sound")) for _ in range(4)] == [False, True, True, True]      # nothing, too short, someone else
    assert my_voice.saved() is None and not learn.done
    for _ in range(4):
        assert learn.add(b"sound") == ""
    assert learn.done and my_voice.saved() is None
    learn.finish()
    doc = json.loads((data_dir() / my_voice.FILE).read_text())
    assert set(doc) == {"version", "sentences", "made", "vector"} and doc["sentences"] == 5 and len(doc["vector"]) == 3
    assert my_voice.FILE in vault.FILES                          # encrypted with the rest


def test_yours_someone_elses_and_not_to_tell():
    me = my_voice.MyVoice(ME, Voices(([0.8, 0.3, 0], 200), (OTHER, 200), (OTHER, 60), (None, 0), ([1.0], 200)))
    assert [me.is_mine(b"") for _ in range(5)] == [True, False, None, None, None]
    me.close()
    assert me.voices.closed


def test_the_crowd_is_whole_and_tells_its_own_voices_apart(monkeypatch):
    monkeypatch.undo()
    crowd = my_voice._crowd()
    assert len(crowd) == 80 and all(len(v) == 128 and my_voice._length(v) == pytest.approx(1) for v in crowd)
    pairs = [(a, b) for i, a in enumerate(crowd[:12]) for b in crowd[i + 1:12]]
    assert all(my_voice.closer(a, a) > my_voice.limit(900) for a in crowd[:12])
    passed = sum(my_voice.closer(a, b) >= my_voice.limit(900) for a, b in pairs)
    assert passed <= sum(my_voice.alike(a, b) >= my_voice.ALIKE for a, b in pairs) / 2      # half of what one fixed limit lets through
    assert my_voice.limit(100) == 1.0 < my_voice.limit(200) < my_voice.limit(900) == 1.6


def test_without_a_learned_voice_it_says_so():
    with pytest.raises(wake.WakeUnavailable, match="know your voice"):
        my_voice.MyVoice(voices=Voices())


@pytest.mark.parametrize("text", ["", "[]", '{"vector": "x"}', '{"vector": [1, "a"]}', '{"vector": []}'])
def test_a_broken_file_counts_as_not_learned(text):
    data_dir().mkdir(parents=True, exist_ok=True)
    (data_dir() / my_voice.FILE).write_text(text)
    assert my_voice.saved() is None


def test_delete_leaves_nothing_behind():
    my_voice.save([ME, ME])
    d = data_dir()
    (d / "my-voice.json.enc").write_bytes(b"x")
    (d / "my-voice.json.enc.locked-20260101-000000").write_bytes(b"x")
    (d / "voice-model").mkdir()
    (d / "voice-model" / "mean.vec").write_text("x")
    (d / "memory.json").write_text("{}")
    my_voice.delete()
    assert [p.name for p in d.iterdir()] == ["memory.json"] and my_voice.saved() is None
    my_voice.delete()                                            # twice is fine


def test_what_has_to_be_fetched(monkeypatch):
    have, got = set(), []
    monkeypatch.setattr(wake, "lib_path", lambda: "lib")
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "d" if lang in have else None)
    monkeypatch.setattr(wake, "fetch_model", lambda p, lang: (got.append(lang), have.add(lang)))
    assert my_voice.megabytes() == 55 and my_voice.problem()
    have.add("en")
    assert my_voice.megabytes() == 14
    my_voice.fetch()
    assert got == ["voice"] and my_voice.problem() == ""


@pytest.mark.skipif(not os.environ.get("JESTER_TEST_WAKE_MODEL") or wake.lib_path() is None or
                    wake.model_dir("voice") is None and not os.environ.get("JESTER_TEST_VOICE_MODEL"),
                    reason="needs vosk, JESTER_TEST_WAKE_MODEL and JESTER_TEST_VOICE_MODEL (the unpacked files)")
def test_the_real_engine_gives_numbers_for_speech_and_none_for_silence():
    import shutil
    import wave
    from pathlib import Path
    shutil.copytree(os.environ["JESTER_TEST_WAKE_MODEL"], data_dir() / "wake-model")
    shutil.copytree(os.environ["JESTER_TEST_VOICE_MODEL"], data_dir() / "voice-model")
    v = my_voice.Voices()
    with wave.open(str(Path(__file__).parents[2] / "desktop" / "tests" / "data" / "wake.wav")) as w:
        pcm = w.readframes(w.getnframes())
    vec, frames = v.of(pcm * 3)
    assert len(vec) == 128 and frames > 20 and my_voice.alike(vec, vec) == pytest.approx(1)
    assert v.of(b"\0\0" * 32000) == (None, 0)
    v.close()
    assert v.of(pcm) == (None, 0)
