"""HUD tests: pure model logic plus offscreen Qt rendering."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtGui = pytest.importorskip("PySide6.QtGui", reason="PySide6 / Qt system libraries not available")

from jester_desktop.hud import demo  # noqa: E402
from jester_desktop.hud.model import PILL_CHARS, STATES, HudModel, clip  # noqa: E402
from jester_desktop.hud.spring import Spring, Tween  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])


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
