"""Less work for each look, each typed text and each frame of the pill, and still the same picture, words and checks."""
from __future__ import annotations

import sys
import threading
import time
from types import SimpleNamespace

import pytest
from jester_desktop import device as device_mod
from jester_desktop.a11y import Node, Snapshot, uia
from jester_desktop.capture import Capturer, Frame, Monitor, ScreenMap
from jester_desktop.device import DesktopDevice
from jester_desktop.input import InjectionLog
from PIL import Image

MON = Monitor(0, 0, 0, 40, 30)


# ------------------------------------------------------------------ the picture

def test_the_picture_has_the_same_pixels():
    from mss.screenshot import ScreenShot
    raw = bytearray((i * 37 + i // 4) % 256 for i in range(40 * 30 * 4))
    shot = ScreenShot(raw, {"left": 0, "top": 0, "width": 40, "height": 30})
    c = Capturer.__new__(Capturer)
    c._sct = lambda: SimpleNamespace(grab=lambda box: shot)
    c.__class__ = type("C", (Capturer,), {"monitor": MON})           # a property: only this object gets another
    img = c.grab().image
    assert img.mode == "RGB" and img.tobytes() == Image.frombytes("RGB", shot.size, shot.rgb).tobytes()


def _device(snapshot, picture):
    d = DesktopDevice({}, None)
    d.a11y = SimpleNamespace(name="test", snapshot=snapshot)
    d.capturer = SimpleNamespace(grab=picture, lock=lambda *a: None, unlock=lambda: None)
    return d


def _frame():
    img = Image.new("RGB", (40, 30), "red")
    return Frame(img, ScreenMap(MON, 40, 30), 1.0)


def test_on_windows_the_picture_is_taken_while_the_controls_are_read(monkeypatch):
    both = threading.Barrier(2, timeout=5)                           # breaks unless both are at it at the same time
    threads = []

    def snapshot():
        both.wait()
        return Snapshot([Node("button", (1, 1, 5, 5), name="OK")], "app", "Title")

    def picture():
        threads.append(threading.current_thread())
        both.wait()
        return _frame()
    d = _device(snapshot, picture)
    monkeypatch.setattr(device_mod.sys, "platform", "win32")
    for _ in range(2):
        obs = d.observe()
        assert (obs.app, obs.window_title, obs.elements[0].name, obs.image.getpixel((0, 0))) == ("app", "Title", "OK", (255, 0, 0))
    assert threads[0] is threads[1] is not threading.current_thread()   # one thread for the whole task
    d.end_task()
    threads[0].join(5)
    assert not threads[0].is_alive() and d._beside is None              # and none is left when it is done


def test_a_picture_that_fails_is_not_hidden(monkeypatch):
    def broken():
        raise OSError("no screen")
    d = _device(lambda: Snapshot([]), broken)
    monkeypatch.setattr(device_mod.sys, "platform", "win32")
    with pytest.raises(OSError, match="no screen"):
        d.observe()
    d.end_task()


# ------------------------------------------------------------------ typing

def _typing(values, name="Name"):
    """A device whose field shows `values`, one for each time it is read."""
    d = DesktopDevice.__new__(DesktopDevice)
    reads = []

    def snapshot():
        reads.append(values[min(len(reads), len(values) - 1)])
        return Snapshot([Node("text_field", (0, 0, 100, 20), name=name, value=reads[-1] or "", focused=reads[-1] is not None, editable=True)])
    d.cfg, d.a11y = {}, SimpleNamespace(name="t", snapshot=snapshot)
    d._refs, d.page, d.link, d.map, d.on_wait, d.pointer, d.injected = {}, None, None, None, None, "strict", InjectionLog()
    d.input = SimpleNamespace(type_text=lambda *a, **k: None, hotkey=lambda keys: None)
    return d, reads


@pytest.mark.parametrize("values,name,ok,least", [
    (["hello"], "Name", True, 1),                       # it is there: that answers the question
    (["", "hello"], "Name", True, 2),                   # a slow program: looked at again
    (["", ""], "Name", False, 2),                       # it never came
    ([None, None], "Name", None, 1),                    # nothing has the keyboard: as before
    (["hello", "hello"], "Address and search bar", True, 2),     # Delete was pressed after the first look
])
def test_typed_text_is_looked_at_again_when_the_first_look_does_not_show_it(values, name, ok, least):
    d, reads = _typing(values, name)
    got = d.perform({"action": "type", "text": "hello", "clear": True}, {})
    if ok is not None:
        assert got.ok is ok
    assert (len(reads) == 1) is (least == 1 and values[0] is not None)


# ------------------------------------------------------------------ Windows' controls, with a made-up UI Automation

class _El:
    def __init__(self, name, kids=(), broken=False):
        self.name, self.kids, self.broken = name, kids, broken

    def GetCachedChildren(self):
        if self.broken:
            raise OSError("no children")
        return SimpleNamespace(Length=len(self.kids), GetElement=lambda i: self.kids[i]) if self.kids else None


def _reader(root, late=0.0):
    b = uia.UiaBackend.__new__(uia.UiaBackend)
    b._tree = b._cond = b._cache = None
    flat = [_El("flat 1"), _El("flat 2")]

    def ask(hwnd, tree):
        time.sleep(late)
        return root
    root.FindAllBuildCache = lambda scope, cond, cache: SimpleNamespace(Length=2, GetElement=lambda i: flat[i])
    client = SimpleNamespace(ElementFromHandleBuildCache=ask, ElementFromHandle=lambda hwnd: root)
    b._node = lambda el: Node("button", (0, 0, 1, 1), name=el.name)
    return b, client


def test_controls_come_parents_first_and_in_order():
    root = _El("window", [_El("a", [_El("a1"), _El("a2", [_El("a2x")])]), _El("b"), _El("c", [_El("c1")])])
    b, client = _reader(root)
    nodes, got = b._read(client, 1, 0.8, 100)
    assert [n.name for n in nodes] == ["a", "a1", "a2", "a2x", "b", "c", "c1"] and got is root
    assert [n.name for n in b._read(client, 1, 0.8, 3)[0]] == ["a", "a1", "a2"]


def test_stop_enumerating_cached_controls_at_limit():
    visited = []
    root = _El("window")
    def kid(i):
        visited.append(i)
        return _El(str(i))
    root.GetCachedChildren = lambda: SimpleNamespace(Length=10000, GetElement=kid)
    b, client = _reader(root)
    assert len(b._read(client, 1, 0.8, 100)[0]) == 100
    assert visited == list(range(100))


def test_a_window_that_answers_late_still_gives_its_controls():
    b, client = _reader(_El("window", [_El("a"), _El("b")]), late=0.15)
    assert len(b._read(client, 1, 0.1, 100)[0]) == 2                  # it used to be none


@pytest.mark.parametrize("root", [_El("window", [_El("a", broken=True)]), _El("window")])
def test_a_window_that_cannot_be_read_as_a_tree_is_read_as_a_list(root):
    b, client = _reader(root)
    assert [n.name for n in b._read(client, 1, 0.8, 100)[0]] == ["flat 1", "flat 2"]


@pytest.mark.skipif(sys.platform != "win32", reason="needs UI Automation")
def test_real_ui_automation_loads_early_and_again():
    for _ in range(2):
        t = threading.Thread(target=uia.warm)
        t.start()
        t.join(60)
        assert not t.is_alive()
    assert uia.UiaBackend()._client() is not None


# ------------------------------------------------------------------ ready before the first task

def test_getting_ready_early_never_stops_anything(monkeypatch):
    from jester_desktop import runner
    done = threading.Event()

    def broken(cfg):
        done.set()
        raise RuntimeError("no")
    monkeypatch.setattr(runner, "warm", broken)
    runner.Session.warm(SimpleNamespace(cfg=None, device=None))
    assert done.wait(5)


# ------------------------------------------------------------------ the pill

@pytest.fixture
def pill():
    pytest.importorskip("PySide6")
    from jester_desktop.hud import window
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    w = window.HudWindow(reduce_motion=False)
    w._timer.timeout.disconnect()
    w._clock = SimpleNamespace(restart=lambda: 16)
    yield w, app
    w.close()


def test_only_the_orb_is_painted_while_nothing_else_moves(pill, monkeypatch):
    from jester_desktop.hud.view import HudView
    from PySide6.QtGui import QImage
    w, app = pill
    if w._cut.on:
        pytest.skip("this screen has no real transparency: the whole pill is painted")
    how, paint = [], HudView.paint

    def counted(self, p, orb=False):
        how.append(orb)
        paint(self, p, orb)
    monkeypatch.setattr(HudView, "paint", counted)

    def frames(n):
        for _ in range(n):
            w._frame()
            app.processEvents()
    w.show_state({"state": "thinking", "text": "Thinking…", "task": "x"})
    frames(120)
    how.clear()
    frames(30)
    assert how.count(True) > 20                                      # (the window system may ask for a whole one now and then)
    w.show_state({"state": "acting", "text": "Click Open", "task": "x"})
    how.clear()
    frames(5)
    assert False in how                                              # new words: everything
    frames(120)
    form = QImage.Format.Format_ARGB32_Premultiplied
    kept = w.screen().grabWindow(w.winId()).toImage().convertToFormat(form)
    assert not kept.isNull() and kept == w.grab().toImage().convertToFormat(form)


def test_the_overlay_is_painted_when_something_on_it_changes(pill, monkeypatch):
    from jester_desktop.hud.window import CursorOverlay
    w, app = pill
    painted = []
    paint = CursorOverlay.paintEvent
    monkeypatch.setattr(CursorOverlay, "paintEvent", lambda self, e: (painted.append(1), paint(self, e)))

    def frames(n):
        painted.clear()
        for _ in range(n):
            w._frame()
            app.processEvents()
        return len(painted)
    w.show_state({"state": "acting", "text": "Click", "task": "x", "cursor": {"x": 300, "y": 200, "click": True}})
    assert frames(10) >= 8                                           # it moves and a ring spreads
    frames(200)
    assert frames(30) == 0                                           # it stands still
    w.show_state({"state": "acting", "text": "Click", "task": "x", "cursor": {"x": 500, "y": 200}})
    assert frames(10) >= 8
