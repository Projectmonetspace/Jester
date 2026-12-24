"""Setup → Voice → "Test my voice" and "I also speak Hindi"."""
from __future__ import annotations

import time

import pytest

pytest.importorskip("PySide6")

from jester_core import paths, wake
from jester_core.wake import Heard
from jester_desktop import app as appmod
from jester_desktop.voice_test import STOPS, Count, VoiceTest
from test_audio_requests import net  # noqa: F401 - counts every web request
from test_hands_free_privacy import Ears
from test_listen import _blocks, _FakeMic, _sentence_blocks
from test_voice_page import app, cloud, saved, wait, window  # noqa: F401


def test_the_count_goes_through_every_word_five_times():
    c = Count("jester")
    assert [w.say for w in c.words] == ["Jester", "Stop", "Wait", "Cancel", "Ruko", "Ruk jao", "Bas", "Band karo"]
    assert [w.kind for w in c.words] == ["wake"] + ["stop"] * 7
    for kind in ("wake", "", "wake", "stop", "wake"):
        assert c.now.say == "Jester"
        c.add(kind)
    assert c.words[0].text() == "3 of 5" and c.now.say == "Stop"
    c.skip()
    assert c.now.say == "Wait" and c.words[1].text() == "–"
    for _ in range(5 * len(STOPS)):
        c.add("stop")
    assert c.now is None and not c.add("stop") and c.summary() == "Heard 33 of 35."


class Closing(Ears):
    closed = 0

    def close(self):
        self.closed += 1


def files() -> set[str]:
    return {str(p) for root in {paths.config_dir(), paths.data_dir()} for p in root.rglob("*")
            if not p.name.startswith("model-catalogue")}       # the public model list: an earlier test's window may still be fetching it


def test_it_counts_what_was_heard_and_nothing_is_sent_or_saved(net, monkeypatch):  # noqa: F811
    qapp = appmod.ensure_qapp()
    ears = Closing(*[Heard("wake", 0.0, True)] * 4, Heard(""), *[Heard("stop")] * 5)
    mic = _FakeMic(_blocks(0.3, 0) + sum((_sentence_blocks() for _ in range(6)), [])
                   + (_blocks(0.2, 4000) + _blocks(1.0, 0)) * 4)                      # four quick stops
    made, before, opened = [], files(), []
    real = open
    monkeypatch.setattr("builtins.open", lambda f, mode="r", *a, **kw: (
        opened.append(f) if set(mode) & set("wax+") else None, real(f, mode, *a, **kw))[1])
    t = VoiceTest("jester", hindi=True, mic=mic, make_ears=lambda *a, **kw: made.append((a, kw)) or ears)
    t.show()
    t.begin()
    wait(qapp, lambda: t.count.at == 2)
    assert made == [(("jester",), {"hindi": True})]
    assert [t.rows[i].text() for i in range(3)] == ["4 of 5", "5 of 5", "–  ←"] and "Wait" in t.ask.text()
    t.missed.click()                                 # you said it and nothing happened: that counts too
    assert t.count.words[2].text() == "0 of 1"
    t.skip.click()
    assert "Cancel" in t.ask.text()
    t.close()
    assert ears.closed == 1 and mic.stopped == 1 and t._thread is None
    assert net.requests == [] and files() == before and opened == []


def test_a_missing_microphone_or_file_is_said_in_words(net):  # noqa: F811
    def broken(*a, **kw):
        raise wake.WakeUnavailable("The files were changed.")
    qapp = appmod.ensure_qapp()
    t = VoiceTest("jester", mic=_FakeMic([]), make_ears=broken)
    t.begin()
    wait(qapp, lambda: "changed" in t.note.text())
    assert not t.missed.isEnabled() and t.again.isEnabled()
    t.close()


def test_hands_free_and_the_talk_key_are_off_during_the_test(app, monkeypatch):  # noqa: F811
    started = []
    monkeypatch.setattr(app, "hands_free_wanted", lambda: True)
    monkeypatch.setattr(app.ptt, "start", lambda: started.append("talk") or True)
    app.handsfree.start = lambda: started.append("free") or True
    app._lend_mic(True)
    assert not app.handsfree.active
    app._talk_key(True)
    app._mic_button(True)
    assert not app.start_hands_free() and started == []
    app._lend_mic(False)
    assert started == ["free"]


def test_the_page_opens_the_test_and_gives_the_microphone_back(window, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(VoiceTest, "begin", lambda self: seen.append((self.wake_word, self.hindi)))
    monkeypatch.setattr(VoiceTest, "exec", lambda self: seen.append("open"))
    w = window()
    w.show_page(2)
    monkeypatch.setattr(w.voice, "on_mic", seen.append)
    assert w.voice.test.isEnabled() and "Nothing is sent or saved" in w.voice.test_note.text()
    w.voice.test.click()
    assert seen == [True, ("jester", False), "open", False]


def test_i_also_speak_hindi_fetches_its_files_once(window, monkeypatch):  # noqa: F811
    have, got = {"en": True, "hi": False}, []
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "model" if have.get(lang) else None)

    def fetch(progress=None, *, lang="en", **kw):
        got.append(lang)
        if len(got) == 1:
            raise wake.WakeUnavailable("The download stopped.")
        have[lang] = True
    monkeypatch.setattr(wake, "fetch_model", fetch)
    qapp = appmod.ensure_qapp()
    w = window()
    w.show_page(2)
    p = w.voice
    assert not p.hindi_yes.isChecked() and "44 MB" in p.hindi_yes.text()
    p.hindi_yes.click()
    wait(qapp, lambda: not p._busy)
    assert not p.hindi_yes.isChecked() and "hindi" not in saved() and "stopped" in w.status.text()
    p.hindi_yes.click()
    wait(qapp, lambda: not p._busy)
    assert saved()["hindi"] is True and p.hindi_yes.isChecked() and "MB" not in p.hindi_yes.text()
    p.hindi_no.click()
    assert saved()["hindi"] is False
    p.hindi_yes.click()
    assert got == ["hi", "hi"] and saved()["hindi"] is True
    assert "hands_free" not in saved()                      # its own choice


def test_hands_free_uses_the_hindi_files_when_they_are_there(monkeypatch):
    from jester_core.config import load
    from jester_desktop import listen
    monkeypatch.setattr(listen, "clouds", lambda cfg: ["OpenRouter"])
    asked, said = [], []

    def ears(word, hindi=False, stops=()):
        asked.append(hindi)
        if hindi and len(asked) == 1:
            raise wake.WakeUnavailable("its files are missing")
        return Ears()
    monkeypatch.setattr(listen, "LocalEars", ears)
    cfg = load(None)
    cfg.voice = {**cfg.voice, "hindi": True}
    for want in ([True, False], [True, False, True]):           # without them: English still works, and it says so
        hf = listen.HandsFree(cfg, on_command=said.append, on_error=said.append, mic=_FakeMic([]))
        assert hf.start() and asked == want
        hf.stop()
        time.sleep(0.02)
    assert len(said) == 1 and "Hindi stop words are off" in said[0]
