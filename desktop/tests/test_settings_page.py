"""The settings pages: what you change waits for Save, and then works at once where it can."""
from __future__ import annotations

import sys
import json
import os

import pytest

pytest.importorskip("PySide6")

from jester_core import config, log, settings
from jester_core.memory import Memory
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from test_app import cfg as app_cfg  # noqa: F401 - a fixture
from test_setup_window import net, pump, window  # noqa: F401 - a fixture


@pytest.fixture(autouse=True)
def quiet_system(monkeypatch, tmp_path):
    """No sound system, voices or sign-in entry of this computer; the pill's remembered place is a test's own."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr("jester_desktop.ptt.devices", lambda kind: ["Test headset"])
    monkeypatch.setattr("jester_desktop.speak.voices", lambda: ["Asha"])


def go(w, page):
    w.show_page(w.page_ids.index(page))
    pump(timeout=0.05)


def row(w, key):
    return w.edits.rows[key]


def saved():
    return config.load()


def test_every_page_and_every_setting_is_there(net):  # noqa: F811
    w = window()
    assert w.page_ids == ["models", "providers", "voice", "behaviour", "appearance", "shortcuts", "privacy", "safety", "advanced", "agents", "about"]
    assert w.shell.rows[w.page_ids.index("agents")].text() == "External agents"
    assert [r.text() for r in w.shell.rows][3:9] == ["Behaviour", "Appearance", "Shortcuts", "Privacy", "Safety", "Advanced"]
    assert set(w.edits.rows) == {s["key"] for s in settings.all_settings()}
    for p in w.page_ids:
        go(w, p)
    assert not w.edits.pending and w.save_btn.isHidden() and not w.done_btn.isHidden()    # looking changes nothing


def test_what_you_change_waits_for_save(net):  # noqa: F811
    w = window()
    go(w, "behaviour")
    before = open(w.cfg.source).read() if w.cfg.source else ""
    r = row(w, "limits.max_steps")
    QTest.mouseClick(r.number.more, Qt.MouseButton.LeftButton)
    assert r.number.box.text() == "45" and r.sign == "Not saved" and not r.back.isHidden()
    assert not w.save_btn.isHidden() and w.done_btn.isHidden() and "1 change not saved" in w.status.text()
    assert (open(w.cfg.source).read() if w.cfg.source else "") == before
    told = []
    w.on_saved = lambda: told.append(1)
    QTest.mouseClick(w.save_btn, Qt.MouseButton.LeftButton)
    assert saved().limits["max_steps"] == 45 and told == [1] and r.sign == "Changed" and w.save_btn.isHidden()
    QTest.mouseClick(r.back, Qt.MouseButton.LeftButton)
    assert r.number.box.text() == "40" and w.edits.pending == {"limits.max_steps": 40}
    assert w._save() and saved().limits["max_steps"] == 40 and r.sign == ""


def test_changing_it_back_is_no_change(net):  # noqa: F811
    w = window()
    r = row(w, "log.screenshots")
    r.control.click()
    assert w.edits.pending
    r.control.click()
    assert not w.edits.pending and w.save_btn.isHidden()


def test_discard(net):  # noqa: F811
    w = window()
    row(w, "safety.never").control._click("purchase")
    row(w, "instructions.text").text.setPlainText("Use Firefox")
    assert len(w.edits.pending) == 2
    w._discard()
    assert not w.edits.pending and row(w, "safety.never").control.value == [] and row(w, "instructions.text").text.toPlainText() == ""


def test_one_wrong_value_and_nothing_is_saved(net):  # noqa: F811
    w = window()
    go(w, "appearance")
    row(w, "log.screenshots").control.click()
    box = row(w, "limits.max_minutes").number.box
    box.setText("soon")
    box.textEdited.emit("soon")
    w._save()
    pump(timeout=0.05)
    assert "isn't a number" in row(w, "limits.max_minutes").wrong.text() and w.pages.currentIndex() == w.page_ids.index("behaviour")
    assert saved().log["screenshots"] is False and len(w.edits.pending) == 2


def test_no_limit_and_free_only(net):  # noqa: F811
    w = window()
    r = row(w, "limits.max_cost_usd")
    r.free.setChecked(True)
    assert not r.number.isEnabled() and w.edits.pending == {"limits.max_cost_usd": None}
    w._save()
    assert config.limit(saved().limits, "max_cost_usd") is None
    r.free.setChecked(False)
    r.number.box.setText("0")
    r.number.box.textEdited.emit("0")
    w._save()
    assert config.limit(saved().limits, "max_cost_usd") == 0 and saved().limits["no_task_limit"] is False


def test_minutes_are_shown_as_minutes(net):  # noqa: F811
    w = window()
    n = row(w, "safety.background_approval_timeout_s").number
    assert n.box.text() == "10 min"
    n._step(1)
    assert n.box.text() == "15 min" and w.edits.pending == {"safety.background_approval_timeout_s": "900"}
    w._save()
    assert saved().safety["background_approval_timeout_s"] == 900


def test_shortcuts_are_pressed_not_typed(net):  # noqa: F811
    w = window()
    go(w, "shortcuts")
    k = row(w, "desktop.hotkeys.talk").keys
    QTest.mouseClick(k, Qt.MouseButton.LeftButton)
    assert k.text() == "Press the keys…"
    QTest.keyClick(k, Qt.Key.Key_Escape)                      # never mind: Esc belongs to the emergency stop
    assert k.text() == "Ctrl+Alt+V" and not w.edits.pending
    QTest.mouseClick(k, Qt.MouseButton.LeftButton)
    # Qt calls the Mac's Control key "Meta" (its Control is the Command key)
    ctrl = Qt.KeyboardModifier.MetaModifier if sys.platform == "darwin" else Qt.KeyboardModifier.ControlModifier
    QTest.keyClick(k, Qt.Key.Key_K, ctrl | Qt.KeyboardModifier.ShiftModifier)
    assert w.edits.pending == {"desktop.hotkeys.talk": "<ctrl>+<shift>+k"} and k.text() == "Ctrl+Shift+K"
    w._save()
    assert saved().desktop["hotkeys"]["talk"] == "<ctrl>+<shift>+k"
    row(w, "desktop.hotkeys.panel").keys.picked.emit("<ctrl>+<shift>+k")
    assert not w._save() and "same keys" in w.status.text()
    assert "none" not in vars(row(w, "desktop.hotkeys.stop"))      # Stop always has a shortcut


def test_the_safety_page_shows_what_cannot_be_changed(net):  # noqa: F811
    from PySide6.QtWidgets import QAbstractButton, QLabel
    w = window()
    go(w, "safety")
    words = [x.text() for x in w.pages.currentWidget().findChildren(QLabel)]
    for rule in settings.locked():
        assert rule["label"] in words
    card = next(x for x in w.pages.currentWidget().findChildren(QLabel) if x.text() == settings.locked()[0]["label"]).parent().parent()
    assert not card.findChildren(QAbstractButton)


def test_search_takes_you_to_the_setting(net):  # noqa: F811
    from PySide6.QtWidgets import QPushButton
    w = window()
    go(w, "privacy")
    w.shell.search.setText("picture qual")
    w.shell.search.textEdited.emit("picture qual")
    found = [b for b in w.found.findChildren(QPushButton) if b.objectName() == "found" and not b.isHidden()]
    assert [b.text() for b in found] == ["Picture quality"]
    found[0].click()
    pump(timeout=0.1)
    assert w.pages.currentIndex() == w.page_ids.index("advanced") and w.shell.search.text() == ""
    assert row(w, "observation.quality").isAncestorOf(w.focusWidget())
    w._search("zzz")
    assert w.pages.currentIndex() == w._results
    w._search("")
    assert w.pages.currentIndex() == w.page_ids.index("advanced")
    w.show_setting("voice.sensitivity")                       # folded away: it opens
    assert not w.panes["voice"].more.isHidden()


def test_your_own_headset_and_one_that_is_unplugged(net):  # noqa: F811
    w = window()
    box = row(w, "voice.microphone").control
    assert [box.itemText(i) for i in range(box.count())] == ["The system's own", "Test headset"]
    w.edits.set("voice.microphone", "Old one")
    row(w, "voice.microphone").show_value()
    assert box.currentText() == "Old one (not connected)"


def test_privacy_says_who_gets_what_from_the_live_settings(net):  # noqa: F811
    from jester_desktop.settings_page import where_it_goes
    w = window()
    assert dict(where_it_goes(w.cfg))["Your task, and the words on your screen"] == "OpenRouter"
    row(w, "observation.send_image").edits.set("observation.send_image", "never")
    w._save()
    assert dict(where_it_goes(w.cfg))["Screenshots"] == "never sent"
    assert "never sent" in [b.text() for _, b in w.privacy.lines]
    w.cfg.roles["planner"] = ["ollama:qwen4:35b-a3b"]
    w.cfg.roles["chooser"] = w.cfg.roles["chooser_vision"] = w.cfg.roles["grounder"] = []
    assert dict(where_it_goes(w.cfg))["Your task, and the words on your screen"] == "stays on this computer"


def test_remove_needs_two_clicks(net, tmp_path):  # noqa: F811
    from jester_desktop.settings_page import SureButton
    forgot = []
    w = window()
    w.close()
    from jester_desktop.setup_window import SetupWindow
    w = SetupWindow(forget_history=lambda: forgot.append(1))
    w.show()
    go(w, "privacy")
    Memory().add("The blue folder has the invoices")
    old = log.log_dir() / "20200101-000000-abc"
    old.mkdir(parents=True)
    (old / "steps.jsonl").write_text("{}")
    os.utime(old, (1, 1))
    b = {x.words: x for x in w.pages.currentWidget().findChildren(SureButton)}
    b["Everything it remembers"].click()
    assert len(Memory().facts) == 1 and b["Everything it remembers"].text() == "Click again to remove"
    for name in ("Everything it remembers", "Logs", "Logs", "Tasks in the command bar", "Tasks in the command bar"):
        b[name].click()
    assert Memory().facts == [] and not old.exists() and forgot == [1]


def test_import_is_shown_before_it_is_saved(net):  # noqa: F811
    w = window()
    go(w, "advanced")
    box = next(x for x in w.panes["advanced"].findChildren(type(w.found)) if hasattr(x, "take"))
    box.take(json.dumps({"jester_settings": 1, "settings": {"limits.max_steps": 12, "safety.approval_default": "allow"}}))
    assert w.edits.pending == {"limits.max_steps": 12} and "Left out" in w.status.text() and saved().limits["max_steps"] == 40
    assert row(w, "limits.max_steps").number.box.text() == "12"
    w._save()
    assert saved().limits["max_steps"] == 12


def test_start_with_the_computer_is_off_until_you_save_it(net):  # noqa: F811
    from jester_desktop import autostart
    if os.name == "nt":
        pytest.skip("would write this computer's registry")
    w = window()
    r = row(w, "startup.autostart")
    assert not r.control.isChecked()
    r.control.click()
    assert not autostart.enabled()
    w._save()
    assert autostart.enabled()
    r.control.click()
    w._save()
    assert not autostart.enabled()


def test_closing_with_changes_asks(net, monkeypatch):  # noqa: F811
    w = window()
    row(w, "log.screenshots").control.click()
    asked = []
    monkeypatch.setattr(type(w), "_leaving", lambda self: asked.append(1) or False)
    w.reject()
    assert asked and w.isVisible()
    w._discard()
    w.reject()
    assert len(asked) == 1 and not w.isVisible()


# ---------------------------------------------------------------- the running app

def test_saved_settings_work_at_once(app_cfg, monkeypatch, tmp_path):  # noqa: F811
    from dataclasses import replace
    from jester_desktop import app as appmod
    app = appmod.DesktopApp(app_cfg, resident=True)
    try:
        hud = app.hud
        w0 = hud.width()
        new = replace(app_cfg, appearance={**app_cfg.appearance, "size": 150, "position": "bottom-right", "orb": "ring", "cursor": False},
                      desktop={**app_cfg.desktop, "hotkeys": {**app_cfg.desktop["hotkeys"], "talk": "<f9>"}, "reduce_motion": "on"},
                      log={**app_cfg.log, "history": 1}, schedules={**app_cfg.schedules, "evening": "20:15"})
        app.bar.history = ["a", "b", "c"]
        app._apply(new)
        assert hud._size == 1.5 and hud.width() > w0 and hud.view.up and hud.view.orb == "ring" and not hud.cursor_view.show_cursor
        assert hud.view.reduce_motion and app.session.guard.hotkeys["talk"] == "<f9>" and "F9" in app.bar.hint
        assert app.bar.history == ["c"]
        from jester_core import schedule
        assert schedule.PART_TIMES["evening"] == "20:15"
        app._apply(app_cfg)
        assert hud.width() == w0 and not hud.view.up and app.session.guard.hotkeys["talk"] == "<ctrl>+<alt>+v"
    finally:
        app.quit()
        schedule.use_times({})


@pytest.mark.parametrize("size", [80, 100, 200])
@pytest.mark.parametrize("position", ["top", "top-left", "top-right", "bottom", "bottom-left", "bottom-right"])
def test_the_pill_is_on_the_screen_wherever_you_put_it(position, size, monkeypatch):
    from jester_desktop.app import ensure_qapp
    from jester_desktop.hud import window as hw
    ensure_qapp()
    monkeypatch.setattr(hw, "_keep_offset", lambda at: None)
    hud = hw.HudWindow(reduce_motion=True)
    hud.style({"position": position, "size": size})
    hud.view.update({"state": "approval", "text": "Send the email to Asha?", "buttons": ["approve", "cancel"]})
    hud.view.tick(0.1)
    hud.place()
    pill = hud.view.input_rects()[0].translated(hud.pos())
    screen = hud._active_screen().availableGeometry()
    assert screen.contains(pill), (screen, pill)
    x = pill.center().x() - screen.center().x()
    assert (pill.center().y() < screen.center().y()) == position.startswith("top")
    if pill.width() < screen.width() / 2:
        assert ("left" in position) == (x < -5) and ("right" in position) == (x > 5)
    approve = hud.view._rects or hud.view._layout()
    at = approve["btn:approve"].center() * hud.view.scale
    assert hud.view.hit(at.x(), at.y()) == "btn:approve"            # clicks land where it is drawn
    hud.close()


def test_a_remembered_place_on_a_screen_that_is_gone(monkeypatch):
    from jester_desktop.app import ensure_qapp
    from jester_desktop.hud import window as hw
    ensure_qapp()
    monkeypatch.setattr(hw, "_kept_offset", lambda: QPoint(5000, 4000))
    hud = hw.HudWindow(reduce_motion=True)
    hud.remember_place()
    hud.view.update({"state": "ready", "text": "Ready"})
    hud.view.tick(0.1)
    hud.place()
    assert hud._active_screen().availableGeometry().intersects(hud.view.input_rects()[0].translated(hud.pos()))
    hud.close()


def test_your_time_to_answer_does_not_run_faster():
    from jester_desktop.app import ensure_qapp
    from jester_desktop.hud.view import HudView
    ensure_qapp()
    v = HudView(True)
    v.style({"speed": 200})
    v.update({"state": "approval", "text": "Send?", "buttons": ["approve", "cancel"]})
    v.tick(1.0)
    assert v.ring_t == 1.0


# ---------------------------------------------------------------- the command line

def test_the_command_line_has_the_same_settings(net, capsys):  # noqa: F811
    from jester_desktop.cli import main
    assert main(["config", "set", "limits.max_steps", "12"]) == 0 and saved().limits["max_steps"] == 12
    assert main(["config", "set", "limits.max_steps", "0"]) == 1 and "between" in capsys.readouterr().err
    assert main(["config", "set", "safety.approval_default", "allow"]) == 1
    assert main(["config", "set", "limits.max_cost_usd", "none"]) == 0 and config.limit(saved().limits, "max_cost_usd") is None
    assert main(["config", "set", "voice.stop_words", "thamba,", "bandh"]) == 0 and saved().voice["stop_words"] == ["thamba", "bandh"]
    assert main(["config", "set", "safety.out_of_scope", "send=ask"]) == 0 and saved().safety["out_of_scope"] == {"send": "ask"}
    capsys.readouterr()
    assert main(["config", "list", "steps"]) == 0
    assert "* limits.max_steps" in capsys.readouterr().out
    assert main(["config", "get", "limits.max_steps"]) == 0 and "default: 40" in capsys.readouterr().out
    assert main(["config", "reset", "limits.max_steps"]) == 0 and saved().limits["max_steps"] == 40


def test_text_size():
    from jester_desktop import look
    try:
        look.set_text_size(150)
        assert "font-size: 21px" in look.style() and look.sized(14) == 21
    finally:
        look.set_text_size(100)
    assert look.style() == look.STYLE
