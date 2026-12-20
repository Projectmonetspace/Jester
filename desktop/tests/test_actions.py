"""Action suite: every device action in spec/actions.json works on every device that claims its platform, and
is refused by the others. Devices: the simulator, the desktop (input driver recorded) and ADB (fake adb)."""
from __future__ import annotations

import subprocess

import pytest
from jester_core import spec
from jester_core.sim import SimDevice
from jester_desktop import a11y
from jester_desktop.android.adb import Adb
from jester_desktop.android.device import AdbDevice
from jester_desktop.capture import Monitor, ScreenMap

ACTIONS = spec.actions()
# "wait" is carried out by the loop itself; point, look, ask_user and done never reach a device.
DEVICE_ACTIONS = sorted(n for n, a in ACTIONS.items() if a["kind"] == "act" and n != "wait")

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
        if name in ("click", "drag", "scroll", "hotkey", "type_text", "move", "release_all"):
            return lambda *a, **k: self.calls.append((name, a, k))
        raise AttributeError(name)


def desktop(monkeypatch):
    from jester_desktop import device as dmod

    monkeypatch.setattr(dmod.time, "sleep", lambda s: None)
    monkeypatch.setattr(dmod.launcher, "open_app", lambda name, inp: (True, f"opened {name}"))
    d = dmod.DesktopDevice.__new__(dmod.DesktopDevice)
    d.cfg, d.a11y, d.link = {}, a11y.NoBackend(), None
    d.input = RecordingInput()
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
