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
    ("Jester, could you minimize the Chrome window for me, please?", ("minimize", "chrome")),
    ("minimise File Explorer for me", ("minimize", "explorer")),
    ("minimize for me", None), ("minimize Chrome for me tomorrow", None),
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
    u.IsWindowVisible = lambda h: True
    u.IsWindowEnabled = lambda h: True
    u.IsIconic = lambda h: u.state.get(h) in (6, 7)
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
    assert u.sent == [(2, 7), (2, 3), (2, 9)]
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
        assert win[0].sent == ([] if blocked else [(2, 7)])
        assert not provider.requests
    finally:
        router.close()


def test_cancelled(win):
    assert not window_commands.run(("minimize", "explorer"), [], lambda: True).ok
    assert not win[0].sent


@pytest.mark.parametrize("chrome", ["Jester, minimize Chrome.", "Jester, minimize Chrome for me."])
def test_hands_free_two_consecutive_windows_commands(win, monkeypatch, chrome):
    from jester_desktop import device, runner
    from jester_desktop.listen import HandsFree
    from test_background import Hud
    from test_early import Computer

    class PC(Computer):
        window_command = DesktopDevice.window_command
        run_window_command = DesktopDevice.run_window_command

        def _wait_for_you(self, **kw):
            return True

    u, windows = win
    windows.append((4, "chrome", "Chrome"))
    monkeypatch.setattr(device, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    cfg = load(None)
    cfg.roles = {"planner": ["fake:m"]}
    fake = FakeProvider("fake", script=[])
    session = runner.Session(cfg, Hud(), device=PC(), router=Router(cfg, providers={"fake": fake}), resident=True)
    hf = HandsFree(cfg, on_command=session.submit)
    for command in (chrome, "Jester, minimize File Explorer."):
        hf.hear(command, called=True, free=False)
        session.wait(3)
        assert session.result.success and not fake.requests
    assert u.sent == [(4, 7), (2, 7)]
    session.stop()


@pytest.mark.parametrize("text", [
    "Minimize File Explorer, minimize Chrome, minimize ChatGPT.",
    "Jester, minimize File Explorer. Minimise Google Chrome. Minimize Chat GPT!",
    "minimize file explorer minimize chrome minimize chat g p t",
    "Minimize File Manager, Chrome and ChatGPT",
    "Minimize File Explorer, Chrome and ChatGPT for me, please.",
    "Jester, minimize Explorer. Jester, minimize Chrome.exe. Minimize ChatGPT.",
    "Minimize File Explorer and then minimize Chrome, and minimize ChatGPT app",
    "Minimize Explorer, minimize Chrome, minimize Chrome, minimize Chat-GPT",
])
def test_entire_minimize_list(text):
    assert window_commands.commands(text) == [("minimize", "explorer"), ("minimize", "chrome"), ("minimize", "chatgpt")]


@pytest.mark.parametrize("text", [
    "Minimize Chrome and open ChatGPT", "Don't minimize Chrome, minimize Explorer",
    "Minimize Chrome for me and send the report", "Minimize Chrome and ChatGPT for me later",
    "Minimize Chrome, no wait", "Minimize Chrome, don't minimize ChatGPT",
    "Minimize Chrome then minimize this window", "Minimize Chrome and search for ChatGPT",
    "How do I minimize Chrome and ChatGPT?", "Minimize Chrome or ChatGPT",
])
def test_no_partial_execution(text):
    assert window_commands.commands(text) is None


@pytest.mark.parametrize("missing,blocked", [(False, False), (True, False), (False, True)])
def test_no_planner_on_repeated_or_unavailable_windows(win, monkeypatch, tmp_path, missing, blocked):
    from jester_core import log
    from jester_desktop import device
    u, windows = win
    if not missing:
        windows.append((4, "chrome", "Chrome"))
    windows.append((5, "ChatGPT", "ChatGPT"))
    cfg = load(None, {"roles": {"planner": ["fake:m"]}, "safety": {"blocked_apps": ["chrome"] if blocked else []},
                      "log": {"dir": str(tmp_path)}})
    provider = FakeProvider("fake", script=[])
    dev = DesktopDevice.__new__(DesktopDevice)
    dev.pointer = "strict"
    dev.observe = lambda: pytest.fail("unexpected capture")
    dev.perform = lambda *args: pytest.fail("unexpected launch")
    router = Router(cfg, providers={"fake": provider})
    monkeypatch.setattr(device, "sys", SimpleNamespace(platform="win32"))
    try:
        agent = Agent(cfg, dev, router=router)
        task = "Minimize File Explorer, minimize Chrome, minimize ChatGPT."
        res = agent.run(task)
        assert res.success == (not missing and not blocked)
        expected = [(2, 7)] if missing or blocked else [(2, 7), (4, 7), (5, 7)]
        assert u.sent == expected
        res = agent.run("Minimize Chrome. Minimize Chat GPT.")
        assert res.success == (not missing and not blocked)
        assert u.sent == expected and not provider.requests
        actions = [r for r in log.read(res.log_dir) if r["kind"] == "action"]
        assert [r["action"]["name"] for r in actions] == (["chrome", "chatgpt"] if res.success else ["chrome"])
        if res.success:
            assert all(r["result"]["already"] for r in actions)
    finally:
        router.close()


def test_rapid_queued_commands_without_waiting_for_speech_responses(win, monkeypatch):
    import threading
    from jester_desktop import device, runner
    from jester_desktop.listen import HandsFree
    from test_background import Hud
    from test_early import Computer

    entered, release = threading.Event(), threading.Event()
    win[0].front = 2  # leave the foreground typing guard engaged

    class PC(Computer):
        window_command = DesktopDevice.window_command
        run_window_command = DesktopDevice.run_window_command

        def _wait_for_you(self, **kw):
            entered.set()
            return release.wait(4)

    u, windows = win
    windows.extend([(4, "chrome", "Chrome"), (5, "ChatGPT", "ChatGPT")])
    monkeypatch.setattr(device, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    cfg = load(None)
    cfg.roles = {"planner": ["fake:m"]}
    fake = FakeProvider("fake", script=[])
    session = runner.Session(cfg, Hud(), device=PC(), router=Router(cfg, providers={"fake": fake}), resident=True)
    hf = HandsFree(cfg, on_command=session.submit)
    try:
        hf.hear("Minimize File Explorer", free=True)
        assert entered.wait(3)
        hf.hear("Minimize Chrome, minimize Chat GPT.", free=True)
        hf.hear("Minimize Chrome. Minimize ChatGPT", free=True)
        assert len(session.queue) == 2
        release.set()
        assert session.wait(4).success
        assert u.sent == [(2, 6), (4, 7), (5, 7)]
        assert not fake.requests and not session.device.did
    finally:
        release.set()
        session.stop()


def test_minimize_batch_scans_once_skips_typing_wait_and_rejects_reused_handle(win, monkeypatch):
    u, windows = win
    windows.append((4, "chrome", "Chrome"))
    reads, waits, inventory = [], [], {}
    monkeypatch.setattr(native, "windows", lambda: reads.append(1) or windows)

    def run(name):
        return window_commands.run(("minimize", name), [], lambda: False, inventory=inventory,
                                   wait=lambda: waits.append(1) or False)

    assert run("explorer").ok
    assert run("chrome").ok
    assert not waits and reads == [1]
    assert not run("notepad").ok and waits == [1]
    monkeypatch.setattr(native, "_pid", lambda h: 500)
    assert not run("chrome").ok
    assert u.sent == [(2, 7), (4, 7)]
