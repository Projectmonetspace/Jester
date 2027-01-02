"""“Restart as administrator”: one click, Windows' own question, and never two Jesters or none."""
import argparse
import os
import subprocess
import sys

import pytest

from jester_desktop import autostart, cli, elevate
from test_agents_page import connect, page, until  # noqa: F401


def pane(page, monkeypatch, can=True):  # noqa: F811
    monkeypatch.setattr(elevate, "can", lambda: can)
    card = connect(page)
    card.manage_btn.click()
    return card, card.panel


def test_the_button_is_only_there_where_it_helps(page, monkeypatch):  # noqa: F811
    _, panel = pane(page, monkeypatch)
    assert panel.admin_btn.text() == "Restart as administrator" and panel.admin.isVisibleTo(panel)


def test_no_button_elsewhere(page, monkeypatch):  # noqa: F811
    _, panel = pane(page, monkeypatch, can=False)
    assert not panel.admin.isVisibleTo(panel)


def test_this_jester_quits_only_when_the_other_is_on_its_way(page, monkeypatch):  # noqa: F811
    card, panel = pane(page, monkeypatch)
    quits, answers = [], ["You said no to Windows' question. Nothing was changed.", ""]
    monkeypatch.setattr(page, "quit", lambda: quits.append(1))
    monkeypatch.setattr(elevate, "start", lambda window=0: answers.pop(0))
    panel.admin_btn.click()
    assert until(lambda: panel.admin_btn.isEnabled()) and not quits and "said no" in card.note.text()
    panel.admin_btn.click()
    assert until(lambda: quits) and quits == [1]


def test_not_in_the_middle_of_a_task(page, monkeypatch):  # noqa: F811
    card, panel = pane(page, monkeypatch)
    monkeypatch.setattr(page, "not_now", lambda: "A task is running. Let it finish or stop it first.")
    monkeypatch.setattr(elevate, "start", lambda window=0: pytest.fail("started"))
    panel.admin_btn.click()
    assert "A task is running" in card.note.text()


def test_the_other_one_waits_and_has_the_same_home(monkeypatch):
    monkeypatch.setenv("JESTER_HOME", "/some where")
    before = autostart.command()
    got = elevate.command()
    assert got[:len(before)] == before and got[len(before):] == ["--after", str(os.getpid()), "--open-tools", "external-agents", "--home", "/some where"]
    args = cli.build_parser().parse_args(got[got.index("app"):])
    assert args.after == os.getpid() and args.home == "/some where" and args.open_tools == "external-agents"


def test_it_starts_after_the_first_has_ended(monkeypatch, tmp_path):
    first = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
    seen = []
    monkeypatch.setenv("JESTER_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "cmd_app", lambda args: seen.append((first.poll(), os.environ["JESTER_HOME"])) or 0)
    real = cli.build_parser
    monkeypatch.setattr(cli, "build_parser", lambda: real())
    parser = argparse.ArgumentParser.parse_args
    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", lambda self, *a, **k: _with(parser(self, *a, **k), cli.cmd_app))
    assert cli.main(["app", "--after", str(first.pid), "--home", str(tmp_path / "other")]) == 0
    if sys.platform != "win32":
        first.wait(5)
    assert seen and seen[0][1] == str(tmp_path / "other")
    assert seen[0][0] is not None or sys.platform == "darwin"


def _with(args, func):
    args.func = func
    return args


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_windows_says_what_this_account_is():
    assert elevate._kind() in (1, 2, 3) and isinstance(elevate.raised(), bool)
    assert not (elevate.raised() and elevate.can())


@pytest.mark.skipif(sys.platform == "win32", reason="other systems")
def test_nowhere_else():
    assert not elevate.raised() and not elevate.can()
