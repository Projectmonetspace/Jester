"""What a Mac says about controls, with its accessibility interface played. The real one is used by bench/agent_eyes.py on GitHub's Mac."""
import sys
from types import SimpleNamespace

import pytest

from jester_desktop.a11y import ax


class Missing:
    """What macOS gives for an attribute a control doesn't have."""

    def __repr__(self):
        return "<AXValue 0x600003203a00> {value = error:-25212 type = kAXValueAXErrorType}"


@pytest.fixture
def mac(monkeypatch):
    fake = SimpleNamespace(kAXValueCGPointType=1, kAXValueCGSizeType=2, AXValueGetValue=lambda v, kind, _: (True, v), AXUIElementCreateSystemWide=lambda: "system",
                           AXUIElementCopyAttributeValue=lambda el, name, _: (0, "app 7"), AXUIElementGetPid=lambda app, _: (0, 7))
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace(
        NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: SimpleNamespace(frontmostApplication=lambda: "the one before")),
        NSRunningApplication=SimpleNamespace(runningApplicationWithProcessIdentifier_=lambda pid: f"program {pid}")))
    return fake


def control(**said):
    return {**dict.fromkeys(ax.ATTRS, Missing()), "AXPosition": SimpleNamespace(x=10, y=20), "AXSize": SimpleNamespace(width=30, height=40), **said}


def test_what_a_control_does_not_have_is_no_name_and_no_yes(mac):
    n = ax.AxBackend()._node(mac, control(AXRole="AXButton"))
    assert (n.name, n.description, n.value, n.native_id) == ("", "", "", "") and not n.focused and not n.selected and n.enabled
    n = ax.AxBackend()._node(mac, control(AXRole="AXButton", AXDescription="Seven", AXEnabled=False, AXFocused=True))
    assert n.description == "Seven" and n.focused and not n.enabled


def test_the_system_says_which_program_has_the_keyboard(mac):
    assert ax.front_app() == "program 7"
    mac.AXUIElementCopyAttributeValue = lambda el, name, _: (-25204, None)
    assert ax.front_app() == "the one before"


def test_what_only_shows_something_never_takes_the_keyboard(monkeypatch):
    """Qt's raise_() makes the whole program the active one on a Mac. The bar and the drawn pointer come up in the middle of a task."""
    import inspect

    from jester_desktop.hud import platform, window
    assert "raise_()" not in inspect.getsource(window)
    said = []
    bar = SimpleNamespace(winId=lambda: 5, raise_=lambda: said.append("raise"))
    monkeypatch.setattr(platform, "_ns_window", lambda *a: said.append(a) or True)
    monkeypatch.setattr(platform.sys, "platform", "darwin")
    platform.to_top(bar)
    assert said == [(5, b"orderFrontRegardless")]
    monkeypatch.setattr(platform.sys, "platform", "linux")
    platform.to_top(bar)
    assert said[1:] == ["raise"]
