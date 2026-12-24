"""The ADB backend with a fake adb: no phone needed. Fixtures are real uiautomator dumps from an emulator."""
from __future__ import annotations

import io
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from jester_core.loop import AgentControl
from jester_desktop.android import tree
from jester_desktop.android.adb import (
    Adb,
    AdbError,
    DeviceInfo,
    parse_devices,
    pick_device,
    remote,
)
from jester_desktop.android.device import AdbDevice, _type_lines, resolve_app
from jester_desktop.android.watch import Watcher, parse
from jester_desktop.cli import AdbInteraction, shorthand
from PIL import Image

FIX = Path(__file__).parent / "fixtures" / "android"


def png(w: int = 1080, h: int = 2280) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "PNG")
    return buf.getvalue()


class FakeRunner:
    """Stands in for subprocess.run: records every adb call and answers by the device command."""

    def __init__(self, answers: dict[str, object] | None = None):
        self.calls: list[list[str]] = []
        self.kwargs: list[dict] = []
        self.answers = answers or {}

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        self.kwargs.append(kw)
        line = " ".join(cmd[cmd.index("shell") + 1:] if "shell" in cmd else cmd[3:] if "exec-out" in cmd else cmd)
        out: object = ""
        for key, val in self.answers.items():
            if key in line:
                out = val
                break
        if isinstance(out, Exception):
            raise out
        if not kw.get("text") and isinstance(out, str):
            out = out.encode()
        return subprocess.CompletedProcess(cmd, 0, out, "" if kw.get("text") else b"")

    def device_lines(self) -> list[str]:
        """The command lines sent to the device's shell."""
        return [c[c.index("shell") + 1] for c in self.calls if "shell" in c]


def make(answers: dict[str, object] | None = None) -> tuple[Adb, FakeRunner]:
    r = FakeRunner(answers)
    return Adb("SER1", "/x/adb", runner=r), r


# ----------------------------------------------------------------------------- adb transport

def test_parse_devices():
    out = ("List of devices attached\n"
           "emulator-5554          device product:sdk_gphone_x86_64 model:sdk_gphone_x86_64 device:generic\n"
           "R58N123ABC             unauthorized usb:1-1 transport_id:3\n"
           "* daemon started successfully\n")
    d = parse_devices(out)
    assert [(x.serial, x.state, x.model) for x in d] == [
        ("emulator-5554", "device", "sdk gphone x86 64"), ("R58N123ABC", "unauthorized", "")]
    assert d[0].ready and not d[1].ready


def test_pick_device():
    one = [DeviceInfo("A", "device", "Pixel")]
    assert pick_device(one) == ("A", "")
    assert pick_device([])[0] is None and "USB debugging" in pick_device([])[1]
    two = one + [DeviceInfo("B", "device")]
    serial, msg = pick_device(two)
    assert serial is None and "--serial" in msg and "B" in msg
    assert pick_device(two, "B") == ("B", "")
    assert pick_device(two, "C")[0] is None
    serial, msg = pick_device([DeviceInfo("U", "unauthorized")])
    assert serial is None and "Allow" in msg
    serial, msg = pick_device([DeviceInfo("O", "offline")])
    assert serial is None and "offline" in msg
    # an unauthorized phone next to a ready one doesn't block
    assert pick_device([DeviceInfo("U", "unauthorized"), DeviceInfo("A", "device")]) == ("A", "")


@pytest.mark.parametrize("arg", ["hello", "it's", "$(reboot)", "a; rm -rf /", "`id`", "x && y", "50%", "\"q\""])
def test_remote_quotes_every_argument(arg):
    assert shlex.split(remote("input", "text", arg)) == ["input", "text", arg]


def test_shell_quotes_and_detaches_stdin():
    adb, r = make()
    adb.shell("input", "text", "a; reboot")
    assert r.calls[0][:4] == ["/x/adb", "-s", "SER1", "shell"]
    assert shlex.split(r.calls[0][4]) == ["input", "text", "a; reboot"]
    assert r.kwargs[0]["stdin"] is subprocess.DEVNULL  # adb shell would forward the person's keystrokes


def test_timeouts_scale_for_slow_devices(monkeypatch):
    monkeypatch.setenv("JESTER_ADB_SLOW", "10")
    adb, r = make()
    adb.shell("true", timeout=3)
    assert r.kwargs[0]["timeout"] == 30


def test_timeout_becomes_adb_error():
    adb, _ = make({"getprop": subprocess.TimeoutExpired("adb", 1)})
    with pytest.raises(AdbError, match="timed out"):
        adb.prop("ro.product.model")


def test_screencap_needs_png():
    adb, _ = make({"screencap": png(10, 10)})
    assert adb.screencap().startswith(b"\x89PNG")
    adb, _ = make({"screencap": b"error: no display"})
    with pytest.raises(AdbError):
        adb.screencap()


def test_dump_ui_trims_trailer():
    xml = (FIX / "home.xml").read_text().strip()
    adb, _ = make({"uiautomator dump": xml + "UI hierchary dumped to: /dev/tty"})
    assert adb.dump_ui() == xml


# ----------------------------------------------------------------------------- tree

def test_tree_home_screen():
    t = tree.parse((FIX / "home.xml").read_text())
    assert t.app == "com.google.android.apps.nexuslauncher"
    search = next(e for e in t.elements if e.label() == "Search")
    assert search.role == "button" and search.clickable
    assert search.bounds == (52.0, 1945.0, 976.0, 154.0)
    assert [e.id for e in t.elements] == list(range(1, len(t.elements) + 1))


def test_tree_form_fields():
    t = tree.parse((FIX / "contact_new.xml").read_text())
    assert t.app == "com.android.contacts"
    fields = [e for e in t.elements if e.editable]
    assert len(fields) == 4 and all(e.role == "text_field" for e in fields)
    first = fields[0]
    assert first.focused and first.label() == "First name"
    assert next(e for e in t.elements if e.label() == "SAVE").role == "button"


def node(cls: str, bounds: str = "[0,0][100,100]", pkg: str = "com.example", **attrs: str) -> str:
    a = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return f'<node class="{cls}" package="{pkg}" bounds="{bounds}" {a}>'


def test_tree_password_hint_and_systemui():
    xml = ("<?xml version='1.0' ?><hierarchy>"
           + node("android.widget.FrameLayout", pkg="com.android.systemui")
           + node("android.widget.TextView", text="12:30") + "</node></node>"
           + node("android.widget.FrameLayout")
           + node("android.widget.EditText", text="hunter2", password="true", hint="Password") + "</node>"
           + node("android.widget.EditText", "[0,100][100,200]", text="Search", hint="Search") + "</node>"
           + node("android.widget.LinearLayout", "[0,200][100,300]", clickable="true")
           + node("android.widget.TextView", "[0,200][100,250]", text="Wi-Fi") + "</node>"
           + node("android.widget.TextView", "[0,250][100,300]", text="Connected") + "</node></node>"
           + "</node></hierarchy>")
    t = tree.parse(xml)
    assert t.app == "com.example"
    assert all(e.label() != "12:30" for e in t.elements)  # status bar skipped
    pw = next(e for e in t.elements if e.password)
    assert pw.value == "" and pw.name == "Password"  # a password is never read back
    assert pw.filled                                 # only that there is one
    for text, hint, filled in (("", "PIN", False), ("PIN", "PIN", False), ("••••", "PIN", True), ("••••", "", True),
                               ("Enter PIN", "", False)):       # an older phone gives the hint as text, and doesn't say so
        one = tree.parse("<?xml version='1.0' ?><hierarchy>" + node("android.widget.EditText", text=text, password="true", hint=hint)
                         + "</node></hierarchy>")
        assert one.elements[0].filled is filled, (text, hint)
    search = next(e for e in t.elements if e.name == "Search")
    assert search.value == ""  # the hint is not typed text
    row = next(e for e in t.elements if e.clickable and not e.editable)
    assert row.label() == "Wi-Fi · Connected"  # an unlabelled row takes its children's text


def test_tree_rejects_dtd():
    with pytest.raises(ValueError):
        tree.parse('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><hierarchy/>')


# ----------------------------------------------------------------------------- typing

def test_type_lines_spaces_and_newlines():
    assert _type_lines("hello world") == ["input text hello%sworld"]
    assert _type_lines("a\n\nb") == ["input text a", "input keyevent 66", "input keyevent 66", "input text b"]


def test_type_lines_literal_percent_goes_word_by_word():
    assert _type_lines("50% off") == ["input text 50%", "input keyevent 62", "input text off"]


@pytest.mark.parametrize("text", ["$(reboot)", "a;reboot", "`id`", "it's", "x|y"])
def test_type_lines_cannot_inject(text):
    (line,) = _type_lines(text)
    assert shlex.split(line) == ["input", "text", text]


# ----------------------------------------------------------------------------- device

def device(answers: dict[str, object] | None = None) -> tuple[AdbDevice, FakeRunner]:
    base = {"screencap": png(), "uiautomator dump": (FIX / "contact_new.xml").read_text()}
    adb, r = make({**base, **(answers or {})})
    return AdbDevice(adb), r


def test_observe():
    d, _ = device()
    o = d.observe()
    assert (o.width, o.height, o.platform) == (1080, 2280, "android")
    assert o.app == "com.android.contacts" and o.a11y_available and len(o.elements) > 10
    d.close()


def test_observe_without_tree_still_sees():
    d, _ = device({"uiautomator dump": "ERROR: could not get idle state", "cat": ""})
    o = d.observe()
    assert o.image is not None and o.elements == [] and not o.a11y_available
    d.close()


def test_tap_long_press_keys():
    d, r = device()
    assert d.perform({"action": "tap"}, {"target": (10, 20)}).ok
    assert d.perform({"action": "long_press"}, {"target": (5, 6)}).ok
    assert d.perform({"action": "back"}, {}).ok
    assert r.device_lines() == ["input tap 10 20", "input swipe 5 6 5 6 700", "input keyevent 4"]
    assert not d.perform({"action": "scroll"}, {}).ok
    assert "needs target" in d.perform({"action": "tap"}, {}).error


def test_swipe_directions():
    d, r = device()
    d.size = (1000, 2000)
    d.perform({"action": "swipe", "direction": "up"}, {})
    d.perform({"action": "swipe", "direction": "right"}, {"target": (900, 100)})
    d.perform({"action": "swipe"}, {"from": (1, 2), "to": (3, 4)})
    assert r.device_lines() == ["input swipe 500 1000 500 300 300", "input swipe 900 100 950 100 300",
                                "input swipe 1 2 3 4 600"]
    assert not d.perform({"action": "swipe"}, {}).ok


def test_type_into_focused_field():
    d, r = device()
    o = d.observe()
    first = next(e for e in o.elements if e.focused)
    res = d.perform({"action": "type", "target": {"element": first.id}, "text": "Ada", "submit": True}, {})
    assert res.ok
    assert r.device_lines()[-1] == "input keyevent 123 && input text Ada && input keyevent 66"


def test_type_taps_an_unfocused_field_and_clears(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    d, r = device()
    o = d.observe()
    last = next(e for e in o.elements if e.label() == "Last name")
    d.perform({"action": "type", "target": {"element": last.id}, "text": "Lovelace", "clear": True},
              {"target": (500, 1143)})
    lines = r.device_lines()
    assert lines[-2] == "input tap 500 1143"
    assert lines[-1].startswith("input keyevent 123 && input keyevent 67 67 ")
    assert lines[-1].endswith(" && input text Lovelace")


def test_type_refuses_non_ascii_and_non_fields():
    d, _ = device()
    o = d.observe()
    assert "ASCII" in d.perform({"action": "type", "text": "café"}, {}).error
    save = next(e for e in o.elements if e.label() == "SAVE")
    assert "not a text field" in d.perform({"action": "type", "target": {"element": save.id}, "text": "x"}, {}).error


LAUNCHER = """com.google.android.deskclock/com.android.deskclock.DeskClock
com.android.settings/.Settings
com.google.android.apps.messaging/.ui.ConversationListActivity
org.mozilla.firefox/.App
com.example.notes.pro/.Main
"""


def test_open_app():
    d, r = device({"query-activities": LAUNCHER, "monkey": "Events injected: 1"})
    res = d.perform({"action": "open_app", "name": "Clock"}, {})
    assert res.ok and res.data["package"] == "com.google.android.deskclock"
    assert shlex.split(r.device_lines()[-1])[:3] == ["monkey", "-p", "com.google.android.deskclock"]
    assert not d.perform({"action": "open_app", "name": "Nonexistent"}, {}).ok


def test_resolve_app():
    pk = [l.split("/")[0] for l in LAUNCHER.split()]
    assert resolve_app("settings", pk) == "com.android.settings"
    assert resolve_app("Messages", pk) == "com.google.android.apps.messaging"
    assert resolve_app("firefox", pk) == "org.mozilla.firefox"
    assert resolve_app("notes", pk) == "com.example.notes.pro"
    assert resolve_app("org.mozilla.firefox", pk) == "org.mozilla.firefox"
    assert resolve_app("whatsapp", pk) is None and resolve_app("", pk) is None


# ----------------------------------------------------------------------------- takeover watcher

def test_parse_getevent_lines():
    assert parse("/dev/input/event2: EV_KEY       BTN_TOUCH            DOWN") == "touch"
    assert parse("/dev/input/event2: EV_KEY       BTN_TOUCH            UP") is None
    assert parse("/dev/input/event8: EV_ABS       ABS_MT_TRACKING_ID   0000004d") == "touch"
    assert parse("/dev/input/event8: EV_ABS       ABS_MT_TRACKING_ID   ffffffff") is None
    assert parse("/dev/input/event0: EV_KEY       KEY_VOLUMEDOWN       DOWN") == "voldown"
    assert parse("/dev/input/event0: EV_KEY       KEY_VOLUMEDOWN       UP") is None
    assert parse("add device 1: /dev/input/event0") is None
    assert parse("") is None


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


TOUCH = "/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID 00000001"
VOL = "/dev/input/event0: EV_KEY KEY_VOLUMEDOWN DOWN"


def test_touch_pauses_once():
    c, clock = AgentControl(), Clock()
    w = Watcher(c, clock=clock)
    assert w.feed(TOUCH) == "paused" and c.paused and c.pause_reason == "You took over"
    c.resume()
    clock.t += 0.1
    assert w.feed("/dev/input/event2: EV_KEY BTN_TOUCH DOWN") is None  # same finger
    clock.t += 1
    assert w.feed(TOUCH) == "paused"


def test_touch_ignored_while_the_person_is_answering():
    c, busy = AgentControl(), [True]
    w = Watcher(c, busy=lambda: busy[0])
    assert w.feed(TOUCH) is None and not c.paused


def test_volume_down_twice_stops():
    c, clock = AgentControl(), Clock()
    w = Watcher(c, clock=clock)
    assert w.feed(VOL) is None
    clock.t += 2  # too slow: counts as a new first press
    assert w.feed(VOL) is None and not c.stopped
    clock.t += 0.5
    assert w.feed(VOL) == "stopped" and c.stopped


def test_watcher_run_ends_when_stopped():
    c = AgentControl()
    seen = []
    w = Watcher(c)
    w.feed = lambda line: seen.append(line)  # type: ignore[method-assign]
    c.stop()
    w.run(iter([TOUCH, TOUCH]))
    assert seen == []


# ----------------------------------------------------------------------------- CLI

def test_shorthand_moves_run_options_after_run():
    assert shorthand(["--android", "open clock"]) == ["run", "--android", "open clock"]
    assert shorthand(["--profile", "local-free", "--android", "--serial", "X", "go"]) == \
        ["--profile", "local-free", "run", "--android", "--serial", "X", "go"]
    assert shorthand(["doctor"]) == ["doctor"]
    assert shorthand(["run", "--android", "x"]) == ["run", "--android", "x"]


def test_interaction_is_busy_while_waiting_on_the_person(monkeypatch):
    ui = AdbInteraction(quiet=True)
    seen = []
    monkeypatch.setattr("jester_desktop.cli._timed_input", lambda *a, **k: seen.append(ui.busy()) or "y")
    assert ui.approve("Send?", "send", 5, AgentControl())
    assert seen == [True] and ui.busy()  # still busy for the grace period
    ui._free_at = 0
    assert not ui.busy()


def test_takeover_prompt_resumes_and_stops(monkeypatch):
    ui = AdbInteraction(quiet=True)
    c = AgentControl()
    ui.control = c
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    answers = iter([None, ""])
    monkeypatch.setattr("jester_desktop.cli._timed_input", lambda *a, **k: next(answers))
    c.user_activity()
    ui.hud({"state": "paused", "text": "You took over"})
    assert not c.paused and not c.stopped
    c.user_activity()
    monkeypatch.setattr("jester_desktop.cli._timed_input", lambda *a, **k: "s")
    ui.hud({"state": "paused", "text": "You took over"})
    assert c.stopped
    # a handoff also shows "paused" but doesn't set the pause flag: no prompt
    c2 = AgentControl()
    ui.control = c2
    monkeypatch.setattr("jester_desktop.cli._timed_input", lambda *a, **k: pytest.fail("prompted"))
    ui.hud({"state": "paused", "text": "Enter your PIN yourself"})


def test_phone_watch_reports_a_refused_getevent():
    from jester_desktop.android.watch import PhoneWatch

    class Proc:
        stdout = iter(())

        def poll(self):
            return 1

    adb = SimpleNamespace(popen=lambda *a: Proc())
    assert PhoneWatch(adb, AgentControl(), lambda: False).start() is False
