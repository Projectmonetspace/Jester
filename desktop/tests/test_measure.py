"""Simulate the Darwin process-info response on each platform."""
import ctypes
import os
import struct
from types import SimpleNamespace

import pytest
from jester_desktop import measure


@pytest.mark.parametrize("size,offset,sec,usec,expected", [
    (136, 0, 10, 250000, 1.75),
    (0, 0, 10, 250000, None),
    (132, 0, 10, 250000, None),
    (136, 1, 10, 250000, None),
    (136, 0, 0, 0, None),
    (136, 0, 10, 1000000, None),
    (136, 0, 13, 0, None),
])
def test_mac_process_age(monkeypatch, size, offset, sec, usec, expected):
    calls = []

    def read(pid, operation, arg, buffer, length):
        calls.append((pid, operation, arg, length))
        struct.pack_into("=I", buffer, 12, pid + offset)
        struct.pack_into("=2Q", buffer, 120, sec, usec)
        return size

    monkeypatch.setattr(measure, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(measure, "time", SimpleNamespace(time=lambda: 12))
    monkeypatch.setattr(ctypes, "CDLL", lambda _: SimpleNamespace(proc_pidinfo=read))
    assert measure.since_start() == expected
    assert calls == [(os.getpid(), 3, 0, 136)]


def test_mac_missing_api_omits_timing(monkeypatch):
    monkeypatch.setattr(measure, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(ctypes, "CDLL", lambda _: None)
    assert measure.since_start() is None


def test_the_start_is_told_by_part(monkeypatch):
    """Parts that add up to the start, and the alarm for a stuck start is off again afterwards."""
    import faulthandler

    from jester_core.config import load
    calls = []
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda s, **kw: calls.append(s))
    monkeypatch.setattr(faulthandler, "cancel_dump_traceback_later", lambda: calls.append("off"))
    cfg = load(overrides={"browser": {"enabled": False}, "log": {"enabled": False}})
    said = []
    got = measure.run(cfg, 0.1, said.append)
    assert calls == [measure.SLOW_START_S, "off"]
    names = [k for k in got if k.startswith("start_")]
    assert {"start_import_s", "start_app_s", "start_tray_s", "start_pill_s"} <= set(names)
    if "ready_s" in got:
        assert abs(sum(got[k] for k in names) - got["ready_s"]) < 0.5
    assert any("of that" in line and "pill" in line for line in said)


def test_a_late_timer_does_not_hold_it_for_ever(monkeypatch):
    """Qt may fire a timer of 3 s after one of 3.1 s: the measuring of the idle time began after it had ended, and it never came back."""
    from jester_core.config import load
    from jester_desktop.app import DesktopApp
    later = DesktopApp.later
    monkeypatch.setattr(DesktopApp, "later", lambda self, ms, fn: later(self, ms + 300 if ms == 3000 else ms, fn))
    cfg = load(overrides={"browser": {"enabled": False}, "log": {"enabled": False}})
    assert "idle_cpu" in measure.run(cfg, 0.1, lambda line: None)


def test_no_console_no_alarm(monkeypatch):
    monkeypatch.setattr(measure, "sys", SimpleNamespace(stderr=None))
    measure._where_if_slow()()
