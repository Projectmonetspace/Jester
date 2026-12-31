"""The graphics card's load: what the systems answer, put together the right way. The last test asks the computer it runs on."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from jester_desktop import capacity, gpu

GIB = 1 << 30


def engine(pid, card, eng, value, kind="3D"):
    return f"pid_{pid}_luid_0x00000000_0x{card:08X}_phys_0_eng_{eng}_engtype_{kind}", value


def used(card, value):
    return f"luid_0x00000000_0x{card:08X}_phys_0", value


def test_programs_on_one_engine_add_up_and_engines_do_not():
    busy = [engine(1, 0xC2C5, 0, 60.0), engine(2, 0xC2C5, 0, 20.4), engine(1, 0xC2C5, 5, 30.0, "VideoDecode"), engine(3, 0xC2C5, 0, -1.0)]
    assert gpu.from_counters(busy, [used(0xC2C5, 3 * GIB)], {(0, 0xC2C5): 4 * GIB}) == (80, 75)


def test_one_cards_work_never_comes_with_the_others_memory():
    busy = [engine(1, 1, 0, 99.0), engine(1, 2, 0, 10.0)]
    assert gpu.from_counters(busy, [used(1, GIB), used(2, 4 * GIB)], {(0, 1): 8 * GIB, (0, 2): 4 * GIB}) == (99, 12)
    assert gpu.from_counters([*busy, engine(1, 3, 0, 96.0)], [used(1, GIB), used(3, 4 * GIB)], {(0, 1): 8 * GIB, (0, 3): 4 * GIB}) == (96, 100)


def test_a_chip_without_memory_of_its_own_says_so():
    assert gpu.from_counters([engine(1, 1, 0, 97.0)], [used(1, 120 << 20)], {(0, 1): 128 << 20}) == (97, None)
    assert gpu.from_counters([engine(1, 1, 0, 97.0)], [], {}) == (97, None)
    assert gpu.from_counters([("odd name", 50.0)], [("odd", 1.0)], {}) is None


@pytest.mark.parametrize("stats, want", [
    ({"Device Utilization %": 41}, (41, None)),                                                   # Apple's own chips
    ({"Device Utilization %": 96, "vramUsedBytes": 7 * GIB, "vramFreeBytes": GIB}, (96, 87)),       # an older Mac with a card
    ({"GPU Activity(%)": 5, "vramUsedBytes": 3}, (5, None)),
    ({"vramUsedBytes": 7 * GIB}, None), ({"Device Utilization %": 400}, None), ({}, None)])
def test_what_a_mac_says(stats, want):
    assert gpu.from_statistics(stats) == want


@pytest.mark.skipif(sys.platform == "win32", reason="Linux's own folders; their names can't exist here")
def test_a_sleeping_nvidia_card_is_not_woken(tmp_path, monkeypatch):
    d = tmp_path / "0000:01:00.0" / "power"
    d.mkdir(parents=True)
    (d / "runtime_status").write_text("suspended\n")
    assert not gpu.nvidia_awake(tmp_path) and not gpu.nvidia_awake(tmp_path / "none")
    (d / "runtime_status").write_text("active\n")
    assert gpu.nvidia_awake(tmp_path)
    monkeypatch.setattr(gpu, "nvidia_awake", lambda: False)
    monkeypatch.setattr(gpu.ct, "CDLL", lambda name: 1 / 0)
    assert gpu.nvidia_cards() == []


def test_a_computer_that_cannot_say_is_asked_once(monkeypatch):
    asked = []

    def broken():
        asked.append(1)
        raise OSError("no counters")
    monkeypatch.setattr(gpu, "_broken", False)
    monkeypatch.setattr(gpu, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(gpu, "mac_cards", broken)
    assert gpu.sample() is None and gpu.sample() is None and asked == [1]


def _quiet(monkeypatch, sample=None, slow=False):
    monkeypatch.setattr(capacity, "graphics", lambda: sample)
    monkeypatch.setattr(capacity, "network_slow", lambda: slow)
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: None)
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(capacity, "memory", lambda: (16 * capacity.GIB, 9 * capacity.GIB))
    return capacity.Admission()


def test_shared_memory_does_not_slow_parallel_work_by_itself(monkeypatch):
    guard = _quiet(monkeypatch, (99, None))
    assert guard.research_slots("auto") == 3 and "uses the computer's memory" in guard.graphics_note


def test_a_slow_network_means_less_at_once_and_only_while_working(monkeypatch):
    guard = _quiet(monkeypatch, slow=True)
    assert not guard.check("auto")                     # nothing runs yet: a slow line is no reason against starting
    assert guard.research_slots("auto") == 1 and "Slow connection" in guard.check("auto", active=True)


def test_this_computer_answers_or_says_nothing():
    """On GitHub's Windows and Macs this goes through the real counters."""
    got = [gpu.sample() for _ in range(2)]
    print(f"\n{sys.platform}: {got}")
    for one in got:
        assert one is None or (0 <= one[0] <= 100 and (one[1] is None or 0 <= one[1] <= 100))
    if sys.platform == "win32":
        cards = gpu.WindowsCards()                    # raises where the counters are missing: every Windows 10 has them
        print("sizes", cards._sizes, "engines", len(cards._array(cards._busy)))
        assert cards.sample() is None or cards.sample()[0] >= 0
