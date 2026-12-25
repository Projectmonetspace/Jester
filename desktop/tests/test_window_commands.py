"""The user can manage windows without sending a prompt or a single pixel."""
from types import SimpleNamespace

import pytest
from jester_core.config import load
from jester_core.loop import Agent
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_desktop import native, window_commands
from jester_desktop.device import DesktopDevice


@pytest.mark.parametrize("text,expected", [
    ("Minimize File Explorer", ("minimize", "explorer")),
    ("please minimise the Explorer window.", ("minimize", "explorer")),
    ("Explorer ko minimize kar do", ("minimize", "explorer")),
    ("इस विंडो को मिनिमाइज़ करो", ("minimize", "")),
    ("maximize this window", ("maximize", "")),
    ("restore Notepad", ("restore", "notepad")),
    ("switch to Mozilla Firefox", ("focus", "firefox")),
    ("minimize Firefox and open Explorer", None),
    ("how to minimize File Explorer", None),
    ("restore files", None), ("close Firefox", None), ("open Firefox", None),
])
def test_parse(text, expected):
    assert window_commands.parse(text) == expected


@pytest.fixture
def win(monkeypatch):
    windows = [(1, "notepad", "Notes"), (2, "explorer", "Documents"), (3, "explorer", "Desktop")]
    u = SimpleNamespace(front=1, state={}, sent=[])
    u.GetForegroundWindow = lambda: u.front
    u.IsWindowEnabled = lambda h: True
    u.IsIconic = lambda h: u.state.get(h) == 6
    u.IsZoomed = lambda h: u.state.get(h) == 3
    u.SetForegroundWindow = lambda h: setattr(u, "front", h)

    def show(h, op):
        u.sent.append((h, op))
        u.state[h] = op
    u.ShowWindowAsync = show
    monkeypatch.setattr(native, "_win", lambda: (u, None))
    monkeypatch.setattr(native, "_class", lambda h: "Progman" if h == 3 else "CabinetWClass")
    monkeypatch.setattr(native, "_pid", lambda h: h + 101)
    monkeypatch.setattr(native, "windows", lambda: windows)
    return u, windows


def test_window_state_and_ambiguity(win):
    u, windows = win
    def run(op):
        return window_commands.run((op, "explorer"), [], lambda: False).ok
    for op in ("minimize", "minimize", "maximize", "restore", "focus"):
        assert run(op)
    assert u.sent == [(2, 6), (2, 3), (2, 9)]
    windows.append((4, "explorer", "Downloads"))
    u.front = 1
    assert not run("minimize")
    u.front = 4
    assert run("minimize") and u.sent[-1] == (4, 6)


@pytest.mark.parametrize("blocked", [[], ["notepad"], ["documents"]])
def test_real_loop_no_model_or_observation(win, monkeypatch, blocked):
    from jester_desktop import device
    cfg = load(None, {"roles": {"planner": ["fake:m"]}, "safety": {"blocked_apps": blocked}})
    provider = FakeProvider("fake", script=[])
    dev = DesktopDevice.__new__(DesktopDevice)
    dev.pointer = "strict"
    dev.observe = lambda: pytest.fail("screen capture")
    router = Router(cfg, providers={"fake": provider})
    agent = Agent(cfg, dev, router=router)
    agent.tools = SimpleNamespace(pick=lambda _: pytest.fail("tool discovery"))
    monkeypatch.setattr(device, "sys", SimpleNamespace(platform="win32"))
    try:
        res = agent.run("minimize File Explorer")
        assert res.success == (not blocked), res.summary
        assert res.verified == (not blocked)
        assert win[0].sent == ([] if blocked else [(2, 6)])
        assert not provider.requests
    finally:
        router.close()


def test_cancelled(win):
    assert not window_commands.run(("minimize", "explorer"), [], lambda: True).ok
    assert not win[0].sent
