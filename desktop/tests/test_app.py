"""The whole app, started the way you start it. Only the microphone and the global keys are left out."""
import json
import sys
import time

import pytest
from jester_core.config import load
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_desktop import app as appmod
from jester_desktop.runner import Session
from PySide6.QtCore import QTimer


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(Session, "start_listening", lambda self: False)
    monkeypatch.setattr(appmod.DesktopApp, "hands_free_wanted", lambda self: False)
    cfg = load(None)
    cfg.browser["port"] = 0
    cfg.providers["fake"] = {"kind": "fake"}
    cfg.roles = {"planner": ["fake:m"]}
    cfg.planner["chooser"] = False
    return cfg


def test_the_app_starts_and_quits(cfg, monkeypatch):
    seen = []
    quit_ = appmod.DesktopApp.quit

    def look(self):
        self.open_tools()
        self.reload_tools()
        self.reload_config()
        self.open_setup()
        self._tools.close()
        self._setup.close()
        seen.append(self.session.resident)
        quit_(self)
    exec_ = appmod.DesktopApp.exec

    def run(self):
        QTimer.singleShot(300, lambda: look(self))
        return exec_(self)
    monkeypatch.setattr(appmod.DesktopApp, "exec", run)
    assert appmod.run_resident(cfg, say=lambda text: None) == 0
    assert seen == [True]


@pytest.mark.parametrize("needs_setup", [True, False])
def test_without_tray_or_hotkeys_setup_cannot_dismiss_the_only_bar(cfg, monkeypatch, needs_setup):
    from jester_core import onboard
    cfg.voice.update(hands_free=False, asked=False)
    monkeypatch.setattr(onboard, "needs_setup", lambda _: needs_setup)
    monkeypatch.setattr(appmod.DesktopApp, "add_tray", lambda self: False)
    seen = []

    def run(app):
        def check():
            dialog = app._setup
            seen.append((dialog.isVisible(), app.bar.isVisible()))
            dialog.close()
            seen.append((dialog.isVisible(), app.bar.isVisible()))
            app.bar.close_bar()
        app.later(350, check)
        app.later(5000, app.quit)
        return app.qapp.exec()

    monkeypatch.setattr(appmod.DesktopApp, "exec", run)
    assert appmod.run_resident(cfg, say=lambda text: None) == 0
    assert seen == [(True, False), (False, True)]


def test_closed_settings_windows_do_not_pile_up_in_memory(cfg):
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    app = appmod.DesktopApp(cfg, resident=True)
    try:
        app.open_setup()
        first = app._setup
        app.open_setup()
        assert app._setup is first                          # still open: the same one
        first.close()
        app.open_setup()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert app._setup is not first and not shiboken6.isValid(first)
        app._setup.close()
    finally:
        app.quit()


def test_checking_for_updates_only_tells(cfg, monkeypatch):
    from jester_desktop import updater
    answers = [updater.Offer("9.0.0"), None]
    monkeypatch.setattr(updater, "look", lambda: answers.pop(0))
    app = appmod.DesktopApp(cfg, resident=True)
    try:
        assert len(answers) == 2           # nothing is asked by itself
        for text in ("9.0.0 is out", "newest version"):
            app.check_updates()
            for _ in range(200):
                app.qapp.processEvents()
                if text in app._setup.about.updates.note.text():
                    break
                time.sleep(0.01)
            assert text in app._setup.about.updates.note.text()
        assert app._setup.page_ids[app._setup.shell.pages.currentIndex()] == "about"
    finally:
        app.quit()


def test_one_task_and_out(cfg, monkeypatch):
    """`jester "do X"`"""
    from jester_core.datatypes import Observation
    from jester_desktop.device import DesktopDevice
    from PIL import Image
    monkeypatch.setattr(DesktopDevice, "begin_task", lambda self: None)
    monkeypatch.setattr(DesktopDevice, "observe", lambda self: Observation(
        "desktop", 640, 480, [], 0.0, "Mail", "Inbox", True, Image.new("RGB", (640, 480))))
    done = '{"actions": [{"action": "done", "summary": "Nothing to do", "success": true}]}'
    router = Router(cfg, providers={"fake": FakeProvider("fake", script=[done] * 3)})
    res = appmod.run_once(cfg, "look at the inbox", router=router, warn=lambda text: None)
    assert res is not None and res.success and res.summary.startswith("Nothing to do")


def test_no_timer_outlives_the_app(cfg):
    """A timer that fired after the app was gone called into freed memory: a crash, about once in twenty runs."""
    from PySide6.QtCore import QObject
    app = appmod.DesktopApp(cfg, resident=True)
    ran = []
    app.later(5, lambda: ran.append("late"))
    app._mic_timer.start()
    app.quit()
    assert not [t for t in app.bridge.findChildren(QTimer) if t.isActive()]
    for _ in range(20):
        app.qapp.processEvents()
        time.sleep(0.002)
    assert ran == [] and not issubclass(appmod.DesktopApp, QObject)


def test_timers_never_hold_a_method_weakly():
    """`timeout.connect(self.method)` and `singleShot(ms, x.method)` are only safe when the object is a QObject."""
    import re
    from pathlib import Path
    src = (Path(appmod.__file__)).read_text(encoding="utf-8")
    assert not re.findall(r"(timeout\.connect|singleShot\([^,]+,\s*)\(?(self|app)\.[\w.]+\)", src)


def test_stop_ends_a_long_text_half_way():
    from jester_desktop.input import InputDriver
    typed: list[str] = []

    class Quiet(InputDriver):
        def __init__(self):
            from jester_desktop.input import InjectionLog
            self.log = InjectionLog()

        def _type(self, text):
            typed.append(text)

    d = Quiet()
    d.cancelled = lambda: len(typed) == 2
    with pytest.raises(RuntimeError, match="interrupted after 64 of 500"):
        d.type_text("x" * 500)
    assert len(typed) == 2


def test_measure_says_how_fast_it_is_and_leaves_your_files_alone(capsys, tmp_path):
    from jester_desktop import cli
    assert cli.main(["measure", "--idle", "0.5", "--out", str(tmp_path / "m.txt")]) == 0
    got = json.loads((tmp_path / "m.txt").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert got["idle_mb"] > 20 and got["idle_cpu"] < 60 and got["bar_ms"] < 2000 and (sys.platform == "darwin" or got["ready_s"] > 0)
    assert "from the click to the pill" in capsys.readouterr().out or sys.platform == "darwin"


def test_python_tidies_up_only_in_the_thread_of_the_windows():
    import gc
    import threading

    qapp = appmod.ensure_qapp()
    assert not gc.isenabled()                                # no thread does it by chance
    seen = []

    class Loop:
        def __init__(self):
            self.me = self

        def __del__(self):
            seen.append(threading.current_thread() is threading.main_thread())

    def busy():
        for _ in range(5000):
            Loop()
    t = threading.Thread(target=busy)
    t.start()
    t.join()
    assert seen == []
    appmod.tidy()
    qapp.processEvents()
    assert len(seen) >= 4000 and all(seen)


@pytest.mark.skipif(sys.platform == "darwin", reason="Cmd+A works in every Mac text box")
@pytest.mark.parametrize("full,keys", [(False, ["mod+a", "backspace"]), (True, ["mod+a", "backspace", "ctrl+home", "ctrl+shift+end", "backspace"])])
def test_a_box_that_ignores_ctrl_a_is_cleared_all_the_same(full, keys):
    from jester_desktop.input import InjectionLog, InputDriver
    did = []

    class Quiet(InputDriver):
        def __init__(self):
            self.log = InjectionLog()

        def hotkey(self, keys):
            did.append("+".join(keys))

        def _type(self, text):
            did.append(text)
    d = Quiet()
    d.still_full = lambda: full
    d.type_text("new", clear=True)
    assert did == [*keys, "new"]


def until(done, seconds=10):
    from PySide6.QtWidgets import QApplication
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    return done()


def test_settings_and_tools_find_the_same_connected_programs(cfg):
    app = appmod.DesktopApp(cfg, resident=True)
    try:
        app.open_setup()
        app._setup.open_agents()
        w = app._tools
        assert w.shell.pages.currentIndex() == w.agents_index
        assert until(lambda: w.agents.scanned) and w.agents.link is app.agents() and not app.agents().address      # nothing is open without a program
        app.agents().connect_program("codex")
        assert app.agents().address
        w.close()
        app.open_tools(agents=True)
        assert app._tools.agents.link is app.agents()
    finally:
        app.quit()
    assert not app.agents().address


def test_the_programs_you_connected_are_served_from_the_start_and_shown_while_they_see(cfg):
    from jester_desktop import agent_home
    app = appmod.DesktopApp(cfg, resident=True)
    app.start_agents()
    assert app._agent_link is None                                  # none connected: nothing is loaded
    agent_home.make_key("codex")
    agent_home.remember("codex", name="Codex", share="after")
    try:
        app.start_agents()
        link = app._agent_link
        assert until(lambda: link.address) and app._share_pill is None and not app._agents_said        # there, and allowed nothing
        p = link.programs["codex"]
        link.give(p)
        assert app._agents_said == "Codex has access" and app._share_pill.isVisible() and "Codex can see your screen" in app._share_pill.said.text()
        link.choose(p, share="off")
        assert not app._share_pill.isVisible() and app._agents_said
        link.choose(p, share="demand")
        app._share_pill.stop.click()
        assert not link.on(p) and not app._share_pill.isVisible() and not app._agents_said
    finally:
        app.quit()


def test_settings_search_reveals_tool_controls_without_activating_them(cfg):
    from PySide6.QtWidgets import QApplication, QPushButton
    from jester_desktop.setup_window import _TOOL_LINKS

    app = appmod.DesktopApp(cfg, resident=True)
    try:
        app.open_setup()
        setup = app._setup
        app.open_tools()
        win = app._tools
        win.resize(890, 520)
        for page, title, widget, aliases in _TOOL_LINKS:
            setup._search(aliases[0])
            QApplication.processEvents()
            match, = (b for b in setup.found.findChildren(QPushButton)
                      if b.text() == f"{page} → {title}" and not b.isHidden())
            match.click()
            for _ in range(3):
                QApplication.processEvents()
            pane = win.shell.pages.currentWidget()
            target = getattr(win, widget)
            assert pane.isAncestorOf(target) and target.isVisible()
            assert pane.viewport().rect().contains(target.mapTo(pane.viewport(), target.rect().center())), title
        assert not (win.agent_link and win.agent_link.address) and not win.allow_team.isChecked() and not win.learn.isChecked()
        assert not setup.edits.pending and not win.estimate_note.text()
    finally:
        app.quit()


@pytest.mark.parametrize("page,setup", [("external-agents", False), ("parallel", True)])
def test_launch_a_tools_page_without_grant_or_losing_command_bar(cfg, monkeypatch, page, setup):
    from jester_core import onboard
    from jester_desktop.cli import build_parser
    cfg.voice.update(hands_free=False, asked=True)
    monkeypatch.setattr(onboard, "needs_setup", lambda _: setup)
    monkeypatch.setattr(appmod.DesktopApp, "add_tray", lambda self: False)
    args = build_parser().parse_args(["app", "--open-tools", page])
    results = []

    def run(app):
        def check():
            try:
                if setup:
                    results.append(app._setup.isVisible() and not app.bar.isVisible())
                    app._setup.close()
                tools = app._tools
                expected = tools.agents_index if page == "external-agents" else tools.parallel_index
                results.append(tools.isVisible() and tools.shell.pages.currentIndex() == expected)
                results.append(not app.bar.isVisible() and not (tools.agent_link and tools.agent_link.address) and not tools.allow_team.isChecked())
                tools.close()
                results.append(app.bar.isVisible())
                app.bar.close_bar()
            finally:
                app.quit()
        app.later(350, check)
        app.later(5000, app.quit)
        return app.qapp.exec()

    monkeypatch.setattr(appmod.DesktopApp, "exec", run)
    assert appmod.run_resident(cfg, tools_page=args.open_tools, say=lambda _: None) == 0
    assert results == [True] * (4 if setup else 3)
