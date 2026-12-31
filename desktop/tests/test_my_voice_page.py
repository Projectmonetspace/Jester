"""Prefer my voice on the computer: teaching it, switching it, deleting it, and what hands-free does with another voice."""
from __future__ import annotations

import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt

from jester_core import my_voice, paths, wake
from jester_core.config import load
from jester_core.wake import Heard
from jester_desktop import app as appmod
from jester_desktop.listen import HandsFree
from jester_desktop.my_voice_window import LearnVoice
from test_audio_requests import net  # noqa: F401 - counts every web request
from test_hands_free_privacy import Cloud, Ears, run  # noqa: F401
from test_listen import _blocks, _FakeMic, _sentence_blocks
from test_voice_page import cloud, saved, wait, window  # noqa: F401

ME, OTHER = [1.0, 0.0], [0.0, 1.0]


class Voices:
    def __init__(self, *said):
        self.said, self.closed = list(said), 0

    def of(self, pcm):
        return self.said.pop(0) if self.said else (ME, 300)

    def close(self):
        self.closed += 1


class Judge:
    """MyVoice, told whose sentence each is."""

    def __init__(self, *mine):
        self.todo, self.closed = list(mine), 0

    def is_mine(self, pcm):
        got = self.todo.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    def close(self):
        self.closed += 1


# ---------------------------------------------------------------- hands-free


@pytest.fixture
def listen(monkeypatch):
    made = []

    def go(judge, *, clouds=("OpenRouter",), ears=(), text="Jester, open my email", sentences=1, busy=False, on=True):
        monkeypatch.setattr("jester_desktop.listen.clouds", lambda cfg: list(clouds))
        cfg = load(None)
        cfg.voice = {**cfg.voice, "mine": on, "early": True}
        ev, sound = [], Cloud(text)
        hf = HandsFree(cfg, on_command=lambda t: ev.append(("command", str(t))), on_ignored=lambda t: ev.append(("ignored", t)),
                       on_other=lambda: ev.append(("other", "")), on_error=lambda m: ev.append(("error", m)), on_early=lambda s: None, on_words=lambda t: None,
                       on_wake=lambda: ev.append(("wake", "")), busy=lambda: busy, mine=judge if callable(judge) else lambda: judge,
                       mic=_FakeMic(_blocks(0.3, 0) + sum((_sentence_blocks() for _ in range(sentences)), [])),
                       transcriber=sound, ears=Ears(*ears))
        hf.ev, hf.sound = ev, sound
        made.append(hf)
        assert hf.start()
        return hf
    yield go
    for hf in made:
        hf.stop()


def until(done):
    for _ in range(500):
        if done():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


WAKE = Heard("wake", 0.0, True)


def test_another_voice_is_left_out_and_nothing_is_sent(listen):
    judge = Judge(False, True)
    hf = listen(judge, ears=(WAKE, WAKE), sentences=2)
    until(lambda: any(k == "command" for k, _ in hf.ev))
    assert hf.ev == [("ignored", ""), ("other", ""), ("command", "open my email")] and len(hf.sound.sent) == 1
    hf.stop()
    until(lambda: judge.closed == 1)


def test_a_sentence_too_short_to_judge_is_taken(listen):
    hf = listen(Judge(None), ears=(WAKE,))
    until(lambda: hf.ev)
    assert hf.ev == [("command", "open my email")]


def test_stop_works_for_everyone(listen):
    hf = listen(Judge(), ears=(Heard("stop"),), busy=True)       # the voice isn't even looked at
    until(lambda: hf.ev)
    assert hf.ev == [("command", "stop")] and hf.sound.sent == []


@pytest.mark.parametrize("text, busy, want", [
    ("Jester, open my email", False, [("ignored", ""), ("other", "")]),
    ("Jester, stop", True, [("command", "stop")]),
    ("ruko", True, [("command", "stop")]),
    ("we had pasta", False, [("ignored", "we had pasta")]),          # not for Jester at all: no notice
])
def test_with_a_speech_model_on_this_computer_the_text_still_finds_a_stop(listen, text, busy, want):
    hf = listen(Judge(False), clouds=(), text=text, busy=busy)
    until(lambda: hf.ev)
    time.sleep(0.05)
    assert hf.ev == want


def test_when_it_cannot_start_or_breaks_jester_listens_as_before_and_says_so(listen):
    def broken():
        raise wake.WakeUnavailable("no files")
    hf = listen(broken, ears=(WAKE,))
    until(lambda: len(hf.ev) == 2)
    assert hf.ev[0][0] == "error" and "off for now: no files" in hf.ev[0][1] and hf.ev[1][0] == "command"
    hf = listen(Judge(RuntimeError("x")), ears=(WAKE,))
    until(lambda: hf.ev)
    assert hf.ev[0][0] == "command"


def test_no_app_opens_before_the_voice_is_known(listen):
    assert listen(Judge(), sentences=0).early.on_app is None
    assert listen(None, on=False, sentences=0).early.on_app is not None and listen(None, on=False, sentences=0)._mine is None


# ---------------------------------------------------------------- teaching and deleting

def _mic(n: int):
    return _FakeMic(_blocks(0.3, 0) + sum((_sentence_blocks() for _ in range(n)), []) + _blocks(1.0, 0))


def test_teaching_counts_good_sentences_and_sends_nothing(net):  # noqa: F811
    qapp = appmod.ensure_qapp()
    v = Voices((ME, 300), (ME, 20), (OTHER, 300))
    w = LearnVoice(mic=_mic(7), make=lambda: v)
    w.show()
    notes = []
    w._said.connect(notes.append, Qt.ConnectionType.DirectConnection)     # the window may close before it has shown them all
    w.begin()
    wait(qapp, lambda: w.result() == w.DialogCode.Accepted)
    assert [n[:10] for n in notes] == ["Listening.", "", "That was t", "That sound", "", "", "", ""]
    assert my_voice.saved() == [1.0, 0.0] and v.closed == 1 and net.requests == []


def test_cancelling_keeps_nothing():
    qapp = appmod.ensure_qapp()
    w = LearnVoice(mic=_mic(2), make=Voices)
    w.show()
    w.begin()
    wait(qapp, lambda: "3 of 5" in w.step.text())
    w.shut.click()
    assert my_voice.saved() is None and w._thread is None


def test_the_voice_page_fetches_teaches_switches_and_deletes(window, cloud, monkeypatch):  # noqa: F811
    files, got, mic = {"en": True}, [], []
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "d" if files.get(lang) else None)
    monkeypatch.setattr(wake, "fetch_model", lambda p=None, lang="en": (got.append(lang), files.update({lang: True})))

    class Taught(LearnVoice):
        def __init__(self, **kw):
            super().__init__(mic=_mic(5), make=Voices, **kw)
    monkeypatch.setattr("jester_desktop.my_voice_window.LearnVoice", Taught)
    w = window()
    w.voice.on_mic = mic.append
    w.show_page(2)
    p = w.voice
    assert "14 MB" in p.mine_get.text() and p.mine_del.isHidden() and "not a lock" in p.mine_note.text() and got == []
    p.mine_get.click()
    wait(appmod.ensure_qapp(), lambda: saved().get("mine") is True)
    assert got == ["voice"] and mic == [True, False] and my_voice.saved()
    assert p.mine_get.text() == "Turn it off" and not p.mine_again.isHidden() and "prefers your voice" in w.status.text()
    p.mine_get.click()
    assert saved()["mine"] is False and my_voice.saved()
    p.mine_get.click()
    p.mine_del.click()
    assert saved()["mine"] is False and my_voice.saved() is None and p.mine_del.isHidden()
    assert not (paths.data_dir() / my_voice.FILE).exists() and "deleted" in w.status.text()
