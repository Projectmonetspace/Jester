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
    # This test varies CPU ticks. Keep available RAM independent of other CI jobs.
    monkeypatch.setattr(capacity, "memory", lambda: (16*capacity.GIB, 8*capacity.GIB))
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


def test_detect_profiles_and_allow_only_downshifts():
    detect = capacity.profile
    gb = capacity.GIB
    assert detect("Intel Pentium", 16, 32*gb, "workstation") == "economy"
    assert detect("", 12, 32*gb) == "economy"
    assert detect("Core", 4, 4*gb) == "economy"
    assert detect("Core", 4, 8*gb) == "balanced"
    assert detect("Core", 8, 16*gb) == "performance"
    assert detect("Core", 12, 32*gb) == "workstation"
    assert detect("Core", 4, 8*gb, "workstation") == "balanced"
    assert detect("Core", 12, 32*gb, "balanced") == "balanced"


def test_hardware_limits_are_enforced_at_dispatch(rig, monkeypatch):
    pc(monkeypatch, "Core", 12, 32, 20)
    rig.cfg.browser.update(orchestrator=True, capacity="balanced")
    assert "Performance" in rig.background.team_problem()
    assert not rig.background.web_problem(True)
    rig.cfg.browser["capacity"] = "economy"
    assert "Economy" in capacity.early_limit(rig.cfg)
    rig.cfg.browser["capacity"] = "workstation"
    pc(monkeypatch, "Intel Pentium", 12, 32, 20)
    assert "Pentium" in rig.background.team_problem()
    assert "Pentium" in capacity.early_limit(rig.cfg)
    assert not rig.background.web_problem(False)


def test_research_slots_low_memory_slow_model_and_recovery(monkeypatch):
    monkeypatch.setattr(capacity, "graphics", lambda: None)
    now = [200.0]
    free = [10]
    monkeypatch.setattr(capacity, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: None)
    monkeypatch.setattr(capacity, "memory", lambda: (16*capacity.GIB, free[0]*capacity.GIB))
    guard = capacity.Admission()
    assert guard.research_slots("auto") == 3
    now[0] += 3
    free[0] = 7
    assert guard.research_slots("performance") == 2
    now[0] += 3
    free[0] = 2
    assert guard.research_slots("performance") == 1
    free[0] = 12
    now[0] += 4
    assert guard.research_slots("performance") == 1
    now[0] += 8
    assert guard.research_slots("performance") == 3
    guard.report_response(12000)
    assert guard.research_slots("auto") == 3
    guard.report_response(12000)
    assert guard.research_slots("auto") == 1
    now[0] += 12
    assert guard.research_slots("auto") == 3


def test_waiting_reader_releases_on_cancel_or_sibling_completion(rig, monkeypatch):
    import threading
    from jester_core.loop import AgentControl
    from jester_desktop.background import Background
    from jester_desktop.orchestrator import Orchestrator
    from test_background import until
    team = Orchestrator()
    a, b = team.children = (Background(rig, transient=True), Background(rig, transient=True))
    a.control = AgentControl()
    monkeypatch.setattr(b.admission, "research_slots", lambda _: 1)
    for stop in (True, False):
        b.control = AgentControl()
        worker = threading.Thread(target=team.wait_for_slot, args=(b, 2), daemon=True)
        worker.start()
        until(lambda: b.doing == "Waiting for resources")
        if stop:
            b.control.stop()
        else:
            with team._lock:
                team._outcomes[1] = "Finished"
        worker.join(2)
        assert not worker.is_alive() and not b.doing and not a.control.stopped


def test_delayed_task_counter_reduces_research_without_blocking_the_ui(rig, monkeypatch):
    from jester_desktop.app import DesktopApp
    now = [50.0]
    monkeypatch.setattr(capacity.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: None)
    monkeypatch.setattr(capacity, "memory", lambda: (16 * capacity.GIB, 10 * capacity.GIB))
    guard = rig.background.admission
    fake = SimpleNamespace(session=rig, hud=SimpleNamespace(view=SimpleNamespace(), update=lambda: None))
    DesktopApp._tasks_changed(fake, now[0] - 0.1)
    assert guard.research_slots("auto") == 3
    with guard._lock:
        DesktopApp._tasks_changed(fake, now[0] - 1)
    assert not guard.reason
    DesktopApp._tasks_changed(fake, now[0] - 0.6)
    assert guard.research_slots("auto") == 1
    assert "window was slow" in guard.check("auto")
    now[0] += 11
    assert guard.research_slots("auto") == 3
    assert guard.research_slots("economy") == 1


def test_mac_cpu_ticks_release_the_host_port(monkeypatch):
    released = []

    def read(host, kind, ticks, count):
        assert (host, kind) == (17, 3)
        ticks[:] = [112, 30, 50, 4]
        return 0

    library = SimpleNamespace(mach_host_self=lambda: 17, host_statistics=read,
                              mach_port_deallocate=lambda task, host: released.append((task, host)))
    import ctypes
    fake = SimpleNamespace(CDLL=lambda _: library, byref=ctypes.byref, c_uint32=ctypes.c_uint32)
    monkeypatch.setattr(ctypes.c_uint32, "in_dll", lambda lib, name: 9)
    monkeypatch.setattr(capacity, "ctypes", fake)
    assert capacity._mac_ticks() == (50, 196)
    library.host_statistics = lambda *_: 1
    assert capacity._mac_ticks() is None
    assert released == [(9, 17), (9, 17)]


def test_first_reader_checks_memory_even_after_a_recent_cpu_check(monkeypatch):
    monkeypatch.setattr(capacity, "graphics", lambda: None)
    monkeypatch.setattr(capacity, "time", SimpleNamespace(monotonic=lambda: 100))
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: None)
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(capacity, "memory", lambda: (16*capacity.GIB, 6*capacity.GIB))
    guard = capacity.Admission()
    assert not guard.check("auto")
    assert guard.research_slots("auto") == 2


def test_linux_graphics_skips_sleeping_and_malformed_devices(tmp_path):
    for i, state, busy, used in [(0, "suspended", 100, 99), (1, "active", 80, 40), (2, "active", 110, 101),
                                  (3, "active", "bad", 20), (4, "active", 97, 92)]:
        d = tmp_path / f"card{i}" / "device"
        (d / "power").mkdir(parents=True)
        (d / "power" / "runtime_status").write_text(state)
        (d / "gpu_busy_percent").write_text(str(busy))
        (d / "mem_info_vram_used").write_text(str(used))
        (d / "mem_info_vram_total").write_text("100")
    assert capacity.linux_graphics(tmp_path) == (97, 92)
    (tmp_path / "card4/device/mem_info_vram_total").unlink()
    assert capacity.linux_graphics(tmp_path) == (80, 40)
    assert capacity.linux_graphics(tmp_path / "missing") is None


def test_only_during_research_graphics_pressure_cools_down_without_idle_timer(monkeypatch):
    now = [100.0]
    samples = [(97, 94), (65, 99), None]
    monkeypatch.setattr(capacity, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(capacity, "graphics", lambda: samples.pop(0))
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: None)
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(capacity, "memory", lambda: (16*capacity.GIB, 9*capacity.GIB))
    guard = capacity.Admission()
    assert not guard.check("auto", active=True)
    assert guard.research_slots("economy") == 1
    assert len(samples) == 3
    for _ in range(20):
        assert guard.research_slots("auto") == 1
    assert len(samples) == 2 and "GPU" in guard.check("auto")
    now[0] += 5
    assert guard.research_slots("auto") == 1
    now[0] += 6
    assert guard.research_slots("auto") == 3
    assert not samples


def test_slow_driver_read_does_not_block_gui_or_allow_extra_research(monkeypatch):
    import threading
    entered, finish = threading.Event(), threading.Event()
    guard = capacity.Admission()

    def driver():
        entered.set()
        assert finish.wait(3)
        return 97, 91

    monkeypatch.setattr(capacity, "graphics", driver)
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: None)
    monkeypatch.setattr(capacity, "memory", lambda: (16*capacity.GIB, 9*capacity.GIB))
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    reader = threading.Thread(target=guard.research_slots, args=("auto",))
    reader.start()
    try:
        assert entered.wait(2)
        assert not guard.check("auto")
        assert guard.research_slots("auto") == 1
    finally:
        finish.set()
        reader.join(3)
    assert "GPU" in guard.check("auto")
    assert "VRAM 91%" in guard.graphics_note


def test_second_lane_waits_before_first_model_call_and_recovers(rig, monkeypatch):
    import threading
    from test_background import PAIR, DONE, reply, until
    pc(monkeypatch)
    primary = rig.background
    pressure = threading.Event()
    pressure.set()
    release_first = threading.Event()
    seen = []

    def check(policy, *, active=False):
        return "Low available memory." if active and pressure.is_set() else ""

    def respond(req):
        goal = req.messages[-1].text
        seen.append(goal)
        if "check mail" in goal:
            assert release_first.wait(6)
        return reply(DONE)

    monkeypatch.setattr(primary.admission, "check", check)
    rig.router.provider("fake").responder = respond
    try:
        rig.submit(PAIR)
        until(lambda: primary.second and "Waiting for resources" in primary.second.doing and seen)
        assert len(seen) == 1 and "check mail" in seen[0]
        assert "Waiting for resources" in primary._swarm_status()[1]
        pressure.clear()
        until(lambda: len(seen) == 2)
        assert "read news" in seen[1] and primary.running
    finally:
        release_first.set()
    until(lambda: len(rig.told) == 2)
    assert len(seen) == 2


def test_second_lane_waits_for_a_first_one_that_is_still_starting(rig, monkeypatch):
    import threading
    from test_background import PAIR, DONE, reply, until
    pc(monkeypatch)
    primary = rig.background
    start, work, seen = threading.Event(), primary._work, []
    pressure = [True]

    def late():
        assert start.wait(6)
        work()

    def respond(req):
        seen.append(req.messages[-1].text)
        return reply(DONE)
    monkeypatch.setattr(primary, "_work", late)
    monkeypatch.setattr(primary.admission, "check", lambda policy, *, active=False: "Low available memory." if active and pressure[0] else "")
    rig.router.provider("fake").responder = respond
    try:
        rig.submit(PAIR)
        until(lambda: primary.second and "Waiting for resources" in primary.second.doing)
        assert not seen and not primary.current
    finally:
        start.set()
    until(lambda: len(rig.told) == 2)                    # the first one ends, so the second goes on, short of memory or not
    assert "check mail" in seen[0] and "read news" in seen[1]


def test_second_lane_wait_keeps_pause_stop_and_time_limit(rig, monkeypatch):
    import threading
    import time
    import pytest
    from jester_core.datatypes import DeviceLost
    from jester_core.loop import AgentControl
    from jester_desktop.background import Job
    from test_background import until
    primary = rig.background
    other = primary._second_lane()
    primary.current, primary.control = Job("first"), AgentControl()
    other.doing = "Checking a page"
    monkeypatch.setattr(primary.admission, "check", lambda *a, **kw: "Low battery")
    try:
        for interrupt in ("pause", "stop", "first paused", "first waiting", "first ended"):
            control = AgentControl()
            t = threading.Thread(target=other._wait_for_capacity, args=(control, time.monotonic()+6), daemon=True)
            t.start()
            until(lambda: "Low battery" in other.doing)
            if interrupt == "pause":
                control.pause()
            elif interrupt == "stop":
                control.stop()
            elif interrupt == "first paused":
                primary.control.pause()
            elif interrupt == "first waiting":
                primary.ui = SimpleNamespace(card={"prompt": "Approve?"})
            else:
                primary.current = None
            t.join(2)
            assert not t.is_alive() and other.doing == "Checking a page"
            assert control.paused == (interrupt == "pause")
            assert control.stopped == (interrupt == "stop")
            primary.control.resume()
            primary.ui = None
        primary.current = Job("another")
        with pytest.raises(DeviceLost, match="time limit"):
            other._wait_for_capacity(AgentControl(), time.monotonic()-1)
    finally:
        primary.current = primary.control = primary.ui = None


def test_mac_power_reads_only_internal_discharging_batteries_and_releases_copies(monkeypatch):
    from jester_desktop import mac_power
    sources = [{b"Type": b"UPS"}, {b"Type": b"InternalBattery", b"Power Source State": b"Battery Power",
                                b"Current Capacity": 1200, b"Max Capacity": 6000}]
    created, released = [], []

    def owned(value):
        created.append(value)
        return value

    def read(number, kind, target):
        assert kind == 4
        target._obj.value = number
        return True

    io = SimpleNamespace(IOPSCopyPowerSourcesInfo=lambda: owned("snapshot"),
                         IOPSCopyPowerSourcesList=lambda _: owned("list"),
                         IOPSGetPowerSourceDescription=lambda _, ref: sources[ref-1])
    cf = SimpleNamespace(CFArrayGetCount=lambda _: len(sources), CFArrayGetValueAtIndex=lambda _, i: i+1,
                         CFStringCreateWithCString=lambda _, key, enc: owned(key),
                         CFDictionaryGetValue=lambda d, k: d.get(k), CFEqual=lambda a, b: a == b,
                         CFGetTypeID=type, CFNumberGetTypeID=lambda: int, CFNumberGetValue=read,
                         CFRelease=released.append)
    monkeypatch.setattr(capacity, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(mac_power, "_api", lambda: (io, cf))
    for state, used, total, expected in [(b"Battery Power", 1200, 6000, 20), (b"AC Power", 1, 100, None),
                                         (None, 12, 100, None), (b"Battery Power", "3", 100, None),
                                         (b"Battery Power", 6, 0, None), (b"Battery Power", 101, 100, None),
                                         (b"Battery Power", 100, 100, 100)]:
        sources[-1].update({b"Power Source State": state, b"Current Capacity": used, b"Max Capacity": total})
        created.clear()
        released.clear()
        assert capacity.battery_percent() == expected
        assert released == created[::-1] and released[-2:] == ["list", "snapshot"]
    io.IOPSCopyPowerSourcesList = lambda _: None
    released.clear()
    assert capacity.battery_percent() is None
    assert released == ["snapshot"]


def test_bad_linux_battery_does_not_hide_another_supply(monkeypatch, tmp_path):
    monkeypatch.setattr(capacity, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(capacity, "Path", lambda _: tmp_path)
    for i, value in enumerate(["bad", "-3", "500", "10"]):
        supply = tmp_path / f"BAT{i}"
        supply.mkdir()
        (supply / "status").write_text("Discharging")
        (supply / "capacity").write_text(value)
        assert capacity.battery_percent() == (10 if i == 3 else None)
