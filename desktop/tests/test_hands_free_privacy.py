"""Hands-free privacy: no audio leaves the computer before the wake word, "stop" is heard here, and Jester says
who gets what you say while it can go to a service."""
from __future__ import annotations

import os
import shutil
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

    def go(ears: Ears, cloud: Cloud, sentences: int = 1, *, engaged=False, busy=False, wake_word="jester", mic=None, shortcuts=(), orders=()):
        from jester_desktop.listen import HandsFree
        cfg = load(None)
        cfg.voice = {**cfg.voice, "wake_word": wake_word}
        ev: queue.Queue = queue.Queue()
        blocks = _blocks(0.3, 0) + sum((_sentence_blocks() for _ in range(sentences)), [])
        hf = HandsFree(cfg, shortcuts=shortcuts, orders=orders, on_command=lambda t: ev.put(("command", t)), on_ignored=lambda t: ev.put(("ignored", t)),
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
    assert "#install-with-python" in said[0]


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
    assert voice.clouds(cfg) == ["OpenRouter"]                     # no Gemini key: it can't get anything. Groq only once you said so:
    cfg.safety["other_company"] = "always"
    assert voice.clouds(cfg) == ["OpenRouter", "Groq"]
    cfg.safety["other_company"] = "ask"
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
@pytest.mark.parametrize("with_shortcuts", [False, True])
def test_the_whole_way_with_the_real_engine(run, with_shortcuts):
    """Recorded speech in at the microphone; what would leave the computer comes out."""
    # Exercise the real integrity check on a private copy in the isolated test home.
    shutil.copytree(os.environ["JESTER_TEST_WAKE_MODEL"], wake.data_dir() / "wake-model")

    def said(name: str) -> list[bytes]:
        with wave.open(str(Path(__file__).parent / "data" / f"{name}.wav")) as w:
            pcm = w.readframes(w.getnframes())
        return [pcm[i:i + 960] for i in range(0, len(pcm) - 959, 960)] + [b"\0" * 960] * 50
    mic, cloud = _FakeMic(_blocks(0.3, 0) + said("talk") + said("stop")), Cloud("Hey Jester, turn on dark mode.")
    busy = [False]
    from jester_desktop.window_commands import SPOKEN
    shortcuts = SPOKEN if with_shortcuts else ()
    hf = run(wake.LocalEars(shortcuts=shortcuts), cloud, mic=mic, busy=lambda: busy[0], shortcuts=shortcuts)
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


class Early(Ears):
    """Also asked while you are still speaking: `named` says what it answers, look by look."""

    def __init__(self, *named: bool, heard: Heard) -> None:
        super().__init__(heard)
        self.named, self.looks = list(named), []

    def spot(self, pcm: bytes) -> bool:
        self.looks.append(len(pcm))
        return self.named.pop(0)


def _long_blocks(seconds: float):
    return _blocks(0.3, 0) + _sentence_blocks(seconds)


def test_it_shows_that_it_heard_you_while_you_still_speak(run):
    cloud, ears = Cloud("Jester, open the calculator"), Early(False, True, heard=Heard("wake", 0.0, True))
    order = []
    mic = _FakeMic([])
    hf = run(ears, cloud, mic=mic)
    hf.on_called = lambda: order.append(("called", hf.segmenter.speaking, len(cloud.sent), hf.sending_to()))
    for b in _long_blocks(3.0):
        mic.q.put(b)
    seen = [hf.events.get(timeout=5) for _ in range(2)]
    assert seen == [("sending", ""), ("command", "open the calculator")]
    assert order == [("called", True, 0, [])]              # you are still speaking, and nothing has been sent
    assert len(ears.looks) == 2 and ears.looks[1] > ears.looks[0]
    end = time.monotonic() + 3                             # it is made on a thread of its own
    while not cloud.warmed and time.monotonic() < end:
        time.sleep(0.01)
    assert cloud.warmed == 1                               # the connection is made then, not after the sentence


def test_an_early_look_never_sends_anything(run):
    """It thought it heard "Jester", the whole sentence says no: that sentence stays here."""
    cloud, ears = Cloud("we are having pasta"), Early(True, heard=Heard(""))
    mic = _FakeMic([])
    hf = run(ears, cloud, mic=mic)
    for b in _long_blocks(3.0):
        mic.q.put(b)
    assert hf.events.get(timeout=5) == ("ignored", "")
    time.sleep(0.05)
    assert cloud.sent == [] and hf.sending_to() == [] and len(ears.looks) == 1


def test_it_looks_three_times_at_most_and_a_broken_look_does_no_harm(run):
    for named, looks in (((False, False, False, False), 3), ((), 1)):      # (): spot raises IndexError
        cloud, ears = Cloud("Jester, open it"), Early(*named, heard=Heard("wake", 0.0, True))
        mic = _FakeMic([])
        hf = run(ears, cloud, mic=mic)
        for b in _long_blocks(2.6):
            mic.q.put(b)
        assert hf.events.get(timeout=5)[0] == "sending" and hf.events.get(timeout=5) == ("command", "open it")
        assert len(ears.looks) == looks


class Over(Ears):
    """While Jester speaks: the wake word begins `at` seconds into the piece it is given, from the third look on."""

    def __init__(self, at: float | None, *heard: Heard) -> None:
        super().__init__(*heard)
        self.at, self.looks = at, []

    def spot(self, pcm: bytes) -> bool:
        return len(self.looks) >= 3

    def within(self, pcm: bytes) -> float | None:
        self.looks.append(len(pcm) / 32000)
        return self.at if len(self.looks) >= 3 else None


@pytest.mark.parametrize("says", ["Your alarm is set for seven thirty.", "Say Jester, and what you want."])
def test_its_name_ends_its_voice_and_only_what_follows_is_your_sentence(run, says):
    cloud, ears = Cloud("Jester, open YouTube"), Over(0.5, Heard("wake", 0.0, True) if "Jester" in says else Heard(""))   # "[unk] jester open": not at its start
    mic, talks, order = _FakeMic([]), [True], []
    hf = run(ears, cloud, mic=mic)
    hf.said, hf.speaking = (lambda: says), (lambda: talks[0])
    hf.on_called = lambda: order.append("called")

    def hush():
        if talks[0]:
            order.append("hush")
        talks[0] = False

    hf.on_barge = hush
    for b in _long_blocks(3.0):
        mic.q.put(b)
    assert hf.events.get(timeout=5)[0] == "sending" and hf.events.get(timeout=5) == ("command", "open YouTube")
    whole = 3.0 + 1.0                                       # with the lead-in and the pause that ended it
    if "Jester" in says:                                    # it says the word itself: hearing it means nothing
        assert ears.looks == [] and order == ["hush"] and ears.got[0] / 32000 > whole - 0.2
    else:
        assert order[:2] == ["hush", "called"] and len(ears.looks) == 3 and max(ears.looks) <= 1.31
        assert whole - 1.6 < ears.got[0] / 32000 < whole - 0.4       # what it said itself before that went nowhere
        assert ears.got[0] == len(cloud.sent[0])


def test_its_own_voice_alone_goes_nowhere(run):
    cloud, ears = Cloud("Your alarm is set"), Over(None)
    mic = _FakeMic([])
    hf = run(ears, cloud, mic=mic)
    hf.said, hf.speaking = (lambda: "Your alarm is set for seven thirty."), (lambda: True)
    for b in _long_blocks(3.0):
        mic.q.put(b)
    assert hf.events.get(timeout=5) == ("ignored", "")
    assert cloud.sent == [] and len(ears.looks) > 5


def test_a_task_waits_briefly_for_anybody_and_longer_for_you():
    from jester_desktop.app import DesktopApp, ensure_qapp
    ensure_qapp()
    app = DesktopApp(load(None))
    held = []
    app.session.control = SimpleNamespace(hold=held.append, release=lambda: held.append(0))
    app.session.thread = SimpleNamespace(is_alive=lambda: True)
    app._hf_hold(True)                                     # a TV, or the beginning of a "stop"
    app.handsfree.holding = True
    app._hf_called()                                       # it began with "Jester"
    app._hf_hold(False)
    app.handsfree.holding = False
    app._hf_called()                                       # that sentence is over already
    app.handsfree.open_window()
    app._hf_hold(True)                                     # in the follow-up time it is you
    assert held == [2.0, 6.0, 0, 6.0]


def test_the_app_shows_listening_when_it_hears_its_name():
    from jester_desktop.app import DesktopApp, ensure_qapp
    qapp = ensure_qapp()
    app = DesktopApp(load(None))
    app.bridge.hfCalled.emit()
    qapp.processEvents()
    assert app.hud.view.model.state == "listening" and app._hf_shown
    app.bridge.hfIgnored.emit("")                         # it wasn't you after all: as before
    qapp.processEvents()
    assert app.hud.view.model.state != "listening" and not app._hf_shown


def test_the_app_shows_your_words_while_you_speak():
    from jester_desktop.app import DesktopApp, ensure_qapp
    qapp = ensure_qapp()
    app = DesktopApp(load(None))
    shown = lambda: (qapp.processEvents(), app.hud.view.model.transcript)[1]                    # noqa: E731
    app.bridge.hfWords.emit("a talk that wasn't for Jester")
    assert shown() == ""                                   # nothing while it doesn't say that it listens
    app.bridge.hfCalled.emit()
    for text in ("open the note", "open the notes"):       # a guess that corrects itself
        app.bridge.hfWords.emit(text)
        assert shown() == text
    app._hf_level_at = 0.0
    app.bridge.hfLevel.emit(0.4)
    assert shown() == "open the notes"                     # the moving bars don't wipe it away
    app.bridge.hfSpeech.emit(False)
    app.bridge.hfWords.emit("late")
    assert shown() == "open the notes" and app.hud.view.model.state == "thinking"
    app.bridge.hfCalled.emit()
    assert shown() == ""                                   # the next sentence begins empty
    app.session.thread = SimpleNamespace(is_alive=lambda: True)
    app.bridge.hfWords.emit("during a task")
    assert shown() == ""


@pytest.mark.parametrize("target", ["chrome", "file explorer"])
def test_named_windows_shortcut_skips_online_transcription(run, target):
    cmd = "minimize " + target
    cloud = Cloud()
    hf = run(Ears(Heard("wake", 0, True, shortcut="jester " + cmd)), cloud, shortcuts=(cmd,))
    assert hf.events.get(timeout=5) == ("command", cmd)
    assert cloud.sent == []


@pytest.mark.parametrize("order", ["new tab", "scroll down", "volume up"])
def test_an_everyday_order_skips_online_transcription(run, order):
    cloud = Cloud()
    hf = run(Ears(Heard("wake", 0, True, shortcut="jester " + order)), cloud, orders=wake.ORDERS)
    assert hf.events.get(timeout=5) == ("command", order)
    assert cloud.sent == [] and hf.events.empty()             # and nothing said that it was being sent


def test_while_a_task_runs_an_order_goes_the_usual_way(run):
    cloud = Cloud("Jester, scroll down.")
    hf = run(Ears(Heard("wake", 0, True, shortcut="jester scroll down")), cloud, orders=wake.ORDERS, busy=True)
    assert [hf.events.get(timeout=5) for _ in range(2)] == [("sending", ""), ("command", "scroll down.")]
    assert len(cloud.sent) == 1


def test_only_a_mode_that_may_act_listens_for_orders():
    from jester_desktop.app import DesktopApp, ensure_qapp
    ensure_qapp()
    for mode, orders in (("act", tuple(wake.ORDERS)), ("guide", ())):
        cfg = load(None)
        cfg.mode = mode
        assert DesktopApp(cfg).handsfree.orders == orders


@pytest.mark.skipif(not os.environ.get("JESTER_TEST_WAKE_MODEL") or wake.lib_path() is None,
                    reason="needs vosk and JESTER_TEST_WAKE_MODEL (a folder made by packaging/fetch_wake_model.py)")
def test_orders_leave_waking_and_stopping_as_they_were():
    """Recorded speech, with and without the orders: the same answer, and none of it is an order."""
    shutil.copytree(os.environ["JESTER_TEST_WAKE_MODEL"], wake.data_dir() / "wake-model")
    plain, more = wake.LocalEars(), wake.LocalEars(orders=wake.ORDERS)
    for name in ("talk", "stop", "wake"):
        with wave.open(str(Path(__file__).parent / "data" / f"{name}.wav")) as w:
            pcm = w.readframes(w.getnframes())
        assert more.hear(pcm) == plain.hear(pcm)
    plain.close()
    more.close()


class _Paced(Ears):
    """Looks at a sentence take their time here, and the sound goes on meanwhile."""

    def __init__(self, *heard: Heard) -> None:
        super().__init__(*heard)
        self.looked = 0

    def spot(self, pcm: bytes) -> bool:
        return True

    def hear(self, pcm: bytes) -> Heard:
        self.looked += 1
        return super().hear(pcm)


def _play(blocks: list[bytes], ears: _Paced, *, busy: bool = False):
    """The blocks as the microphone would give them, one after the other, to the loop that listens."""
    from jester_desktop import listen
    seg, sooner, cut = listen.Segmenter(), listen._Sooner(), None
    for b in blocks:
        whole = seg.feed(b)
        if whole is not None:
            return "whole", None
        known = sooner.understood(ears, seg)
        if sooner._found is not None:
            for _ in range(200):                          # as fast as a quick computer: the answer is there before the next block
                if sooner._found or seg.size > 4 * 32000:
                    break
                time.sleep(0.001)
        if known is not None:
            cut = seg.cut()
            return "sooner", (known, len(cut) / 32000)
    return "", None


def test_an_order_ends_its_sentence_sooner_but_only_an_order_and_only_when_nothing_follows():
    from test_listen import _speech
    order, name = Heard("wake", 0, True, shortcut="jester new tab"), Heard("wake", 0, True)
    said = _blocks(0.3, 0) + _speech(1.0)
    how, got = _play(said + _blocks(1.0, 0), _Paced(order))
    assert how == "sooner" and got[0] is order and 1.4 < got[1] < 1.95             # 0.42 s of quiet, not 0.7
    assert _play(said + _blocks(1.0, 0), _Paced(name))[0] == "whole"                # not an order: the whole pause, as always
    on = _Paced(order, name)                                                        # "new tab … and search for cats"
    assert _play(said + _blocks(0.33, 0) + _speech(1.0) + _blocks(1.0, 0), on)[0] == "whole" and on.looked == 2
    long = _Paced(order)
    assert _play(_blocks(0.3, 0) + _speech(5.0) + _blocks(1.0, 0), long)[0] == "whole" and long.looked == 0
    assert _play(said + _blocks(1.0, 0), _Paced(RuntimeError("broken")))[0] == "whole"


def test_the_whole_listener_acts_on_an_order_after_a_short_pause(run):
    ears, cloud = _Paced(Heard("wake", 0, True, shortcut="jester new tab")), Cloud()

    class Mic(_FakeMic):
        def read(self, timeout=0.2):
            time.sleep(0.004)
            return super().read(timeout)
    hf = run(ears, cloud, orders=wake.ORDERS, mic=Mic(_blocks(0.3, 0) + _sentence_blocks(1.2)))
    assert hf.events.get(timeout=5) == ("command", "new tab")
    assert ears.looked == 1 and cloud.sent == []                                    # heard once, not again at the end
