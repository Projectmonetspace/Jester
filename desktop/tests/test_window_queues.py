import threading
from types import SimpleNamespace

import pytest

from jester_core.datatypes import DeviceLost
from jester_core.loop import AgentControl, TaskResult
from jester_core.usage import UsageTracker
from jester_desktop import native
from jester_desktop.background import Background, Job
from test_background import pc, rig, until  # noqa: F401


@pytest.fixture
def lanes(rig, monkeypatch):
    pc(monkeypatch)
    rig.cfg.browser.update(parallel_windows=True)
    mapping = {"A": (1, "Editor", "first"), "B": (2, "Calculator", "second"), "C": (3, "Editor", "third")}
    monkeypatch.setattr(native, "wanted", lambda text: mapping[text])
    monkeypatch.setattr(native, "_pid", lambda h: 100 + h % 2)
    started = []
    release = threading.Event()

    def run(self, job, control, approved):
        started.append((job.lane, job.window_pid, job.isolated))
        while not control.stop_event.wait(0.01) and not release.is_set():
            pass
        return TaskResult("", "stopped", "Stopped by you", False, 0, UsageTracker())

    monkeypatch.setattr(Background, "_one", run)
    yield rig.background, started
    release.set()
    rig.stop()
    until(lambda: all(bg._thread is None for bg in rig.background._lanes()))


def test_windows_in_separate_processes_and_scoped_pause(lanes):
    bg, started = lanes
    bg.handle("in the background, A")
    bg.handle("in the background, C")
    bg.handle("in the background, B")
    until(lambda: len(started) == 2)
    assert sorted(started) == [(1, 101, True), (2, 100, True)]
    assert [j.text for j in bg.queue] == ["third"]
    assert "Pausing" in bg.swarm_control("pause task two")
    assert bg.second.control.paused and not bg.control.paused
    assert "Paused" in bg.swarm_control("swarm status")
    assert "Resuming" in bg.swarm_control("resume task 2")
    bg.swarm_control("stop task 2")
    until(lambda: not bg.second.running)
    assert bg.running and not bg.control.stopped


@pytest.mark.parametrize("reason", ["economy", "pentium", "off"])
def test_serial_fallback(lanes, monkeypatch, reason):
    bg, started = lanes
    if reason == "economy":
        bg.session.cfg.browser["capacity"] = "economy"
    elif reason == "pentium":
        pc(monkeypatch, "pentium")
    else:
        bg.session.cfg.browser["parallel_windows"] = False
    bg.handle("in the background, A")
    bg.handle("in the background, B")
    until(lambda: started)
    assert len(started) == 1 and bg.second is None and len(bg.queue) == 1


def test_stale_window_and_no_shared_tools(rig, monkeypatch):
    monkeypatch.setattr(native, "_win", lambda: (SimpleNamespace(IsWindow=lambda h: True), None))
    monkeypatch.setattr(native, "_pid", lambda h: 17)
    job = Job("read", window=4, where="Editor", window_pid=17, isolated=True)
    dev, tools = rig.background._worker(job, AgentControl())
    assert tools is None
    monkeypatch.setattr(native, "_pid", lambda h: 49)
    assert not dev.perform({"action": "scroll"}, {}).ok
    assert not dev.observe().elements
    dev.show()
    with pytest.raises(DeviceLost):
        rig.background._worker(job, AgentControl())


def test_spoken_pause_keeps_target_even_with_a_busy_desktop(rig):
    from jester_desktop.listen import HandsFree
    seen = []
    hf = HandsFree(rig.cfg, on_command=seen.append, busy=lambda: True)
    assert hf.hear("Jester, pause task two", free=False) == "command"
    assert [str(x) for x in seen] == ["pause task two"]


def test_queued_windows_do_not_start_after_revocation(lanes):
    bg, started = lanes
    bg.handle("in the background, A")
    bg.handle("in the background, B")
    bg.handle("in the background, C")
    until(lambda: len(started) == 2)
    bg.session.cfg.browser["parallel_windows"] = False
    assert "Wait for task two" in bg.handle("in the background, B")
    bg.stop_current(bg.current)
    until(lambda: bg._thread is None)
    assert len(started) == 2 and bg.second.running
