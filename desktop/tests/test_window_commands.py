"""The user can manage windows without sending a prompt or a single pixel."""
from types import SimpleNamespace

import pytest
from jester_core.config import load
from jester_core.loop import Agent
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_desktop import launcher, native, window_commands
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


@pytest.fixture
def store(win, monkeypatch):
    u, windows = win
    windows += [(10, "ApplicationFrameHost", "Calculator"), (11, "ApplicationFrameHost", "Settings"), (12, "chrome", "Calculator - Search - Google Chrome")]
    asleep = set()
    monkeypatch.setattr(launcher, "_asleep", lambda h: h in asleep)
    u.asleep = asleep
    return u, windows


def test_a_store_program_is_found_by_the_name_you_see(store):
    """Codex was told "No open calculator window found" with the Calculator on the screen: it runs in ApplicationFrameHost."""
    u, windows = store
    got = window_commands.run(("minimize", "calculator"), [], lambda: False)
    assert got.ok and u.sent == [(10, 7)] and "Calculator" in got.data["summary"]
    assert native.called("ApplicationFrameHost", "Calculator") == "Calculator" and native.called("notepad", "a - Notepad") == "notepad"
    assert native.called("gnome-calculator gnome-calculator", "x") == "gnome-calculator" and native.called("Navigator firefox", "x") == "Navigator firefox"
    u.asleep.add(11)                                    # closed, though Windows still has its window
    assert not window_commands.run(("minimize", "settings"), [], lambda: False).ok
    windows[:] = [w for w in windows if w[0] != 10]
    assert not window_commands.run(("minimize", "calculator"), [], lambda: False).ok      # a page writes its title itself
    windows.append((13, "ApplicationFrameHost", "Calculator"))
    assert not window_commands.run(("minimize", "calculator"), ["calculator"], lambda: False).ok


def test_an_agent_gets_the_front_one_of_several(win, monkeypatch):
    """It can't be told to bring the right one to the front first: that is what it asked for."""
    from jester_desktop import device
    u, windows = win
    windows += [(4, "explorer", "Downloads"), (5, "explorer", "Pictures")]
    monkeypatch.setattr(device, "sys", SimpleNamespace(platform="win32"))
    dev = DesktopDevice.__new__(DesktopDevice)
    dev._wait_for_you = lambda **_: True
    control = SimpleNamespace(disturbed=False, paused=False, held=False, wait_hold=lambda: None)

    def do(op, app="File Explorer"):
        return dev.window(op, app, [], control)
    for hwnd in (2, 4, 5):
        got = do("minimize")
        assert got.ok and u.sent[-1] == (hwnd, 7) and "2 more" in got.data["summary"]
    assert do("minimize").data["already"]
    assert do("restore").ok and u.sent[-1] == (2, 9)
    assert "several" in do("close").error.lower()
    assert "show_desktop" in do("minimize", "Program Manager").error
    assert "jester_windows" in do("minimize", "Paint").error


@pytest.mark.parametrize("op,how,asked", [("minimize", 7, 0xF020), ("restore", 9, 0xF120), ("maximize", 3, 0xF030)])
def test_a_window_with_administrator_rights_is_asked_as_by_its_title_bar(win, monkeypatch, op, how, asked):
    """A real Windows ignores ShowWindowAsync for Task Manager, and lets its own title bar's request through."""
    u, _ = win
    posted = []

    def post(h, msg, what, _):
        posted.append((h, msg, what))
        u.state[h] = {0xF020: 7, 0xF120: 9, 0xF030: 3}[what]
    u.ShowWindowAsync = lambda *a: None
    u.PostMessageW = post
    u.state[1] = 7 if op == "restore" else 9
    monkeypatch.setattr(native, "above", lambda h: h == 1)
    got = window_commands.run((op, "notepad"), [], lambda: False)
    assert got.ok and posted == [(1, 0x112, asked)], got
    monkeypatch.setattr(native, "above", lambda h: False)
    u.state[1] = 7 if op == "restore" else 9
    assert not window_commands.run((op, "notepad"), [], lambda: False).ok and len(posted) == 1


def test_no_click_or_key_is_called_done_in_a_window_that_drops_them(win, monkeypatch):
    """Jester said "1 step done" for a click in a real Task Manager, where nothing had happened."""
    from jester_desktop import device
    dev = DesktopDevice.__new__(DesktopDevice)
    sent = []
    dev.seen, dev._refs, dev.page, dev.pointer, dev.link = SimpleNamespace(clear=lambda: None), {}, None, "own", None
    dev._wait_for_you = lambda **_: True
    dev._pt = lambda points, key: points[key]
    dev.injected = dev.on_hands = None
    dev.input = SimpleNamespace(hotkey=sent.append, click=lambda *a, **k: sent.append(a))
    dev._on_it = lambda points, ref: points["target"]
    asked = []
    monkeypatch.setattr(device.native, "barred", lambda at=None: asked.append(at) or "Taskmgr " + native.ABOVE)
    for action, points in (({"action": "click", "target": {}}, {"target": (5, 6)}), ({"action": "hotkey", "keys": ["tab"]}, {}), ({"action": "drag"}, {"from": (1, 2), "to": (3, 4)})):
        got = dev.perform(action, points)
        assert not got.ok and "administrator rights" in got.error
    assert asked == [(5, 6), None, (1, 2)] and not sent
    monkeypatch.setattr(device.native, "barred", lambda at=None: "")
    assert dev.perform({"action": "hotkey", "keys": ["tab"]}, {}).ok and sent == [["tab"]]


@pytest.mark.parametrize("blocked", [[], ["notes"]])
def test_show_desktop(store, monkeypatch, blocked):
    import os
    u, windows = store
    kinds = {3: "Progman", 20: "Shell_TrayWnd"}
    monkeypatch.setattr(native, "_class", lambda h: kinds.get(h, "Window"))
    monkeypatch.setattr(native, "_pid", lambda h: os.getpid() if h in (30, 31) else h + 101)
    names = {h: (a, t) for h, a, t in windows} | {20: ("explorer", ""), 21: ("tool", "Palette"), 22: ("notepad", "Save as"), 30: ("python", "Jester"),
                                                 31: ("python", "Jester · Codex")}
    monkeypatch.setattr(native, "named", names.get)
    monkeypatch.setattr(native, "_top_level", lambda: list(names))
    u.asleep.add(11)
    u.state[2] = 6
    u.IsWindow = lambda h: True
    u.GetWindow = lambda h, _: 1 if h == 22 else 0                                          # belongs to the Notepad window
    u.GetWindowLongW = lambda h, i: (0x80 if h == 21 else 0) if i == -20 else 0 if h == 31 else 0x20000
    raised = []
    monkeypatch.setattr(launcher, "_front_windows", lambda h: raised.append(h) or setattr(u, "front", h))
    got = window_commands.show_desktop(blocked, lambda: False, limit=0.05)
    if blocked:
        assert not got.ok and "2 stay open" in got.error and (1, 7) not in u.sent and (12, 7) not in u.sent and not raised
    else:
        # Not the taskbar, a palette, what is minimized or asleep, nor a question of Jester's that waits for you.
        assert got.ok and sorted(h for h, _ in u.sent) == [1, 10, 12, 30] and raised == [3]
        assert "4 windows" in got.data["summary"]
        assert "desktop is in front" in got.data["summary"]
        assert window_commands.show_desktop([], lambda: False, limit=0.05).data["already"]
        monkeypatch.setattr(launcher, "_front_windows", lambda h: setattr(u, "front", 22))           # a real Windows 11 kept a dialog there
        assert "still in front" in window_commands.show_desktop([], lambda: False, limit=0.05).data["summary"]
    sent = len(u.sent)
    assert not window_commands.show_desktop([], lambda: True).ok and len(u.sent) == sent


@pytest.mark.parametrize("action", [{"action": "click", "target": {"x": 0.5, "y": 0.5}}, {"action": "scroll", "direction": "down", "target": {"x": 0.5, "y": 0.5}},
                                    {"action": "drag", "from": {"x": 0.1, "y": 0.1}, "to": {"x": 0.5, "y": 0.5}}])
def test_nobody_but_you_clicks_in_jesters_own_windows(monkeypatch, action):
    """Also where that window isn't the one in front: a question to you, seen as a black area, has its Yes at a place that can be guessed."""
    from jester_desktop import device
    dev = DesktopDevice.__new__(DesktopDevice)
    dev.seen, dev._refs, dev.page, dev.pointer, dev.link = SimpleNamespace(clear=lambda: None), {}, None, "own", None
    dev._wait_for_you = lambda **_: True
    dev._pt = lambda points, key: points[key]
    dev.injected = dev.on_hands = None
    dev._perform = lambda *a: pytest.fail("clicked")
    monkeypatch.setattr(device.launcher, "mine_at", lambda x, y: (x, y) == (500, 500))
    got = dev.perform(action, {"from": (100, 100), "to": (500, 500)} if action["action"] == "drag" else {"target": (500, 500)})
    assert not got.ok and "only for the user" in got.error
