from types import SimpleNamespace

from jester_desktop import capacity
from test_background import pc, rig  # noqa: F401


def test_economy_and_low_battery_only_prevent_new_pairs(rig, monkeypatch):
    pc(monkeypatch)
    bg = rig.background
    rig.cfg.browser["capacity"] = "economy"
    assert "Economy" in bg.web_problem(True) and not bg.web_problem(False)
    rig.cfg.browser["capacity"] = "performance"
    monkeypatch.setattr(capacity, "battery_percent", lambda: 8)
    assert "Battery" in bg.web_problem(True) and not bg.web_problem(False)
    pc(monkeypatch, "pentium")
    assert "Pentium" in bg.web_problem(True)


def test_cooldown_recovers_without_polling(monkeypatch):
    now = [100]
    ticks = iter([(25, 100), (26, 200), (115, 300), (205, 400)])
    monkeypatch.setattr(capacity, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: next(ticks))
    guard = capacity.Admission()
    assert not guard.check("balanced")
    for _ in range(50):
        assert not guard.check("balanced", active=True)
    now[0] += 3
    assert "busy" in guard.check("balanced", active=True)
    now[0] += 4
    assert "busy" in guard.check("balanced")
    now[0] += 8
    assert not guard.check("balanced")
