"""Action suite: every device action in spec/actions.json works on every device that claims its platform, and
is refused by the others. Devices: the simulator, the desktop (input driver recorded) and ADB (fake adb)."""
from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest
from jester_core import spec
from jester_core.sim import SimDevice
from jester_desktop import a11y
from jester_desktop.android.adb import Adb
from jester_desktop.android.device import AdbDevice
from jester_desktop.capture import Monitor, ScreenMap
from jester_desktop.input import InjectionLog

ACTIONS = spec.actions()
# "wait" and "tool" are carried out by the loop itself; point, look, ask_user and done never reach a device.
DEVICE_ACTIONS = sorted(n for n, a in ACTIONS.items() if a["kind"] == "act" and n not in ("wait", "tool"))

SAMPLES = {
    "click": {}, "tap": {}, "long_press": {}, "drag": {}, "back": {}, "home": {}, "recents": {},
    "scroll": {"direction": "down"}, "swipe": {"direction": "up"}, "type": {"text": "hello world"},
    "hotkey": {"keys": ["ctrl", "s"]}, "open_app": {"name": "clock"},
}
POINTS = {"target": (300, 400), "from": (100, 200), "to": (500, 600)}


def sample(name: str) -> dict:
    return {"action": name, "reason": "test", **SAMPLES[name]}


def test_every_device_action_has_a_sample():
    assert set(DEVICE_ACTIONS) == set(SAMPLES)


# --------------------------------------------------------------------------- desktop

class RecordingInput:
    def __init__(self):
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        if name in ("click", "drag", "scroll", "hotkey", "type_text", "move", "release_all", "put_back"):
            return lambda *a, **k: self.calls.append((name, a, k))
        raise AttributeError(name)

    def position(self):
        return (5.0, 7.0)


def desktop(monkeypatch):
    from jester_desktop import device as dmod

    monkeypatch.setattr(dmod.time, "sleep", lambda s: None)
    monkeypatch.setattr(dmod.launcher, "open_app", lambda name, inp: (True, f"opened {name}"))
    d = dmod.DesktopDevice.__new__(dmod.DesktopDevice)
    d.cfg, d.a11y, d.link = {}, a11y.NoBackend(), None
    d.input = RecordingInput()
    d.injected, d.pointer, d.on_wait = InjectionLog(), "share", None
    d.map = ScreenMap(Monitor(1, 0, 0, 1920, 1080), 1920, 1080)
    return d


@pytest.mark.parametrize("name", DEVICE_ACTIONS)
def test_desktop(name, monkeypatch):
    d = desktop(monkeypatch)
    res = d.perform(sample(name), POINTS)
    if "desktop" in ACTIONS[name]["platforms"]:
        assert res.ok, res.error
        if name != "open_app":
            assert d.input.calls, f"{name} sent no input"
    else:
        assert not res.ok and not d.input.calls


def test_desktop_puts_your_pointer_back_after_clicking(monkeypatch):
    d = desktop(monkeypatch)
    assert d.perform({"action": "click", "target": {"element": 1}}, POINTS).ok
    assert [c[0] for c in d.input.calls] == ["click", "put_back"]
    assert d.input.calls[-1][1] == ((5.0, 7.0),)
    d.input.calls.clear()
    d.pointer = "stay"
    assert d.perform({"action": "click", "target": {"element": 1}}, POINTS).ok
    assert [c[0] for c in d.input.calls] == ["click"]


def test_the_pointer_stays_on_a_menu_while_it_is_open(monkeypatch):
    """Going back over the menu bar opened the menu under your pointer (Edit) in place of the one clicked (File)."""
    d = desktop(monkeypatch)
    at = [(5.0, 7.0)]
    d.input.position = lambda: at[0]
    d.input.click = lambda x, y, *a, **k: at.__setitem__(0, (float(x), float(y)))

    def did():
        calls, d.input.calls = [(c[0], c[1][0]) for c in d.input.calls if c[0] == "put_back"], []
        return calls
    click = {"action": "click", "target": {"element": 1}}
    d.capturer = SimpleNamespace(unlock=lambda: None)
    d._menus = [(290, 390, 40, 20)]                                    # File, around POINTS["target"]
    assert d.perform(click, POINTS).ok and did() == []                  # File
    assert d.perform(click, POINTS).ok and did() == []                  # Save As
    d._menus = []
    assert d.perform(click, POINTS).ok and did() == [("put_back", (5.0, 7.0))]   # to your place, not the menu's
    at[0] = (5.0, 7.0)
    assert d.perform({**click, "button": "right"}, POINTS).ok and did() == []    # a right click opens a menu too
    at[0] = (900.0, 50.0)                                               # you moved it: that's its place now
    assert d.perform(click, POINTS).ok and did() == [("put_back", (900.0, 50.0))]
    d._menus = [(290, 390, 40, 20)]
    at[0] = (5.0, 7.0)
    assert d.perform(click, POINTS).ok and did() == []
    d.end_task()
    assert did() == [("put_back", (5.0, 7.0))]


def test_desktop_waits_until_you_let_go(monkeypatch):
    d = desktop(monkeypatch)
    from jester_desktop import device as dmod
    shown = []
    d.on_wait = shown.append
    clock = [100.0]
    monkeypatch.setattr(dmod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(d.injected, "user_idle_s", lambda: 0.1 if clock[0] < 101 else 2.0)

    def sleep(s):
        clock[0] += 0.5
    monkeypatch.setattr(dmod.time, "sleep", sleep)
    assert d.perform({"action": "click", "target": {"element": 1}}, POINTS).ok
    assert shown == ["Waiting for you to let go of the mouse"] and clock[0] >= 101


def test_desktop_gives_up_if_you_never_let_go(monkeypatch):
    d = desktop(monkeypatch)
    from jester_desktop import device as dmod
    clock = [0.0]
    monkeypatch.setattr(dmod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(dmod.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + 1))
    monkeypatch.setattr(d.injected, "user_idle_s", lambda: 0.0)
    res = d.perform({"action": "type", "text": "hi"}, {})
    assert not res.ok and "user" in res.error and d.input.calls == []
    d.pointer = "strict"                       # strict never waits: your input pauses the task instead
    assert d.perform({"action": "type", "text": "hi"}, {}).ok


# --------------------------------------------------------------------------- Android over ADB

class FakeAdbRunner:
    def __init__(self):
        self.lines: list[str] = []

    def __call__(self, cmd, **kw):
        if "shell" in cmd:
            self.lines.append(cmd[cmd.index("shell") + 1])
        out = ""
        if any("query-activities" in c for c in cmd):
            out = "com.google.android.deskclock/com.android.deskclock.DeskClock\n"
        elif any("monkey" in c for c in cmd):
            out = "Events injected: 1"
        return subprocess.CompletedProcess(cmd, 0, out if kw.get("text") else out.encode(), "")


@pytest.mark.parametrize("name", DEVICE_ACTIONS)
def test_adb(name):
    r = FakeAdbRunner()
    d = AdbDevice(Adb("S", "/x/adb", runner=r))
    d.size = (1080, 2400)
    res = d.perform(sample(name), POINTS)
    if "android" in ACTIONS[name]["platforms"]:
        assert res.ok, res.error
        assert r.lines, f"{name} sent nothing to the phone"
    else:
        assert not res.ok and not r.lines
    d.close()


# --------------------------------------------------------------------------- simulator

@pytest.mark.parametrize("platform", ["desktop", "android"])
@pytest.mark.parametrize("name", DEVICE_ACTIONS)
def test_sim(name, platform):
    if platform not in ACTIONS[name]["platforms"]:
        pytest.skip("not an action of this platform")
    d = SimDevice(platform)
    if name == "type":
        d.current = "compose"
    assert d.perform(sample(name), POINTS).ok
