"""HUD tests: pure model logic plus offscreen Qt rendering."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtGui = pytest.importorskip("PySide6.QtGui", reason="PySide6 / Qt system libraries not available")

from jester_desktop.hud import demo  # noqa: E402
from jester_desktop.hud.model import PILL_CHARS, STATES, HudModel, clip  # noqa: E402
from jester_desktop.hud.spring import Spring, Tween  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from jester_desktop.app import ensure_qapp
    return ensure_qapp()


def _view(app, **kw):
    from jester_desktop.hud.view import HudView
    return HudView(**kw)


def run(view, seconds, dt=1 / 60):
    for _ in range(int(seconds / dt)):
        view.tick(dt)


def test_clip_and_pill_text():
    assert clip("a" * 60).endswith("…") and len(clip("a" * 60)) == PILL_CHARS
    m = HudModel.from_doc({"state": "listening", "transcript": "open chrome and find a cheap flight to lisbon"})
    assert m.pill_text.startswith("Listening: open chrome") and len(m.pill_text) <= PILL_CHARS
    assert HudModel.from_doc({"state": "thinking"}).pill_text == "Thinking…"
    a = HudModel.from_doc({"state": "approval", "approval": {"prompt": "Send it?", "timeout_ms": 5000}})
    assert a.pill_text == "Send it?" and a.buttons == ["approve", "cancel"] and a.approval_timeout_s == 5


def test_model_keeps_panel_fields_and_defaults():
    first = HudModel.from_doc({"state": "acting", "task": "T", "model": "m", "tokens": 1500, "cost_usd": 0.0012})
    nxt = HudModel.from_doc({"state": "thinking"}, first)
    assert (nxt.task, nxt.model, nxt.tokens) == ("T", "m", 1500)
    assert nxt.tokens_text == "1.5k tokens" and first.cost_text == "$0.0012"
    assert HudModel.from_doc({"state": "done"}).auto_hide_ms == 3000
    assert HudModel.from_doc({"state": "bogus"}).state == "error"
    assert HudModel.from_doc({"state": "acting", "cost_usd": None}).cost_text == "cost unknown"


def test_spring_settles_and_snaps():
    s = Spring(0.0)
    s.set(1.0)
    for _ in range(240):
        s.tick(1 / 60)
    assert s.settled and s.value == 1.0
    s.snap = True
    s.set(5.0)
    s.tick(0.001)
    assert s.value == 5.0
    t = Tween(0.2, done=False)
    t.tick(0.1)
    assert 0 < t.linear < 1 and not t.done


def test_approval_ring_auto_cancels(app):
    v = _view(app)
    events = []
    v.on_button = lambda name, auto: events.append((name, auto))
    v.update({"state": "approval", "approval": {"prompt": "Buy it?", "timeout_ms": 1000, "request_id": "a"}})
    run(v, 0.9)
    assert events == []
    run(v, 0.2)
    assert events == [("cancel", True)]
    run(v, 1.0)
    assert events == [("cancel", True)]  # fires once per request


def test_done_hides_after_three_seconds(app):
    v = _view(app)
    hidden = []
    v.on_hidden = lambda: hidden.append(1)
    v.update({"state": "done", "text": "Done"})
    run(v, 2.5)
    assert v.appear.target == 1.0
    run(v, 1.5)
    assert v.appear.target == 0.0 and hidden == [1]


def test_reduce_motion_snaps(app):
    v = _view(app, reduce_motion=True)
    v.update({"state": "acting", "text": "Clicking"})
    v.tick(1 / 60)
    assert v.appear.value == 1.0 and v.pill_w.settled


def test_hit_test_and_click_through_region(app):
    v = _view(app)
    v.update({"state": "paused", "text": "Paused"})
    run(v, 1.0)
    img = QtGui.QImage(int(v.size()[0]), int(v.size()[1]), QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    p = QtGui.QPainter(img)
    v.paint(p)
    p.end()
    r = v._rects
    for name in ("resume", "stop"):
        c = r["btn:" + name].center()
        assert v.hit(c.x(), c.y()) == "btn:" + name
    assert v.hit(r["text"].center().x(), r["text"].center().y()) == "pill"
    assert v.hit(2, v.size()[1] - 2) is None  # empty corner: clicks fall through
    assert v.input_rects() and all(rect.height() < 80 for rect in v.input_rects())  # panel closed
    v.toggle_panel()
    run(v, 1.0)
    p = QtGui.QPainter(img)
    v.paint(p)
    p.end()
    assert v.field_rect() is not None and max(rect.height() for rect in v.input_rects()) > 200


def test_timeline_covers_every_state():
    seen = {demo.doc_at(k.t, demo.timeline()).get("state") for k in demo.timeline() if k.doc}
    assert seen == set(STATES)
    words = demo.doc_at(2.0, demo.timeline())["transcript"].split()
    assert 0 < len(words) < len(demo.TRANSCRIPT.split())


def test_offline_render_frame(app):
    r = demo.Renderer(dark=False, dpr=1.0, w=demo.STAGE_W, h=demo.STAGE_H)
    r.player.seek(16.0)  # approval
    assert r.view.model.state == "approval"
    img = r.frame()
    assert img.width() == demo.STAGE_W and not img.isNull()


def test_cli_demo_flag_is_not_a_task(monkeypatch):
    from jester_desktop import cli
    got = {}
    monkeypatch.setattr(demo, "main", lambda args: got.setdefault("args", args) and 0)
    assert cli.main(["--demo-hud", "--shots", "out", "--theme", "light"]) == 0
    a = got["args"]
    assert (a.shots, a.theme, a.record) == ("out", "light", None)


SEE_THROUGH = """
import sys, time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget
from jester_desktop.capture import new_mss
from jester_desktop.hud import platform as plat
from jester_desktop.hud.window import HudWindow
app = QApplication([])
if app.platformName() != "xcb" or plat.composited():
    sys.exit(77)
back = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.X11BypassWindowManagerHint)
back.setStyleSheet("background: #ff0000")
back.setGeometry(app.primaryScreen().geometry())
back.show()
hud = HudWindow()
hud.show_state({"state": "approval", "approval": {"prompt": "Send it?", "timeout_ms": 60000},
                "note": {"text": "Hello", "x": 200, "y": 300}, "cursor": {"x": 300, "y": 400}})
end = time.monotonic() + 2
while time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
with new_mss() as s:
    shot = s.grab(s.monitors[1])
n = shot.width * shot.height
red = sum(px == (255, 0, 0) for row in shot.pixels for px in row)
black = shot.rgb.count(bytes(3 * 40))
print(red / n, black, hud.isVisible(), hud.overlay.isVisible())
from Xlib import Xatom
from Xlib.display import Display
d = Display()
for w in (hud, hud.overlay):       # a window manager offering it the keyboard would leave no window with it
    have = d.create_resource_object("window", int(w.winId())).get_full_property(d.intern_atom("WM_PROTOCOLS"), Xatom.ATOM)
    assert d.intern_atom("WM_TAKE_FOCUS") not in have.value
sys.exit(0 if 0.85 < red / n < 0.999 and black == 0 and hud.overlay.isVisible() else 1)
"""


@pytest.mark.skipif(not os.environ.get("DISPLAY") or sys.platform != "linux", reason="needs an X11 screen")
def test_the_screen_stays_visible_without_a_compositor():
    """Transparent windows are drawn black there: the overlay covered the whole screen."""
    r = subprocess.run([sys.executable, "-c", SEE_THROUGH], env={**os.environ, "QT_QPA_PLATFORM": "xcb"},
                       capture_output=True, text=True, timeout=40)
    if r.returncode == 77 or "could not connect to display" in r.stderr or "no Qt platform plugin" in r.stderr:
        pytest.skip("a compositor is running, or Qt has no X11 here")
    assert r.returncode == 0, r.stdout + r.stderr


NOTHING_TO_DRAW = """
import sys
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget
from jester_desktop.hud import platform as plat
app = QApplication([])
if app.platformName() != "xcb" or plat.composited():
    sys.exit(77)
bare = Qt.WindowType.FramelessWindowHint | Qt.WindowType.X11BypassWindowManagerHint
back = QWidget(None, bare)
back.setStyleSheet("background: #00aa00")
back.resize(400, 300)
back.show()
class Glass(QWidget):
    draws = True
    def __init__(self):
        super().__init__(None, bare)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.cut = plat.CutOut(self)
        self.resize(400, 300)
        self.cut.check()
    def paintEvent(self, e):
        self.cut.paint(QPainter(self), lambda p: p.fillRect(50, 50, 40, 40, QColor("#ff0000")) if self.draws else None)
glass, seen = Glass(), []
glass.show()
def look():
    screen = app.primaryScreen().grabWindow(0).toImage()
    seen.append((screen.pixelColor(300, 200).name(), screen.pixelColor(60, 60).name()))
    glass.draws = not glass.draws
    glass.update()
    QTimer.singleShot(400, look) if len(seen) < 3 else app.quit()
QTimer.singleShot(600, look)
app.exec()
print(seen)
sys.exit(0 if seen == [("#00aa00", "#ff0000"), ("#00aa00", "#00aa00"), ("#00aa00", "#ff0000")] else 1)
"""


@pytest.mark.skipif(not os.environ.get("DISPLAY") or sys.platform != "linux", reason="needs an X11 screen")
def test_nothing_to_draw_isnt_a_black_screen_without_a_compositor():
    """An empty shape meant no shape: the whole screen was black while Jester's pointer was hidden, for up to three seconds."""
    r = subprocess.run([sys.executable, "-c", NOTHING_TO_DRAW], env={**os.environ, "QT_QPA_PLATFORM": "xcb"},
                       capture_output=True, text=True, timeout=40)
    if r.returncode == 77 or "could not connect to display" in r.stderr or "no Qt platform plugin" in r.stderr:
        pytest.skip("a compositor is running, or Qt has no X11 here")
    assert r.returncode == 0, r.stdout + r.stderr


CLICKS = """
import shutil, subprocess, sys, time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QWidget
from Xlib import X
from Xlib.display import Display
from Xlib.ext import xtest
from jester_desktop.hud.window import HudWindow
wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL) if sys.argv[1] == "openbox" else None
app = QApplication([])
if app.platformName() != "xcb":
    sys.exit(77)
def spin(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
spin(0.6)
class Back(QWidget):
    got = 0
    def mousePressEvent(self, e):
        Back.got += 1
back = Back()                      # an ordinary window: openbox puts a full-screen one above everything
back.setGeometry(100, 300, 600, 400)
back.show()
spin(0.4)
hud = HudWindow()
hud.show_state({"state": "acting", "text": "Clicking", "cursor": {"x": 300, "y": 500}})
spin(1.2)                          # the drawn pointer has arrived: its tip is on the target
d, n = Display(), 0
for _ in range(5):
    assert hud.overlay.isVisible()
    drawn = hud.overlay.mask()     # without a compositor: exactly the pixels it draws
    at = drawn.boundingRect().center() if not drawn.isEmpty() else QPoint(302, 503)
    at = next((r.center() for r in drawn if r.width() > 3), at)
    xtest.fake_input(d, X.MotionNotify, x=at.x(), y=at.y())
    for kind in (X.ButtonPress, X.ButtonRelease):
        xtest.fake_input(d, kind, 1)
    d.sync()
    n += 1
    spin(0.12)
if wm is not None:
    wm.terminate()
print(Back.got, "of", n, "clicks arrived")
sys.exit(0 if Back.got == n else 1)
"""


@pytest.mark.skipif(not os.environ.get("DISPLAY") or sys.platform != "linux", reason="needs an X11 screen")
@pytest.mark.parametrize("wm", ["none", "openbox"])
def test_clicks_go_through_the_drawn_pointer(wm):
    """openbox puts a frame around the overlay, and the frame took the clicks: an approved Submit did nothing."""
    if wm != "none" and not shutil.which(wm):
        pytest.skip(f"{wm} is not installed")
    r = subprocess.run([sys.executable, "-c", CLICKS, wm], env={**os.environ, "QT_QPA_PLATFORM": "xcb"},
                       capture_output=True, text=True, timeout=40)
    if r.returncode == 77 or "could not connect to display" in r.stderr or "no Qt platform plugin" in r.stderr:
        pytest.skip("Qt has no X11 here")
    assert r.returncode == 0, r.stdout + r.stderr


STEER = """
import time
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from jester_desktop.hud.window import HudWindow
app = QApplication([])
hud = HudWindow()
hud.show_state({"state": "acting", "text": "x", "task": "t"})
hud.show_state({"_toggle_panel": True})
end = time.monotonic() + 5
while not hud.editor.isVisible() and time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
QTest.mouseClick(hud.editor, Qt.MouseButton.LeftButton)
assert hud._focus_mode       # it asks for the keyboard
"""


def test_a_click_on_the_steering_box_takes_the_keyboard():
    r = subprocess.run([sys.executable, "-c", STEER], env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                       capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stdout + r.stderr


DODGE = """
import threading, time
from PySide6.QtWidgets import QApplication
from jester_desktop.hud.window import HudWindow
from jester_desktop.link import ScreenLink
app = QApplication([])
hud, link = HudWindow(True, True), ScreenLink()
hud.attach_link(link)
end = time.monotonic() + 3
def agent():
    while time.monotonic() < end:
        done = threading.Event()
        link.on_dodge(True, done)
        done.wait(0.6)
        del done
threads = [threading.Thread(target=agent) for _ in range(6)]
for t in threads:
    t.start()
while any(t.is_alive() for t in threads):
    app.processEvents()
    time.sleep(0.0005)
"""


def test_the_panel_moving_away_never_crashes_jester():
    """Once in some fifty tasks Jester was gone (a segmentation fault) as it clicked where the panel had been."""
    r = subprocess.run([sys.executable, "-c", DODGE], env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                       capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr[-600:]


def test_the_pill_lets_clicks_through_each_time_it_comes_back(app, monkeypatch):
    """It is hidden for each screenshot. Xfce wraps the window anew when it comes back, and without being told again, the
    whole window took the clicks meant for the page under it."""
    from jester_desktop.hud import window
    from PySide6.QtWidgets import QApplication
    if not isinstance(app, QApplication):
        pytest.skip("needs a QApplication")
    said = []
    monkeypatch.setattr(window.QGuiApplication, "platformName", staticmethod(lambda: "xcb"))
    monkeypatch.setattr(window.plat, "set_input_region_x11", lambda win, rects, dpr=1.0: said.append(rects) or True)
    w = window.HudWindow(reduce_motion=True)
    w.show_state({"state": "acting", "label": "Filling in name"})
    for _ in range(3):
        w.hide()
        said.clear()
        w.show()
        w._say_region_again()
        assert said                       # the same places as before, said once more
    w.hide()
    w.deleteLater()

def test_live_count_has_separate_hit_area_and_keeps_pill_and_stop(app):
    v = _view(app)
    v.update({"state": "acting", "text": "Running", "buttons": ["stop"]})
    run(v, 1.0)
    orb = v._layout()["orb"].center()
    assert v.hit(orb.x(), orb.y()) == "pill"
    v.task_count = 3
    img = QtGui.QImage(int(v.size()[0]), int(v.size()[1]), QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    with QtGui.QPainter(img) as p:
        v.paint(p)
        v.paint(p, orb=True)
    for key, expected in (("orb", "btn:tasks"), ("text", "pill"), ("btn:stop", "btn:stop")):
        c = v._rects[key].center()
        assert v.hit(c.x(), c.y()) == expected
