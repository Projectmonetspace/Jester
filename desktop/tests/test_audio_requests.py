"""What happens to the sound in each hands-free case, counted in web requests.

The real speech-to-text code runs here with a made-up key; every request it (or anything else) makes ends in `net`
instead of on the internet. docs/PRIVACY.md has the same five cases in words."""
from __future__ import annotations

import base64
import io
import json
import queue
import threading
import time
import wave
from dataclasses import dataclass, field

import httpx
import pytest
from jester_core import config as jconfig
from jester_core import voice
from jester_core.wake import Heard
from test_hands_free_privacy import Ears
from test_listen import _blocks, _FakeMic, _sentence_blocks


@dataclass
class Net:
    """Every web request of this process."""

    text: str = ""
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def audio(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST"]

    def seconds(self, i: int = -1) -> float:
        """How much sound went out in one request."""
        data = json.loads(self.audio[i].content)["input_audio"]["data"]
        with wave.open(io.BytesIO(base64.b64decode(data))) as w:
            return w.getnframes() / w.getframerate()


@pytest.fixture
def net(monkeypatch):
    n = Net()
    earlier = {t for t in threading.enumerate() if t is not threading.main_thread()}   # a window of the test before this one

    def handle(self, request: httpx.Request) -> httpx.Response:
        request.read()
        if threading.current_thread() not in earlier:
            n.requests.append(request)
        return httpx.Response(200, json={"text": n.text}, request=request)

    def no_socket(*a, **kw):
        raise AssertionError("a connection was opened outside the counted ones")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr("socket.create_connection", no_socket)
    monkeypatch.setattr(voice, "local_available", lambda: False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    return n


class Room:
    """A microphone and a listener; say() is one sentence, short() a sound too short to be one."""

    def __init__(self, ears: Ears, *, running: bool = False, waiting: bool = False) -> None:
        from jester_desktop.listen import HandsFree
        self.events: queue.Queue = queue.Queue()
        self.running, self.waiting, self.now = running, waiting, 1000.0
        self.mic = _FakeMic(_blocks(0.3, 0))
        ev = self.events.put
        cfg = jconfig.load(None)
        cfg.roles["stt"] = ["openrouter:openai/whisper-large-v3-turbo"]
        self.hf = HandsFree(cfg, on_command=lambda t: ev(("command", t)), on_ignored=lambda t: ev(("ignored", t)),
                            on_wake=lambda: ev(("wake", "")), on_error=lambda m: ev(("error", m)),
                            engaged=lambda: self.waiting, busy=lambda: self.running, mic=self.mic, ears=ears,
                            clock=lambda: self.now)
        assert self.hf.clouds == ["OpenRouter"] and self.hf.start()

    def say(self) -> tuple[str, str]:
        return self._play(_sentence_blocks())

    def short(self) -> tuple[str, str]:
        return self._play(_blocks(0.2, 4000) + _blocks(1.0, 0))

    def _play(self, blocks: list[bytes]) -> tuple[str, str]:
        for b in blocks:
            self.mic.q.put(b)
        got = self.events.get(timeout=5)
        time.sleep(0.05)                     # anything that would still go out, goes out now
        return got


@pytest.fixture
def room():
    made: list[Room] = []

    def go(*heard, **kw) -> Room:
        made.append(Room(Ears(*heard), **kw))
        return made[-1]
    yield go
    for r in made:
        r.hf.stop()


WAKE = Heard("wake", 0.0, True)


def test_before_the_wake_word_no_request_at_all(net, room):
    r = room()
    for _ in range(4):
        assert r.say() == ("ignored", "")
    r.short()
    assert net.requests == []                # not even a connection made ready


def test_a_false_wake_sends_that_one_sentence_and_nothing_after_it(net, room):
    net.text = "he said yes to her offer"    # what the speech model makes of it: no "Jester"
    r = room(WAKE)
    assert r.say() == ("ignored", "he said yes to her offer")
    assert len(net.audio) == 1 and net.seconds() < 3
    sent = len(net.requests)
    for _ in range(3):
        assert r.say() == ("ignored", "")
    assert len(net.requests) == sent and r.hf.sending_to() == []


def test_talk_right_after_a_false_wake_stays_here_too(net, room, monkeypatch):
    """The next sentence began while the speech model was still answering about the false one."""
    net.text = "he said yes to her offer"
    r = room(WAKE)
    real = voice.OpenRouterTranscriber.transcribe

    def slow(self, pcm, **kw):
        for b in _sentence_blocks():
            r.mic.q.put(b)
        for _ in range(300):
            if r.hf._sentences.qsize():
                break
            time.sleep(0.01)
        return real(self, pcm, **kw)
    monkeypatch.setattr(voice.OpenRouterTranscriber, "transcribe", slow)
    assert r.say() == ("ignored", "he said yes to her offer")
    assert r.events.get(timeout=5) == ("ignored", "")
    assert len(net.audio) == 1


def test_a_window_opened_later_does_not_free_what_began_before_it(net, room):
    """You once said "Jester"; minutes later the pill opens in the middle of someone's sentence."""
    net.text = "Jester, open my email"
    r = room(WAKE)
    assert r.say()[0] == "command"
    r.now += 60
    sent = len(net.requests)
    for b in _blocks(0.6, 40) + _blocks(0.6, 4000):
        r.mic.q.put(b)
    for _ in range(300):
        if r.hf.segmenter.speaking and r.mic.q.empty():
            break
        time.sleep(0.01)
    r.now += 1
    r.hf.open_window(20)
    assert r._play(_blocks(1.0, 40)) == ("ignored", "") and len(net.requests) == sent


def test_follow_up_time_sends_each_sentence_until_it_is_over(net, room):
    net.text = "Jester, open my email"
    r = room(WAKE)
    assert r.say() == ("command", "open my email")
    assert len(net.audio) == 1 and r.hf.sending_to() == ["OpenRouter"]
    net.text = "and read the first one"
    assert r.say() == ("command", "and read the first one")
    assert len(net.audio) == 2
    r.now += 19
    assert r.say()[0] == "command" and len(net.audio) == 3     # each one starts the 20 seconds again
    r.now += 21
    sent = len(net.requests)
    assert r.hf.sending_to() == []
    assert r.say() == ("ignored", "") and len(net.requests) == sent


def test_while_a_task_runs_only_what_follows_the_wake_word_is_sent(net, room):
    r = room(Heard(""), Heard("stop"), Heard("stop"), WAKE, running=True)
    assert r.say() == ("ignored", "")                          # people talking
    assert r.say() == ("command", "stop")                      # "stop", with no wake word
    assert r.short() == ("command", "stop")                    # a quick one
    assert net.requests == []
    net.text = "Jester, use the other account"
    assert r.say() == ("command", "use the other account")
    assert len(net.audio) == 1


def test_a_stop_in_the_follow_up_time_is_not_sent_and_ends_it(net, room):
    r = room(Heard("stop"), Heard(""), running=True)
    r.hf.open_window(20)
    assert r.say() == ("command", "stop") and net.audio == []
    assert r.say() == ("ignored", "") and net.audio == []


@pytest.mark.parametrize("waiting", [False, True])
def test_when_the_detector_crashes_nothing_is_sent_and_a_second_crash_turns_it_off(net, room, monkeypatch, waiting):
    """Also in the follow-up time: that sentence could have been a "stop"."""
    from jester_desktop import listen
    broken = Ears(RuntimeError("boom"))      # type: ignore[arg-type]
    monkeypatch.setattr(listen, "LocalEars", lambda *a, **kw: broken)
    r = room(RuntimeError("boom"), waiting=waiting)
    r.hf._own_ears = True                    # as in the app, where it opens its own
    assert r.say() == ("ignored", "") and net.audio == []
    assert r.hf.active and r.hf.ears is broken                 # started afresh, once
    assert r.say() == ("ignored", "") and net.audio == []
    kind, why = r.events.get(timeout=5)
    assert kind == "error" and "Hands-free stopped" in why
    assert not r.hf.active and r.mic.stopped and r.hf.sending_to() == []


def test_after_one_crash_the_new_detector_goes_on(net, room, monkeypatch):
    from jester_desktop import listen
    net.text = "Jester, open my email"
    monkeypatch.setattr(listen, "LocalEars", lambda *a, **kw: Ears(Heard(""), WAKE))
    r = room(RuntimeError("boom"))
    r.hf._own_ears = True
    assert r.say() == ("ignored", "")
    assert r.say() == ("ignored", "") and net.requests == []
    assert r.say() == ("command", "open my email") and len(net.audio) == 1
