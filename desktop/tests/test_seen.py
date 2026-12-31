"""The list of buttons isn't read again while nothing changed, and always when anything did."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from jester_desktop import device as device_mod
from jester_desktop import launcher
from jester_desktop.a11y import Node, Snapshot
from jester_desktop.capture import Frame, Monitor, ScreenMap
from jester_desktop.device import DesktopDevice
from jester_desktop.seen import OLDEST_S, STILL_S, Seen
from PIL import Image

MON = Monitor(0, 0, 0, 40, 30)
EDITOR, BANK = launcher.Window(7, "Notes", "editor"), launcher.Window(8, "Bank", "browser")


@pytest.fixture(params=["linux", "win32"])
def pc(request, monkeypatch):
    """A computer you can change by hand: .picture, .names (of the buttons), .front, .user_at, .now."""
    w = SimpleNamespace(picture=Image.new("RGB", (40, 30), "red"), names=["OK"], front=EDITOR, now=100.0, reads=0, hears=True, map=ScreenMap(MON, 40, 30))

    def snapshot():
        w.reads += 1
        return Snapshot([Node("button", (1 + 6 * i, 1, 5, 5), name=n) for i, n in enumerate(w.names)], w.front.app if w.front else "", "Title")
    monkeypatch.setattr(device_mod.sys, "platform", request.param)
    monkeypatch.setattr(launcher, "with_keyboard", lambda: w.front)
    d = DesktopDevice({}, None)
    d.a11y = SimpleNamespace(name="test", snapshot=snapshot)
    d.capturer = SimpleNamespace(grab=lambda: Frame(w.picture.copy(), w.map, w.now), lock=lambda *a: MON, unlock=lambda: None)
    d.hears = lambda: w.hears
    d.seen.clock = lambda: w.now
    monkeypatch.setattr(device_mod.time, "monotonic", lambda: w.now)
    w.dev = d

    def look(after=0.1):
        w.now += after
        before = w.reads
        names = [e.name for e in d.observe().elements]
        assert names == w.names                        # never anything but what is there
        return w.reads - before
    w.look = look
    yield w
    d.end_task()


def settled(pc):
    assert [pc.look(), pc.look(), pc.look()] == [1, 1, 0]        # twice the same: it had finished drawing


def test_a_screen_that_stays_the_same_is_read_twice_and_then_used_again(pc):
    settled(pc)
    assert pc.dev.timings["again"] == 1 and pc.look() == 0


def test_a_list_read_late_enough_counts_at_once(pc):
    pc.look()
    pc.names = ["OK", "Send"]                                    # it was still filling its list, and the picture showed all of it already
    assert pc.look(STILL_S + 0.1) == 1 and pc.look() == 0


def test_a_list_that_grows_under_the_same_picture_is_read_until_it_stays(pc):
    pc.look()
    for n in (["OK", "A"], ["OK", "A", "B"]):
        pc.names = n
        assert pc.look() == 1
    assert [pc.look(), pc.look()] == [1, 0]


@pytest.mark.parametrize("change", ["one pixel", "another window", "you clicked", "an action", "too old", "nobody says", "the guard stopped",
                                    "another screen", "a new task"])
def test_whatever_changes_it_is_read_again(pc, change):
    settled(pc)
    if change == "one pixel":
        pc.picture.putpixel((39, 29), (255, 0, 1))
        pc.names = ["Pay"]
    elif change == "another window":
        pc.front, pc.names = BANK, ["Pay"]
    elif change == "you clicked":
        pc.dev.injected.user_at, pc.names = pc.now + 0.05, ["Pay"]
    elif change == "an action":
        pc.dev.perform({"action": "wait", "ms": 0}, {})
        pc.names = ["Pay"]
    elif change == "too old":
        pc.now, pc.names = pc.now + OLDEST_S, ["Pay"]
    elif change == "nobody says":
        pc.front, pc.names = None, ["Pay"]
    elif change == "the guard stopped":
        pc.hears, pc.names = False, ["Pay"]
    elif change == "another screen":
        pc.map, pc.names = ScreenMap(Monitor(1, 40, 0, 40, 30), 40, 30), []
    else:
        pc.dev.end_task()
        pc.names = ["Pay"]
    assert pc.look() == 1


def test_without_someone_who_hears_you_nothing_is_kept(pc):
    pc.hears = False
    assert [pc.look() for _ in range(4)] == [1] * 4 and pc.dev.seen._frame is None


def test_a_window_without_a_list_is_asked_every_time(pc):
    pc.names = []
    assert [pc.look() for _ in range(3)] == [1] * 3


def test_your_click_while_it_was_read_counts():
    used = [0.0]
    s = Seen(lambda: EDITOR, lambda: used[0], clock=lambda: 10.0)
    f, snap = Frame(Image.new("RGB", (4, 4)), ScreenMap(MON, 4, 4), 0), Snapshot([Node("button", (0, 0, 4, 4), name="OK")], "editor", "Notes")
    s.keep(f, snap, 5.0)
    s.keep(f, snap, 9.0)
    assert s.get(f) is snap
    used[0] = 9.1                                                # after the reading began: it may show what was there before
    assert s.get(f) is None
