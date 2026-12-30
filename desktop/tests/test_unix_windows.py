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
    apps = [SimpleNamespace(localizedName=lambda s=s: s, processIdentifier=lambda n=n: n, activationPolicy=lambda: 0)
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
    assert not uw._mac("chrome", [], lambda: True, restore=True).ok
    assert not uw._mac("chrome", ["private.site"], lambda: False, restore=True).ok
    windows[2].append("d")
    assert not uw._mac("chrome", [], lambda: False, restore=True).ok
    windows[2].pop()
    assert minimized == ["a", "b", "c"]
    assert uw._mac("chrome", [], lambda: False, restore=True).ok
    assert uw._mac("chrome", [], lambda: False, restore=True).data.get("already")
    assert minimized == ["a", "c"]
    ax.AXIsProcessTrusted = lambda: False
    assert "Accessibility" in uw._mac("finder", [], lambda: False).error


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
        assert not uw._x11("jestertestbrowser", [], lambda: True, restore=True).ok
        for repeat in (False, True):
            result = uw.run(("restore", "jestertestbrowser"), [], lambda: False)
            assert result.ok, result.error
            assert result.data.get("already", False) == repeat
            assert [w.get_wm_state().state for w in handles] == [
                Xutil.IconicState, Xutil.NormalState, Xutil.IconicState]
    finally:
        d.close()
        wm.terminate()
        wm.wait(timeout=5)
