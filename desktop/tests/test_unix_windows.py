"""Local commands on macOS and Linux. No real user's windows are targeted."""
import os
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from jester_desktop import capacity, device, unix_windows as uw, window_commands


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_shortcuts_and_hardware(monkeypatch, platform):
    system = SimpleNamespace(platform=platform)
    monkeypatch.setattr(device, "sys", system)
    parse = lambda text: device.DesktopDevice.window_command(None, text)
    for phrase in window_commands.spoken(platform):
        assert parse(phrase)
    assert parse("Jester, minimize files, Chrome, Chat GPT, Chrome") == [
        ("minimize", "explorer"), ("minimize", "chrome"), ("minimize", "chatgpt")]
    assert parse("minimize chrome and open mail") is None
    assert parse("Jester, restore the Firefox window.") == [("restore", "firefox")]
    assert parse("Restore the Google Chrome window, please") == [("restore", "chrome")]
    for unsafe in ("restore files", "restore Chrome", "restore previous window", "restore window",
                   "restore Chrome window and open Gmail", "don't restore Chrome window",
                   "minimize Firefox then restore Chrome window", "restore my backup window"):
        assert parse(unsafe) is None
    monkeypatch.setattr(capacity, "sys", system)
    monkeypatch.setattr(capacity, "processor", lambda: "core")
    monkeypatch.setattr(capacity, "logical_processors", lambda: 8)
    monkeypatch.setattr(capacity, "memory", lambda: (8 * capacity.GIB, 4 * capacity.GIB))
    assert not capacity.swarm_problem() and not capacity.early_problem()
    monkeypatch.setattr(capacity, "memory", lambda: (8 * capacity.GIB, 2 * capacity.GIB))
    assert "3 GiB" in capacity.swarm_problem()
    monkeypatch.setattr(capacity, "processor", lambda: "intel pentium")
    assert "Pentium" in capacity.swarm_problem() and "Pentium" in capacity.early_problem()


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="Unix host")
def test_capacity_on_host():
    assert capacity.processor() and capacity.logical_processors() > 0
    total, available = capacity.memory()
    assert 0 <= available <= total and total > 0


def test_wayland(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.delenv("JESTER_VIRTUAL", raising=False)
    assert "Wayland" in uw._x11("chrome", [], lambda: False).error


def test_ax(monkeypatch):
    windows = {1: ["a"], 2: ["b"], 3: ["c"]}
    minimized = []
    apps = [SimpleNamespace(isHidden=lambda: False, localizedName=lambda s=s: s, processIdentifier=lambda n=n: n, activationPolicy=lambda: 0)
            for n, s in enumerate(["Finder", "Google Chrome", "ChatGPT"], 1)]
    workspace = SimpleNamespace(frontmostApplication=lambda: apps[0], runningApplications=lambda: apps)
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace)))

    def read(obj, key, _):
        if key == "AXWindows":
            return 0, windows[obj]
        if key == "AXFocusedWindow":
            return 0, windows[obj][0]
        if key == "AXMinimized":
            return 0, obj in minimized
        return 0, "Title"

    def write(obj, key, value):
        assert key == "AXMinimized"
        if value:
            minimized.append(obj)
        else:
            minimized.remove(obj)
        return 0

    ax = SimpleNamespace(AXIsProcessTrusted=lambda: True, AXUIElementCreateApplication=lambda pid: pid,
                         AXUIElementGetPid=lambda w, _: (0, next(k for k, v in windows.items() if w in v)),
                         AXUIElementCopyAttributeValue=read, AXUIElementSetAttributeValue=write)
    monkeypatch.setitem(sys.modules, "ApplicationServices", ax)
    assert not uw._mac("finder", ["finder"], lambda: False).ok
    assert not uw._mac("chrome", ["private.site"], lambda: False).ok
    assert not uw._mac("finder", [], lambda: True).ok
    assert not uw._mac("safari", [], lambda: False).ok
    windows[2].append("d")
    assert not uw._mac("chrome", [], lambda: False).ok
    windows[2].pop()
    assert not minimized
    for repeat in (False, True):
        for _, app in window_commands.commands("minimize Finder, Chrome and Chat GPT", unix=True):
            res = uw._mac(app, [], lambda: False)
            assert res.ok and res.data.get("already", False) == repeat
    assert minimized == ["a", "b", "c"]
    assert not uw._mac("chrome", [], lambda: True, op="restore").ok
    assert not uw._mac("chrome", ["private.site"], lambda: False, op="restore").ok
    windows[2].append("d")
    assert not uw._mac("chrome", [], lambda: False, op="restore").ok
    windows[2].pop()
    assert minimized == ["a", "b", "c"]
    assert uw._mac("chrome", [], lambda: False, op="restore").ok
    assert uw._mac("chrome", [], lambda: False, op="restore").data.get("already")
    assert minimized == ["a", "c"]
    ax.AXIsProcessTrusted = lambda: False
    assert "Accessibility" in uw._mac("finder", [], lambda: False).error


@pytest.mark.parametrize("op", ["focus", "restore"])
def test_a_hidden_mac_program_comes_back(monkeypatch, op):
    """After "show the desktop" a real Mac once refused to bring the Calculator back: activateWithOptions said no, and nothing else was tried."""
    state = SimpleNamespace(front=1, hidden=True, asked=0)

    def app(name, pid):
        return SimpleNamespace(localizedName=lambda: name, processIdentifier=lambda: pid, activationPolicy=lambda: 0, isHidden=lambda: pid == 2 and state.hidden,
                               unhide=lambda: setattr(state, "hidden", False), activateWithOptions_=lambda _: False)
    apps = [app("Finder", 1), app("Calculator", 2)]
    workspace = SimpleNamespace(runningApplications=lambda: apps)
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace)))
    from jester_desktop.a11y import ax as reader
    monkeypatch.setattr(reader, "front_app", lambda: apps[state.front - 1])

    def read(obj, key, _):
        return 0, {"AXWindows": ["calc"] if obj == 2 else [], "AXMinimized": False, "AXMain": True}.get(key)

    def write(obj, key, value):
        if key == "AXFrontmost":
            state.asked += 1
            if state.asked == 2 and not state.hidden:         # the first time it doesn't take it yet
                state.front = obj
        return 0
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXIsProcessTrusted=lambda: True, AXUIElementCreateApplication=lambda pid: pid, AXUIElementCopyAttributeValue=read, AXUIElementSetAttributeValue=write,
        AXUIElementPerformAction=lambda *_: 0, AXUIElementGetPid=lambda *_: (0, 2)))
    got = uw._mac("calculator", [], lambda: False, op=op)
    assert got.ok and not got.data.get("already") and not state.hidden and (op == "restore" or state.front == 2), got
    if op == "focus":
        state.front, state.hidden, state.asked = 1, True, 5
        assert not uw._mac("calculator", [], lambda: state.asked > 5, op=op).ok and state.asked == 6        # Stop ends it


def test_mac_desktop(monkeypatch):
    """On a real Mac one of three stayed: hiding the front program brings up the next, which was hidden a moment before."""
    shown, asked = [], []

    class App:
        def __init__(self, name, pid, policy=0):
            self.name, self.pid, self.policy = name, pid, policy
            self.hidden = False
            shown.append(self)
        localizedName = lambda self: self.name                              # noqa: E731
        bundleIdentifier = lambda self: "com.apple." + self.name.lower()    # noqa: E731
        processIdentifier = lambda self: self.pid                           # noqa: E731
        activationPolicy = lambda self: self.policy                         # noqa: E731
        isHidden = lambda self: self.hidden                                 # noqa: E731
        isTerminated = lambda self: False                                   # noqa: E731

        def hide(self):
            asked.append(self.name)
            self.hidden = True
            if asked == ["Calculator", "TextEdit"]:
                calc.hidden = False
    App("Finder", 1)
    calc, _, mine, _ = App("Calculator", 2), App("TextEdit", 3), App("Jester", os.getpid()), App("Agent", 5, policy=1)
    workspace = SimpleNamespace(runningApplications=lambda: shown)
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace)))
    monkeypatch.setattr(uw.sys, "platform", "darwin")
    assert not uw.show_desktop(["calculator"], lambda: False, limit=0.05).ok and "Calculator" not in asked
    for app in shown:
        app.hidden = False
    asked.clear()
    got = uw.show_desktop([], lambda: False)
    assert got.ok and "3 programs hidden" in got.data["summary"] and asked == ["Calculator", "TextEdit", "Finder", "Calculator"] and not mine.hidden


@pytest.mark.skipif(sys.platform != "linux" or not os.getenv("DISPLAY") or not shutil.which("openbox"),
                    reason="needs openbox on X11")
def test_x11_window_state(monkeypatch):
    from Xlib import X, Xutil
    from Xlib.display import Display

    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    d = Display()
    root = d.screen().root
    handles = []
    wm = subprocess.Popen(["openbox", "--sm-disable"], stderr=subprocess.DEVNULL)
    try:
        for name in ("JesterTestFiles", "JesterTestBrowser", "JesterTestChat"):
            w = root.create_window(0, 0, 120, 80, 0, X.CopyFromParent, X.InputOutput, X.CopyFromParent)
            w.set_wm_class(name.lower(), name)
            w.set_wm_name(name)
            w.set_wm_protocols([d.intern_atom("WM_DELETE_WINDOW")])
            w.map()
            handles.append(w)
        d.sync()
        end = time.monotonic() + 8
        while time.monotonic() < end:
            ids = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST_STACKING"), X.AnyPropertyType)
            if ids and all(w.id in ids.value and w.get_wm_state() for w in handles):
                break
            time.sleep(0.05)
        else:
            pytest.fail("Openbox did not manage the test windows")
        text = "Minimize JesterTestFiles, minimize JesterTestBrowser, minimize JesterTestChat"
        assert not uw._x11("jestertestfiles", ["jestertestfiles"], lambda: False).ok
        for repeat in (False, True):
            start = time.monotonic()
            items = window_commands.commands(text, unix=True)
            assert len(items) == 3
            for _, app in items:
                result = uw._x11(app, [], lambda: False)
                assert result.ok, result.error
                assert result.data.get("already", False) == repeat
            print(f"Three windows, repeat={repeat}: {(time.monotonic() - start)*1000:.1f} ms")
            assert all(w.get_wm_state().state == Xutil.IconicState for w in handles)
        assert not uw._x11("jestertestbrowser", [], lambda: True, op="restore").ok
        for repeat in (False, True):
            result = uw.run(("restore", "jestertestbrowser"), [], lambda: False)
            assert result.ok, result.error
            assert result.data.get("already", False) == repeat
            assert [w.get_wm_state().state for w in handles] == [
                Xutil.IconicState, Xutil.NormalState, Xutil.IconicState]

        def told(op, name, ok=True, **data):
            got = uw.run((op, name), [], lambda: False)
            assert got.ok == ok and got.data.get("already", False) == data.get("already", False), got
            return got

        def size():
            return d.create_resource_object("window", handles[1].id).get_geometry().width

        told("maximize", "jestertestbrowser")
        d.sync()
        assert size() > 600
        told("maximize", "jestertestbrowser", already=True)
        told("focus", "jestertestfiles")                    # it was minimized: now it is there and in front
        front = root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType).value[0]
        assert front == handles[0].id and handles[0].get_wm_state().state == Xutil.NormalState
        told("focus", "jestertestfiles", already=True)
        told("minimize", "x jestertestbrowser")             # as jester_windows names it where the two names differ
        got = uw.show_desktop([], lambda: False)
        assert got.ok and "desktop" in got.data["summary"], got
        d.sync()
        assert root.get_full_property(d.intern_atom("_NET_SHOWING_DESKTOP"), X.AnyPropertyType).value[0] == 1
        assert uw.show_desktop([], lambda: False).data["already"]
        assert not uw.show_desktop(["jestertestchat"], lambda: False).ok
        told("focus", "jestertestfiles")
        monkeypatch.setattr(uw, "CLOSE_S", 0.3)
        # These windows never answer a polite request to close, as a program that asks "Save changes?" doesn't.
        assert "still open" in told("close", "jestertestfiles", ok=False).error
        told("close", "nothinglikethis", ok=False)
    finally:
        d.close()
        wm.terminate()
        wm.wait(timeout=5)


@pytest.mark.skipif(not sys.platform.startswith("linux") or not os.environ.get("DISPLAY") or os.environ.get("QT_QPA_PLATFORM") == "offscreen", reason="X11")
def test_a_place_on_jesters_own_window_is_known():
    """An agent sees them painted black. It must not press Yes there by guessing where it is."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton, QWidget

    from jester_desktop.app import ensure_qapp
    from jester_desktop.launcher import mine_at
    app = ensure_qapp()
    other = subprocess.Popen([sys.executable, "-c", "from Xlib import X, display; import time; d = display.Display(); s = d.screen();"
                              "w = s.root.create_window(400, 100, 200, 200, 0, s.root_depth, override_redirect=True); w.map(); d.sync(); print(1, flush=True); time.sleep(60)"],
                             stdout=subprocess.PIPE)
    try:
        other.stdout.readline()
        mine, glass = QWidget(), QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.X11BypassWindowManagerHint)
        QPushButton("Yes", mine).setGeometry(20, 20, 100, 40)
        mine.setGeometry(50, 100, 200, 200)
        glass.setGeometry(400, 100, 200, 200)
        for w in (mine, glass):
            w.show()
        end = time.monotonic() + 5
        while time.monotonic() < end and not mine_at(100, 140):
            app.processEvents()
        ratio = mine.devicePixelRatioF()
        assert ratio == 1 and mine_at(100, 140) and mine_at(240, 290)
        assert not mine_at(700, 500) and not mine_at(500, 200)            # the desktop; another program's, under a pane of Jester's that lets clicks through
    finally:
        other.kill()
