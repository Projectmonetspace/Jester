"""Hands-free voice: sentence detection, wake word, follow-up window, and the session's ready pill."""
from __future__ import annotations

import array
import math
import queue
import threading
import time
from types import SimpleNamespace

from jester_core.config import load

RATE = 16000
BLOCK = int(RATE * 0.03)


def _blocks(seconds: float, amp: int) -> list[bytes]:
    """30 ms blocks of a 200 Hz tone (amp 0 = digital silence, small amp = room noise)."""
    out = []
    n_blocks = max(1, int(seconds / 0.03))
    for b in range(n_blocks):
        a = array.array("h", (int(amp * math.sin(2 * math.pi * 200 * (b * BLOCK + i) / RATE)) for i in range(BLOCK)))
        out.append(a.tobytes())
    return out


def _speech(seconds: float, amp: int = 4000) -> list[bytes]:
    """Talking: loud syllables with soft gaps between them (real speech rises and falls)."""
    out: list[bytes] = []
    while len(out) * 0.03 < seconds:
        out += _blocks(0.15, amp) + _blocks(0.09, amp // 8)
    return out


def _sentence_blocks(speech_s: float = 0.8, amp: int = 4000) -> list[bytes]:
    return _blocks(0.6, 40) + _blocks(speech_s, amp) + _blocks(1.0, 40)


# --------------------------------------------------------------------------- Segmenter

def test_segmenter_finds_one_sentence_with_a_little_lead_in():
    from jester_desktop.listen import Segmenter
    seg = Segmenter(pause_s=0.7)
    got = [s for b in _sentence_blocks() if (s := seg.feed(b))]
    assert len(got) == 1
    secs = len(got[0]) / 2 / RATE
    assert 0.8 <= secs <= 0.8 + 0.3 + 0.75 + 0.06   # speech + lead-in + the pause that ended it
    assert not seg.speaking


def test_segmenter_ignores_clicks_and_hears_a_quiet_voice():
    from jester_desktop.listen import Segmenter
    seg = Segmenter()
    click = _blocks(0.6, 40) + _blocks(0.09, 6000) + _blocks(1.0, 40)
    assert [s for b in click if (s := seg.feed(b))] == []
    quiet = _blocks(0.6, 30) + _blocks(1.0, 500) + _blocks(1.0, 30)   # a soft laptop mic
    assert len([s for b in quiet if (s := seg.feed(b))]) == 1


def test_segmenter_cuts_very_long_speech():
    from jester_desktop.listen import Segmenter
    seg = Segmenter(max_s=2.0)
    got = [s for b in _blocks(0.3, 40) + _speech(5.0) if (s := seg.feed(b))]
    assert len(got) >= 2


def test_a_steady_hum_is_not_sent_and_becomes_the_background():
    from jester_desktop.listen import Segmenter
    seg = Segmenter(max_s=3.0)
    fan = _blocks(0.3, 40) + _blocks(8.0, 1500)          # a fan switched on: loud, but level
    assert [s for b in fan if (s := seg.feed(b))] == []
    assert seg.dropped >= 1 and seg.threshold() > 1000  # learned: the fan is the new quiet
    talk = _speech(1.2, 9000) + _blocks(1.0, 1500)       # someone speaks over the fan
    assert len([s for b in talk if (s := seg.feed(b))]) == 1


# --------------------------------------------------------------------------- HandsFree.hear

def _hf(engaged=False, busy=False, wake="jester", now=None):
    from jester_desktop.listen import HandsFree
    cfg = load(None)
    cfg.voice = {**cfg.voice, "wake_word": wake, "follow_s": 10}
    clock = now or [100.0]
    ev: list[tuple[str, str]] = []
    hf = HandsFree(cfg, on_command=lambda t: ev.append(("command", t)), on_wake=lambda: ev.append(("wake", "")),
                   on_ignored=lambda t: ev.append(("ignored", t)), on_sleep=lambda: ev.append(("sleep", "")),
                   on_dismiss=lambda: ev.append(("dismiss", "")),
                   engaged=lambda: engaged, busy=lambda: busy, clock=lambda: clock[0],
                   transcriber=SimpleNamespace(transcribe=lambda pcm: SimpleNamespace(text="")))
    return hf, ev, clock


def test_away_it_waits_for_the_wake_word():
    hf, ev, _ = _hf()
    assert hf.hear("so what are we having for dinner") == "ignored"
    assert hf.hear("Hey Jester, open my email") == "command"
    assert ev[-1] == ("command", "open my email")
    assert hf.hear("play some music, Jester") == "command" and ev[-1] == ("command", "play some music")


def test_a_follow_up_needs_no_wake_word_for_a_few_seconds():
    hf, ev, clock = _hf()
    hf.hear("Jester open chrome")
    clock[0] += 5
    assert hf.hear("and search for flights to Goa") == "command"
    clock[0] += 11
    assert hf.hear("this is the TV talking") == "ignored"


def test_waiting_pill_listens_without_a_wake_word():
    hf, ev, _ = _hf(engaged=True)
    assert hf.hear("open the downloads folder") == "command" and ev[-1] == ("command", "open the downloads folder")


def test_just_the_wake_word_opens_the_window():
    hf, ev, clock = _hf()
    assert hf.hear("Hey Jester.") == "wake"
    clock[0] += 3
    assert hf.hear("what's the weather") == "command"


def test_a_bare_stop_always_works_while_a_task_runs():
    hf, ev, _ = _hf(busy=True)
    assert hf.hear("stop") == "stop" and ev[-1] == ("command", "stop")
    assert hf.hear("ruko") == "stop"
    assert hf.hear("stop the video and open my email please") == "ignored"   # long: could be a video talking


def test_stop_anywhere_in_a_short_sentence_stops_the_task():
    hf, ev, _ = _hf(busy=True)
    for said in ("Jester stop", "no no wait", "arre ruko yaar", "Jester, that's wrong, stop it", "band karo"):
        assert hf.hear(said) == "stop", said
        assert ev[-1] == ("command", "stop")
    idle, ev2, _ = _hf(busy=False)
    assert idle.hear("no no wait") == "ignored"   # nothing to stop, and no wake word


def test_made_up_transcripts_are_dropped():
    hf, ev, _ = _hf(engaged=True)
    assert hf.hear("Thanks for watching!", 2.0) == "suspicious"
    assert hf.hear("Jester set an alarm Jester set an alarm Jester set an alarm Jester set an alarm", 1.0) \
        == "suspicious"
    assert hf.hear("open open open open open", 2.0) == "suspicious"
    assert hf.hear("open notepad", 1.2) == "command"


def test_speaking_holds_the_task_until_the_sentence_is_understood():
    from jester_desktop.listen import HandsFree
    cfg = load(None)
    holds: list[bool] = []
    got: queue.Queue = queue.Queue()
    hf = HandsFree(cfg, on_command=got.put, on_hold=holds.append, busy=lambda: True,
                   mic=_FakeMic(_blocks(0.3, 0) + _sentence_blocks()),
                   transcriber=SimpleNamespace(transcribe=lambda pcm, partial=None: SimpleNamespace(text="ruko")))
    assert hf.start()
    try:
        assert got.get(timeout=5) == "stop"
        assert holds == [True]   # held from the first syllable; not let go before the stop lands
    finally:
        hf.stop()


def test_talk_that_is_not_for_jester_lets_the_task_go_on_and_stops_holding_after_a_while():
    hf, ev, clock = _hf(busy=True)
    holds: list[bool] = []
    hf.on_hold = holds.append
    for _ in range(3):
        hf.holding = True
        hf._release(hf.hear("so what are we having for dinner") == "command")
    assert holds == [False, False, False] and hf._no_hold_until > clock[0]


def test_stop_listening_and_thanks():
    hf, ev, _ = _hf(engaged=True)
    hf.active = True
    assert hf.hear("thanks") == "dismiss"
    assert hf.hear("Jester, stop listening") == "sleep" and not hf.active
    hf2, ev2, _ = _hf(engaged=True, busy=True)
    assert hf2.hear("thanks") == "command"   # mid-task "thanks" is just a remark


def test_noise_transcripts_are_dropped():
    hf, ev, _ = _hf(engaged=True)
    assert hf.hear("") == "empty" and hf.hear(" ... ") == "empty"


def test_empty_wake_word_hears_everything():
    hf, ev, _ = _hf(wake="")
    assert hf.hear("open notepad") == "command"


# --------------------------------------------------------------------------- the whole pipe, with a fake mic

class _FakeMic:
    def __init__(self, blocks):
        self.q: queue.Queue = queue.Queue()
        for b in blocks:
            self.q.put(b)
        self.started = self.stopped = 0

    def start(self):
        self.started += 1

    def read(self, timeout=0.2):
        try:
            return self.q.get(timeout=0.01)
        except queue.Empty:
            time.sleep(0.01)
            return None

    def stop(self):
        self.stopped += 1


def test_hands_free_turns_a_spoken_sentence_into_one_command():
    from jester_desktop.listen import HandsFree
    cfg = load(None)
    got: queue.Queue = queue.Queue()
    speech: list[bool] = []
    calls = []

    def transcribe(pcm, partial=None):
        calls.append(len(pcm))
        return SimpleNamespace(text="open the calculator")

    hf = HandsFree(cfg, on_command=got.put, on_speech=speech.append, engaged=lambda: True,
                   mic=_FakeMic(_blocks(0.3, 0) + _sentence_blocks()), transcriber=SimpleNamespace(transcribe=transcribe))
    assert hf.start()
    try:
        assert got.get(timeout=5) == "open the calculator"
        assert speech[:2] == [True, False] and len(calls) == 1   # one request for one sentence
    finally:
        hf.stop()
    assert hf.mic.stopped == 1


def test_muted_while_push_to_talk_has_the_mic():
    from jester_desktop.listen import HandsFree
    cfg = load(None)
    got: list[str] = []
    hf = HandsFree(cfg, on_command=got.append, engaged=lambda: True, mic=_FakeMic(_sentence_blocks()),
                   transcriber=SimpleNamespace(transcribe=lambda pcm, partial=None: SimpleNamespace(text="x")))
    hf.muted = True
    hf.start()
    time.sleep(0.6)
    hf.stop()
    assert got == []


def test_no_microphone_is_reported():
    from jester_desktop.listen import HandsFree
    from jester_desktop.ptt import VoiceUnavailable

    class NoMic(_FakeMic):
        def start(self):
            raise VoiceUnavailable("No microphone: none found")

    errors: list[str] = []
    hf = HandsFree(load(None), on_command=lambda t: None, on_error=errors.append, mic=NoMic([]))
    assert hf.start() is False and errors == ["No microphone: none found"] and not hf.active


# --------------------------------------------------------------------------- session: the waiting pill tucks away

class _Hud:
    def __init__(self):
        self.docs: list[dict] = []
        self.view = SimpleNamespace(on_button=None, model=SimpleNamespace(state="hidden"))
        self.on_steer = None
        self.docReceived = SimpleNamespace(emit=self.docs.append)

    def post(self, doc):
        self.docs.append(dict(doc))
        if doc.get("state"):
            self.view.model.state = doc["state"]

    def attach_link(self, link):
        pass


def test_ready_pill_listens_freely_then_asks_for_the_wake_word(monkeypatch):
    from jester_desktop import runner
    from jester_desktop.input import InjectionLog
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    dev = SimpleNamespace(platform="desktop", injected=InjectionLog(),
                          input=SimpleNamespace(release_all=lambda: None), link=None)
    hud = _Hud()
    s = runner.Session(load(None), hud, device=dev, resident=True)
    s.ready_text, s.away_text, s.ready_idle_s = "Listening for your next task", "Say “Jester, …”", 0.15
    s.show_ready()
    assert hud.docs[-1]["state"] == "ready" and hud.docs[-1]["text"] == "Listening for your next task"
    assert s.ready_open
    for _ in range(100):
        if not s.ready_open:
            break
        time.sleep(0.01)
    time.sleep(0.02)
    assert not s.ready_open and hud.docs[-1]["text"] == "Say “Jester, …”" and hud.view.model.state == "ready"
    assert "reply" not in hud.docs[-1]          # Jester's answer stays on the screen
    # A newer ready pill isn't cut short by the older timer
    s.ready_idle_s = 1.0
    s.show_ready()
    time.sleep(0.5)
    s.show_ready()
    time.sleep(0.75)                            # the first timer (1.0 s) is past, the second (1.5 s) is not
    assert s.ready_open
    s.hide()
    assert not s.ready_open
    threading.Event().wait(0.2)


def test_a_sentence_knows_when_it_was_said_and_the_task_logs_it(tmp_path):
    """Microphone -> sentence -> text -> task: the same Moments all the way."""
    from jester_desktop.listen import HandsFree
    cfg = load(None)
    cfg.voice = {**cfg.voice, "wake_word": ""}
    got: queue.Queue = queue.Queue()
    hf = HandsFree(cfg, on_command=got.put, engaged=lambda: True, mic=_FakeMic(_sentence_blocks() + _sentence_blocks()),
                   transcriber=SimpleNamespace(transcribe=lambda pcm: SimpleNamespace(text="open the settings")))
    hf.clouds = []
    try:
        assert hf.start()
        one, two = got.get(timeout=5), got.get(timeout=5)
    finally:
        hf.stop()
    assert one == "open the settings" and two.id > one.id > 0 and one.moments is not two.moments
    ms = one.moments.ms()
    assert ms["spoken"] == 0.0 and 690 <= ms["heard"] <= 760 and ms["text"] >= ms["heard"]


def test_hands_free_keeps_the_scope_of_stops_while_busy():
    hf, events, _ = _hf(busy=True)
    for request in ("stop task two", "stop swarm", "cancel the background task", "stop everything"):
        assert hf.hear("Jester, " + request) == ("stop" if request == "stop everything" else "command")
        assert events[-1] == ("command", request)
