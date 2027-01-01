"""How much may run at once on a computer: capacity.py, with played hardware."""
import pytest

from jester_core.tools.kit import Kit
from jester_desktop import capacity, runner
from test_background import rig  # noqa: F401


@pytest.mark.parametrize("cpu,threads,gib,policy,sites", [
    ("Intel Pentium 4415U", 4, 8, "auto", 2), ("Core i3", 2, 4, "auto", 2), ("Core i5", 4, 8, "auto", 4), ("Core i5", 8, 16, "auto", 6),
    ("Ryzen 9", 16, 32, "auto", 8), ("Ryzen 9", 16, 32, "economy", 2), ("Ryzen 9", 16, 32, "balanced", 4)])
def test_websites_read_at_once_follow_the_computer(monkeypatch, cpu, threads, gib, policy, sites):
    monkeypatch.setattr(capacity, "processor", lambda: cpu)
    monkeypatch.setattr(capacity, "logical_processors", lambda: threads)
    monkeypatch.setattr(capacity, "memory", lambda: (gib * capacity.GIB, gib * capacity.GIB))
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: None)
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(capacity, "network_slow", lambda: False)
    a = capacity.Admission()
    assert a.site_slots(policy) == sites
    monkeypatch.setattr(capacity, "battery_percent", lambda: 10)
    assert capacity.Admission().site_slots(policy) == 2

    def unknown():
        raise OSError

    monkeypatch.setattr(capacity, "processor", unknown)
    assert capacity.Admission().site_slots(policy) == 2


def test_the_session_tells_every_list_of_businesses_how_many(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rig.background.admission, "site_slots", lambda policy: {"auto": 6, "economy": 2}[policy])
    rig.kit = Kit(rig.cfg)
    assert rig.kit.lists.workers() == 6
    rig.cfg.browser["capacity"] = "economy"
    assert rig.kit.lists.workers() == 2
    rig.kit = None
