"""Which window is in front on Linux."""

from __future__ import annotations

import pytest
from jester_desktop.a11y import atspi

ACTIVE, SHOWING = 1 << atspi.S_ACTIVE, 1 << atspi.S_SHOWING


class Desk(atspi.AtspiBackend):
    """The accessibility bus, faked: app name -> its windows as (title, state)."""

    def __init__(self, apps: dict[str, list[tuple[str, int]]]) -> None:
        self.apps = apps

    def _children(self, ref):
        if ref[1] == atspi.ROOT and ref[0] == "org.a11y.atspi.Registry":
            return [(name, "/app") for name in self.apps]
        return [(ref[0], f"/{i}") for i in range(len(self.apps[ref[0]]))]

    def _window(self, ref):
        return self.apps[ref[0]][int(ref[1][1:])]

    def _state(self, ref):
        return self._window(ref)[1]

    def _name(self, ref):
        return ref[0] if ref[1] == "/app" else self._window(ref)[0]


@pytest.fixture(autouse=True)
def front(monkeypatch):
    monkeypatch.setattr(atspi, "in_front", lambda: ("", "Juggling"))


def test_a_window_managers_own_nameless_window_never_hides_the_app():
    xfce = ("", ACTIVE | SHOWING)
    assert Desk({"xfwm4": [xfce], "Mousepad": [("notes.txt", ACTIVE)]}).active_window()[1:] == ("Mousepad", "notes.txt")
    # a browser that never says it is active is found by the title in front
    assert Desk({"xfwm4": [xfce], "Chromium": [("Juggling", SHOWING)]}).active_window()[1:] == ("Chromium", "Juggling")


def test_a_nameless_window_is_still_used_when_it_is_all_there_is():
    assert Desk({"xfwm4": [("", ACTIVE)], "Files": [("Home", SHOWING)]}).active_window()[1:] == ("xfwm4", "")


def test_a_browser_that_goes_on_saying_it_is_active_doesnt_hide_the_program_in_front(monkeypatch):
    monkeypatch.setattr(atspi, "in_front", lambda: ("gnome-calculator", "Calculator"))
    both = {"Chromium": [("Start", ACTIVE | SHOWING)], "gnome-calculator": [("Calculator", ACTIVE | SHOWING)]}
    assert Desk(both).active_window()[1:] == ("gnome-calculator", "Calculator")
    quiet = {"Chromium": [("Start", ACTIVE | SHOWING)], "gnome-calculator": [("Calculator", SHOWING)]}
    assert Desk(quiet).active_window()[1:] == ("gnome-calculator", "Calculator")
    monkeypatch.setattr(atspi, "in_front", lambda: ("", ""))             # Wayland doesn't say: the first that says it is active
    assert Desk(both).active_window()[1:] == ("Chromium", "Start")


class Calculator(atspi.AtspiBackend):
    """A GTK 4 app: asked where a part is on the screen it always says 0, 0; from its window's corner it knows."""
    inside = {"/win": (0, 0, 346, 488), "/seven": (16, 290, 62, 44)}

    def __init__(self) -> None:
        pass

    def _call(self, bus, path, iface, method, sig=None, args=(), timeout=0.5):
        x, y, w, h = self.inside[path]
        return [(x, y, w, h) if args == (1,) else (0, 0, w, h)]


def test_the_parts_of_a_gtk4_window_are_found_where_the_window_is(monkeypatch):
    d = Calculator()
    monkeypatch.setattr(atspi, "window_box", lambda: (581, 225, 346, 488))
    d._shift = d._window_corner(("calc", "/win"))
    assert d._extents(("calc", "/seven")) == (597.0, 515.0, 62.0, 44.0)
    # another window is in front by now, or there is no X11 to ask: say what the app says, as before
    for box in ((0, 0, 1240, 800), None):
        monkeypatch.setattr(atspi, "window_box", lambda box=box: box)
        assert d._window_corner(("calc", "/win")) is None
    d._shift = None
    assert d._extents(("calc", "/seven"))[:2] == (0.0, 0.0)
