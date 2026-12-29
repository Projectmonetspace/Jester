import csv
import io

from PySide6.QtWidgets import QLabel, QPushButton

from jester_core.loop import TaskResult
from jester_core.stats import Moments
from jester_core.usage import UsageTracker
from jester_desktop import performance
from test_voice_page import app, cloud, wait  # noqa: F401


def test_on_demand_numeric_only_profiler_is_reachable_from_settings_and_tray(app, monkeypatch):
    monkeypatch.setattr(performance.measure, "memory_mb", lambda: 105.1)
    assert not hasattr(app, "_performance")
    next(a for a in app._tray_menu.actions() if a.text() == "Performance…").trigger()
    window = app._performance
    assert "Complete a desktop task" in window.details.toPlainText()
    window.close()
    task = TaskResult("hidden-id", "done", "secret text", True, 1,
                      UsageTracker(calls=1, cost_usd=0.001, by_model={"hidden-model": {}}),
                      history=["private history"], timings=[dict(step=1, model_ms=900.5, ttft_ms=12.4,
                                                                   action_ms=12.3, secret=123456)],
                      moments=Moments(spoken=5, heard=5.3, text=5.4, act=4.8), took_ms=951)
    app.session.result = task
    app.open_setup()
    setup = app._setup
    setup._search("profiler")
    next(b for b in setup.findChildren(QPushButton) if b.text() == "Performance profiler").click()
    assert window.isVisible()
    for s in ("hidden", "secret", "private history", "123456"):
        assert s not in window.raw and s not in window.details.toPlainText()
    rows = list(csv.DictReader(io.StringIO(window.raw)))
    values = {(r["scope"], r["metric"]): float(r["value"]) for r in rows}
    assert values["timeline", "act"] == -200
    assert values["timeline", "text_to_action"] == -600
    assert values["step", "model_ms"] == 900.5 and values["steps", "model_ms"] == 900.5
    assert values["step", "ttft_ms"] == 12.4 and values["task", "cost"] == 0.001
    assert not window.timer.isActive()
    window.sample.click()
    assert window.timer.isActive()
    window.timer.stop()
    window.finish_sample()
    assert "percent_one_core" in window.raw
    window.sample.click()
    window.close()
    assert not window.timer.isActive() and not window.raw and not window.details.toPlainText()
    setup._search("MCP")
    assert not any("No setting" in w.text() and w.isVisible() for w in setup.findChildren(QLabel))
    setup.close()


def test_actual_first_paint_signals_and_native_window_handle(app, monkeypatch):
    from jester_desktop import commandbar
    handles = []
    monkeypatch.setattr(commandbar.plat, "exclude_from_capture", handles.append)
    app.session.show_ready()
    wait(app.qapp, lambda: app.hud.first_paint_at is not None)
    app.bar.open()
    wait(app.qapp, lambda: app.bar.first_paint_ms is not None)
    first = app.bar.first_paint_ms
    assert app.bar.warm_paint_ms is None
    app.bar.close_bar()
    app.bar.open()
    wait(app.qapp, lambda: app.bar.warm_paint_ms is not None)
    assert first >= 0 and first == app.bar.first_paint_ms and app.bar.warm_paint_ms >= 0
    assert handles and all(isinstance(h, int) for h in handles)
    app.bar.close_bar()
