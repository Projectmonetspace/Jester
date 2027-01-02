"""What keeps the computer busy: the system's lists are read right, added up by program, and say no more than names and numbers."""
import struct
import subprocess
import sys
import time

from jester_desktop import load
from jester_desktop.load import Process

GB = load.GB


def entry(pid, name, busy_s, memory, moved, *, last=False, threads=2, base=0x10000, at=0):
    """One process as Windows writes it, with its threads behind it and its name behind those."""
    text = name.encode("utf-16-le")
    size = 256 + 80 * threads
    step = (size + len(text) + 15) // 8 * 8
    raw = bytearray(step)
    struct.pack_into("<IIq", raw, 0, 0 if last else step, threads, memory)
    struct.pack_into("<qqq", raw, 32, 1000 + pid, int(busy_s * 4e6), int(busy_s * 6e6))
    struct.pack_into("<HH4xQ", raw, 56, len(text), len(text), base + at + size if text else 0)
    struct.pack_into("<Q", raw, 80, pid)
    struct.pack_into("<qq", raw, 232, moved // 2, moved - moved // 2)
    raw[size:size + len(text)] = text
    return bytes(raw)


def test_windows_own_list():
    raw, rows = b"", [(0, "", 9999, 0, 0), (4, "System", 5, 1 << 20, 0), (812, "chrome.exe", 2.5, 300 << 20, 7000), (900, "Müll 日本.EXE", 1, 5, 0)]
    for i, r in enumerate(rows):
        raw += entry(*r, last=i == len(rows) - 1, at=len(raw))
    got = load.from_windows(raw + bytes(500), 0x10000)
    assert [(k[0], p.name, p.busy_s, p.memory, p.moved) for k, p in got.items()] == [
        (4, "System", 5.0, 1 << 20, 0), (812, "chrome", 2.5, 300 << 20, 7000), (900, "Müll 日本", 1.0, 5, 0)]
    assert load.from_windows(raw[:300], 0x10000) == {} and load.from_windows(b"", 0) == {}


def test_ps_of_a_mac():
    got = load.from_ps("  312   1:02.50  20480 Google Chrome Helper (Renderer)\n    1 2-03:00:01.00 1024 launchd\nrubbish\n\n")
    assert got[312, 0] == Process("Google Chrome Helper (Renderer)", 62.5, 20480 * 1024) and got[1, 0].busy_s == 2 * 86400 + 3 * 3600 + 1


def test_programs_are_added_up_and_the_most_are_told():
    before = {(1, 1): Process("chrome", 10, GB, 0), (2, 2): Process("chrome", 5, GB, 0), (3, 3): Process("idle", 50, 1, 0), (5, 5): Process("old", 1, 1, 0)}
    after = {(1, 1): Process("chrome", 12, GB, 40 << 20), (2, 2): Process("chrome", 6, GB, 0), (3, 3): Process("idle", 50, 1, 0),
             (4, 4): Process("new", 3, GB, 9 << 30), (5, 6): Process("other", 90, 1, 0)}
    rows = {r["app"]: r for r in load.programs(before, after, 2.0, 4)}
    assert rows["chrome"] == {"app": "chrome", "processor_percent": 37.5, "memory_mb": 2048, "moved_mb_s": 20.0, "processes": 2}
    assert rows["new"]["processor_percent"] == 0 and "moved_mb_s" not in rows["new"] and "old" not in rows      # began in between: nothing to compare
    assert rows["other"]["processor_percent"] == 0                                                               # the same number, another program
    assert [r["app"] for r in load.most(list(rows.values()))] == ["chrome", "new"]
    many = [{"app": str(i), "processor_percent": float(i), "memory_mb": 1000 - i} for i in range(40)]
    assert len(load.most(many)) == 2 * load.TOP and load.most(many)[0]["app"] == "39"


def test_a_real_reading_finds_a_busy_program(tmp_path):
    busy = subprocess.Popen([sys.executable, "-c", "while True: pass"])
    try:
        time.sleep(0.5)
        t0 = time.monotonic()
        got = load.read(seconds=0.6)
        assert time.monotonic() - t0 < 8 and got["memory"]["total_gb"] > 0 and 0 <= got["memory"]["percent"] <= 100 and got["disk"]["total_gb"] > 0
        top = [r for r in got["programs"] if r["processor_percent"] > 0]
        assert any("python" in r["app"].casefold() for r in top), got
        assert load.read(hidden=lambda n: "python" in n.casefold(), seconds=0.4).get("not_named")
    finally:
        busy.kill()
    assert load.read(cancelled=lambda: True) is None
