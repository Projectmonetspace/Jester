"""Hands-free with Windows' own speech recognition: the helper's events, the fallback to cloud speech,
and (on Windows) the real helper loading the recognizer."""
from __future__ import annotations

import queue
import sys
import time
from types import SimpleNamespace

import pytest

from jester_core.config import load


class FakeEars:
    """Stands in for winspeech.WindowsEars: the test sends the helper's events by hand."""
    made: list[FakeEars] = []

    def __init__(self, on_event, fail: bool = False):
        self.on_event, self.fail = on_event, fail
        self.started = self.stopped = False
        FakeEars.made.append(self)

    def start(self):
        if self.fail:
            raise RuntimeError("no powershell")
        self.started = True

    def stop(self, wait_s: float = 1.5):
        self.stopped = True

    def send(self, **event):
        self.on_event(event)


class FakeMic:
    def __init__(self):
        self.started = False

    def start(self):
        self.started = True

    def read(self, timeout=0.2):
        time.sleep(0.01)
        return None

    def stop(self):
        self.started = False


def _hf(busy=False, engaged=False, engine="auto", fail=False, mic=None):
    from jester_desktop.listen import HandsFree
    cfg = load(None)
    cfg.voice = {**cfg.voice, "hands_free_engine": engine}
    ev: list[tuple[str, object]] = []
    FakeEars.made = []
    hf = HandsFree(cfg, on_command=lambda t: ev.append(("command", t)),
                   on_ignored=lambda t: ev.append(("ignored", t)), on_speech=lambda on: ev.append(("speech", on)),
                   on_hold=lambda on: ev.append(("hold", on)), on_error=lambda m: ev.append(("error", m)),
                   on_wake=lambda: ev.append(("wake", "")),
                   engaged=lambda: engaged, busy=lambda: busy, mic=mic,
                   ears=lambda on_event: FakeEars(on_event, fail=fail),
                   transcriber=SimpleNamespace(transcribe=lambda pcm, partial=None: SimpleNamespace(text="")))
    hf.quiet_wait_s = 0.05
    hf.restart_wait_s = 0.0
    return hf, ev


def test_helper_lines_are_read_as_json_and_noise_is_skipped():
    from jester_desktop.winspeech import parse_line
    assert parse_line('\ufeff{"ready":"en-IN"}\r\n') == {"ready": "en-IN"}
    assert parse_line("WARNING: something") is None
    assert parse_line("{broken") is None
    assert parse_line('{"text":"खोलो यूट्यूब","confidence":"High"}')["text"] == "खोलो यूट्यूब"


def test_the_helper_script_runs_on_windows_powershell_5():
    from jester_desktop.winspeech import SCRIPT
    assert SCRIPT.isascii()                     # PowerShell 5.1 reads a BOM-less file as the ANSI code page
    for newer_only in ("??", "&&", "||", "?.", "-Parallel"):
        assert newer_only not in SCRIPT
    assert "ContentType = WindowsRuntime" in SCRIPT


def test_windows_listens_and_a_sentence_becomes_a_task():
    hf, ev = _hf(engaged=True)
    assert hf.start() and hf.engine == "windows" and FakeEars.made[0].started
    ears = FakeEars.made[0]
    ears.send(ready="en-IN")
    ears.send(speech=True)
    ears.send(quiet=True)
    ears.send(text="Open Notepad.", confidence="High", status="Success")
    assert ev == [("speech", True), ("speech", False), ("command", "Open Notepad.")]
    time.sleep(0.1)                              # the quiet timer finds the sentence already came
    assert ("ignored", "") not in ev
    hf.stop()
    assert ears.stopped and not hf.active


def test_the_wake_word_is_needed_when_jester_is_not_waiting():
    hf, ev = _hf()
    hf.start()
    ears = FakeEars.made[0]
    ears.send(text="what's for dinner", confidence="High")
    ears.send(text="Hey Jester, open my email", confidence="Medium")
    assert ev == [("ignored", "what's for dinner"), ("command", "open my email")]


def test_unsure_words_are_dropped_unless_they_name_jester():
    hf, ev = _hf(engaged=True)
    hf.start()
    ears = FakeEars.made[0]
    ears.send(text="the a", confidence="Low")
    ears.send(text="anything", confidence="Rejected")
    ears.send(text="Jester open YouTube", confidence="Low")
    assert ev == [("ignored", ""), ("ignored", ""), ("command", "open YouTube")]


def test_a_sound_with_no_words_lets_a_running_task_go_on():
    hf, ev = _hf(busy=True)
    hf.start()
    ears = FakeEars.made[0]
    ears.send(speech=True)
    ears.send(quiet=True)
    time.sleep(0.2)
    assert ev == [("hold", True), ("speech", True), ("speech", False), ("hold", False), ("ignored", "")]


def test_stop_said_during_a_task_stops_it_and_stays_held():
    hf, ev = _hf(busy=True)
    hf.start()
    ears = FakeEars.made[0]
    ears.send(speech=True)
    ears.send(text="Stop.", confidence="High")
    assert ("command", "stop") in ev
    assert ("hold", False) not in ev


def test_push_to_talk_owns_the_words_while_it_is_held():
    hf, ev = _hf(engaged=True)
    hf.start()
    hf.muted = True
    FakeEars.made[0].send(speech=True)
    FakeEars.made[0].send(text="open paint", confidence="High")
    assert not [e for e in ev if e[0] == "command"]


def test_speech_privacy_off_falls_back_to_cloud_speech_and_says_why():
    from jester_desktop.winspeech import PRIVACY_HINT
    mic = FakeMic()
    hf, ev = _hf(engaged=True, mic=mic)
    hf.start()
    assert hf.engine == "windows" and not mic.started
    FakeEars.made[0].send(fatal="The speech privacy policy was not accepted", privacy=True, hresult="0x80045509")
    assert hf.engine == "cloud" and mic.started and hf.active
    assert ("error", PRIVACY_HINT) in ev and hf.notice == PRIVACY_HINT
    time.sleep(0.05)
    assert FakeEars.made[0].stopped
    FakeEars.made[0].send(text="late words", confidence="High")   # the old helper is no longer heard
    assert not [e for e in ev if e[0] == "command"]
    hf.stop()


def test_a_helper_that_dies_is_started_again_then_given_up_on():
    mic = FakeMic()
    hf, ev = _hf(mic=mic)
    hf.start()
    for _ in range(3):
        FakeEars.made[-1].send(exit=1)
    assert len(FakeEars.made) == 4 and hf.engine == "windows"
    FakeEars.made[-1].send(exit=1)
    assert hf.engine == "cloud" and mic.started
    hf.stop()


def test_no_powershell_means_cloud_speech_from_the_start():
    mic = FakeMic()
    hf, ev = _hf(fail=True, mic=mic)
    assert hf.start() and hf.engine == "cloud" and mic.started
    hf.stop()


def test_cloud_can_be_chosen_in_the_config():
    mic = FakeMic()
    hf, ev = _hf(engine="cloud", mic=mic)
    assert hf.start() and hf.engine == "cloud" and not FakeEars.made
    hf.stop()


def test_not_windows_or_a_given_microphone_means_the_cloud_path():
    from jester_desktop.listen import HandsFree
    hf = HandsFree(load(None), on_command=lambda t: None, mic=FakeMic())
    assert not hf.wants_windows()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' recognizer")
def test_the_real_helper_loads_windows_speech_recognition():
    """On a Windows machine (CI included): the script parses, the WinRT types load, and it ends
    with "ready" or a clear reason (CI runners have no microphone and may not allow online speech)."""
    from jester_desktop import winspeech
    events = winspeech.check(timeout_s=60)
    print(events)
    assert {"stage": "types"} in events, events
    last = events[-1]
    if "ready" in last:
        return
    assert "fatal" in last and last.get("stage") in ("recognizer", "compile"), events
    if last["stage"] == "compile":             # it got as far as following the recognizer's events
        assert any(e.get("stage") == "events" for e in events), events
    else:                                      # no recognizer at all: only a missing language is fine
        assert "Method invocation failed" not in last["fatal"], events


def test_events_arrive_in_order_from_the_reader(tmp_path, monkeypatch):
    """The reader turns stdout lines into events and reports a helper that quit by itself."""
    import io

    from jester_desktop import winspeech
    got: queue.Queue = queue.Queue()
    ears = winspeech.WindowsEars(got.put)

    class Proc:
        stdout = io.BytesIO(b'{"stage":"types"}\nnot json\n{"ready":"en-US"}\n')
        stderr = io.BytesIO(b"")

        def wait(self, timeout=None):
            return 7

        def poll(self):
            return 7

    proc = Proc()
    ears.proc = proc
    ears._read(proc)
    assert [got.get_nowait() for _ in range(3)] == [{"stage": "types"}, {"ready": "en-US"}, {"exit": 7}]
