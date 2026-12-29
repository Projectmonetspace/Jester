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
