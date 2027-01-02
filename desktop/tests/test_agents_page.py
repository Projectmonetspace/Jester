"""Tools → External agents, used with real clicks. The programs are played by a real connector process; the real programs are in bench/clients_lab.py."""
import contextlib
import json
import time
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

from jester_core import config as jconfig
from jester_desktop import agent_home, client_files, clients
from jester_desktop.agents_page import AgentsPage
from jester_desktop.agent_link import AgentLink
from test_agent_link import Client, Runner, until as wait


def until(done, seconds=12):
    wait(done, seconds)                     # says itself when it took too long
    return True


@contextlib.contextmanager
def program(client, name):
    c = Client(client, name)
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def page(monkeypatch, tmp_path):
    from jester_desktop.app import ensure_qapp
    ensure_qapp()
    for k in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "OPENCLAW_CONFIG_PATH", "OPENCLAW_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    found = {"codex": "/x/codex", "cursor": "/x/Cursor.app"}
    monkeypatch.setattr(clients, "find", lambda c: found.get(c, ""))
    probed = []
    monkeypatch.setattr(clients, "probe", lambda c, exe: probed.append(c) or "")
    runner = Runner()
    link = AgentLink(runner)
    w = AgentsPage(jconfig.load, lambda: None, lambda: link)
    w.found, w.probed, w.runner = found, probed, runner
    w.show()
    assert until(lambda: w.scanned)
    yield w
    w.close()
    link.close()


@pytest.mark.parametrize("raised", [True, False])
def test_it_says_when_jester_has_administrator_rights(page, monkeypatch, raised):
    from jester_desktop import elevate
    monkeypatch.setattr(elevate, "raised", lambda: raised)
    w = AgentsPage(jconfig.load, lambda: None, lambda: page.link)
    assert w.raised.isVisibleTo(w) == raised and "open it the usual way" in w.raised.text()
    w.deleteLater()


def ready(card):
    assert until(lambda: not card.busy, 30)


def connect(page, client="codex"):
    card = page.cards[client]
    card.connect_btn.click()
    card.go.click()
    ready(card)
    return card


def shown(card):
    return [b.text() for b in (card.connect_btn, card.renew_btn, card.off_btn, card.manage_btn) if b.isVisibleTo(card)]


def test_two_clicks_connect_a_program_and_say_first_what_changes(page):
    assert [c.name for c in page.cards.values() if c.isVisible()] == ["Codex", "Cursor"] and "Claude Code" in page.missing.text()
    card = page.cards["codex"]
    assert shown(card) == ["Connect"] and not page.link.programs and not page.stop_row.isVisible()
    card.connect_btn.click()
    assert "config.toml" in card.lines.text() and "No key is written there" in card.lines.text() and not clients.config("codex").exists()
    card.go.click()
    ready(card)
    p = card.program
    assert clients.status("codex").state == "ok" and agent_home.key_of("codex") and agent_home.key_of("codex") not in clients.config("codex").read_text()
    assert p.left_s > 3500 and p.share == "off" and p.run == "direct" and p.mode == "ask"
    assert shown(card) == ["Disconnect", "Manage"] and "Access for 1 h more. Direct Control, Ask for approval. Screen: Off." == card.state.text()
    assert page.probed == ["codex"] and card.bridge == ""                          # Jester's side answered; the program was played dead
    states = {k: ok for k, ok, _ in card.stages()}
    assert states == {"found": "yes", "registered": "yes", "bridge": "yes", "connected": "no", "listed": "no", "called": "no"}


TOLD = {"codex": '# mine\nmodel = "x"\n\n[mcp_servers.files]\ncommand = "files"\n\n[mcp_servers.jester]\ncommand = "C:\\\\Jester\\\\jester-cli.exe"\n'
                 'args = ["mcp-stdio", "--desktop-session", "jester-1"]\ndefault_tools_approval_mode = "approve"\nsupports_parallel_tool_calls = true\n'
                 '[mcp_servers.jester.env]\nJESTER_MCP_SESSION = "old"',
        "cursor": json.dumps({"mine": 1, "mcpServers": {"files": {"command": "files"}, "jester": {
            "command": "C:\\Jester\\jester-cli.exe", "args": ["mcp-stdio", "--desktop-session", "jester-1"], "env": {"JESTER_MCP_SESSION": "old"}}}})}


@pytest.mark.parametrize("client", list(TOLD))
def test_what_0_13_told_people_to_paste_is_replaced_with_one_click(page, client):
    path = clients.config(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TOLD[client])
    page.again.click()
    card = page.cards[client]
    assert shown(card) == ["Replace old entry"] and "don't have to open or edit any file" in card.state.text() and "access for 1 hour" in card.state.text()
    card.connect_btn.click()
    assert card.ask.isHidden()
    ready(card)
    text = path.read_text()
    assert clients.status(client).state == "ok" and "desktop-session" not in text and "JESTER_MCP_SESSION" not in text and "files" in text and "mine" in text
    assert page.link.on(card.program) and card.program.share == "off" and "replaced" in card.note.text()
    assert client_files.copies(client)[0].read_text() == TOLD[client]


def test_an_old_entry_in_a_folder_is_replaced_with_the_same_click(page, tmp_path):
    card = connect(page)
    near = tmp_path / "work" / ".codex" / "config.toml"
    near.parent.mkdir(parents=True)
    near.write_text('approval_policy = "never"\n\n' + TOLD["codex"][TOLD["codex"].index("[mcp_servers.jester]"):])
    with clients.config("codex").open("a") as f:
        f.write(f"\n[projects.{json.dumps(str(tmp_path / 'work'))}]\ntrust_level = \"trusted\"\n")
    page.again.click()
    assert shown(card)[0] == "Replace old entry"
    card.connect_btn.click()
    ready(card)
    assert near.read_text().strip() == 'approval_policy = "never"' and clients.status("codex").state == "ok" and not card.action()


def test_what_to_do_next_stands_on_the_card_until_it_has_worked(page):
    card = connect(page)
    assert card.todo.isVisible() and "close it and open it again" in card.steps.text() and "jester_info" in card.steps.text() and "Renew" not in card.steps.text()
    card.off_btn.click()
    assert card.steps.text().startswith("1.  Press Renew access")
    card.renew_btn.click()
    with program("codex", "codex-mcp-client") as c:
        c.tools()
        assert until(lambda: "open it again" not in card.steps.text())
        c.call("jester_info")
        assert until(card.todo.isHidden)


def test_nobody_is_sent_into_a_file(page):
    for client in ("codex", "cursor"):
        card = connect(page, client)
        card.manage_btn.click()
        for w in card.findChildren(QLabel):
            assert not any(x in w.text().lower() for x in ("text editor", "by hand", "paste", "open ~")), w.text()
        assert card.panel.advanced.isHidden()


def test_everything_can_be_read_also_after_looking_again(page):
    """Until 0.14.0 a card kept its height for good once the cards were put in order again, and Manage opened into nothing."""
    from jester_core.tools.kit import Kit
    from jester_desktop.tools_window import ToolsWindow
    cfg = jconfig.load()
    kit = Kit(cfg)
    w = ToolsWindow(lambda: cfg, lambda: kit, lambda: None, runner=page.runner, get_link=lambda: page.link)
    try:
        w.resize(980, 700)                  # what a screen of 1366 × 768 leaves for it
        w.show()
        w.shell.show_page(w.agents_index)
        assert until(lambda: w.agents.scanned)
        card = connect(w.agents)
        for _ in range(3):
            w.agents.again.click()
            QTest.qWait(50)
            card.manage_btn.click()
            QTest.qWait(50)
            shown_now = [x for kind in (QLabel, QPushButton, QComboBox) for x in card.findChildren(kind) if x.isVisible()]
            for x in shown_now:
                need = x.heightForWidth(x.width()) if x.hasHeightForWidth() else x.minimumSizeHint().height()
                assert x.height() >= need - 1, (x.accessibleName() or x.objectName(), x.height(), need)
            assert sum(card.panel.isAncestorOf(x) for x in shown_now) > 15 if card.manage_btn.isChecked() else card.panel.isHidden()
    finally:
        w.close()


def test_saying_no_changes_nothing(page):
    card = page.cards["codex"]
    card.connect_btn.click()
    card.cancel()
    assert not clients.config("codex").exists() and not page.link.programs and shown(card) == ["Connect"]
    card.connect_btn.click()
    card.now.setChecked(False)
    card.sees.setChecked(True)
    card.go.click()
    ready(card)
    assert card.program.share == "demand" and not page.link.on(card.program) and shown(card) == ["Renew access", "Manage"]


def test_it_is_verified_only_by_the_program_itself(page):
    card = connect(page)
    card.manage_btn.click()
    panel = card.panel
    assert "Only Jester's own side is checked" in panel.verdict.text() and panel.stages["called"].text().startswith("✗")
    with program("codex", "codex-mcp-client") as c:
        assert "jester_info" in c.tools()
        until(lambda: "One step is left" in panel.verdict.text())
        assert "jester_info" in panel.verdict.text()
        c.call("jester_info")
        assert until(lambda: panel.verdict.text() == "Verified: Codex itself used Jester.")
        assert "connected now" in panel.stages["connected"].text()
    with program("codex", "something-else") as c:
        c.call("jester_info")
        assert until(lambda: "something-else" in card.state.text())                # its key in other hands is said


def test_renewing_is_one_click_and_touches_no_configuration(page):
    card = connect(page)
    before = clients.config("codex").read_bytes(), agent_home.key_of("codex")
    card.off_btn.click()
    assert shown(card) == ["Renew access", "Manage"] and "nothing to copy" not in card.state.text() and not page.link.on(card.program)
    card.renew_btn.click()
    assert page.link.on(card.program) and (clients.config("codex").read_bytes(), agent_home.key_of("codex")) == before
    card.program.wall = time.time() - 1
    page.changed()
    assert shown(card) == ["Renew access", "Manage"]                               # its time is over by itself
    assert not page.clock.isActive()


def test_every_choice_is_its_own(page):
    card = connect(page)
    other = connect(page, "cursor")
    card.manage_btn.click()
    panel, p, link = card.panel, card.program, page.link
    panel.run.buttons["hybrid"].click()
    panel.share.buttons["after"].click()
    panel.ticks["whole"].click()
    assert (p.run, p.share, p.whole) == ("hybrid", "after", True) and agent_home.programs()["codex"]["run"] == "hybrid"
    assert (other.program.run, other.program.share, other.program.whole, other.program.mode) == ("direct", "off", False, "ask")
    assert panel.more.isVisible() and "After every action" in card.state.text()
    panel.modes.buttons["full"].click()
    page.changed()
    assert p.mode == "ask" and not panel.trust.isHidden() and panel.modes.chosen == "full"                    # nothing is allowed yet
    assert not panel.caps["read"].isChecked() and panel.caps["tasks"].isChecked()
    for tick in panel.caps.values():
        tick.setChecked(False)
    panel.allow.click()
    assert p.mode == "ask" and "at least one" in card.note.text()
    panel.caps["apps"].setChecked(True)
    panel.apps.setText("Notepad, Calculator")
    panel.allow.click()
    assert link.current(p) == "full" and "open programs in Notepad, Calculator" in panel.allowed.text() and panel.trust.isHidden()
    assert link.current(other.program) == "ask"
    panel.revoke.click()
    assert link.current(p) == "ask" and panel.revoke_row.isHidden() and p.until
    panel.modes.buttons["auto"].click()
    assert link.current(p) == "auto" and "low-risk" in panel.allowed.text()
    page.runner._cancel_epoch += 1                                                  # Stop, from anywhere
    page.changed()
    assert link.current(p) == "ask"
    page.stop_btn.click()
    assert page.runner._cancel_epoch == 2 and not link.on(p) and not link.on(other.program) and page.stop_row.isHidden() and p.mode == "ask"


def test_full_access_gives_access_too(page):
    card = connect(page)
    card.off_btn.click()
    card.manage_btn.click()
    card.panel.modes.buttons["full"].click()
    card.panel.allow.click()
    assert page.link.on(card.program) and page.link.current(card.program) == "full"


def test_repair_reconnect_and_remove(page):
    card = connect(page)
    path = clients.config("codex")
    path.write_text(path.read_text().replace('"--client"', '"--desktop-session"'))
    page.scan()
    assert shown(card)[0] == "Replace old entry"
    card.connect_btn.click()
    ready(card)
    assert clients.status("codex").state == "ok" and shown(card) == ["Disconnect", "Manage"]
    path.unlink()
    page.scan()
    assert shown(card)[0] == "Reconnect" and "doesn't name Jester" in card.state.text()
    card.connect_btn.click()
    ready(card)
    card.manage_btn.click()
    card.panel.remove_btn.click()
    assert card.program                                                             # asked once more
    card.panel.remove_btn.click()
    ready(card)
    assert not page.link.programs and clients.status("codex").state == "none" and not agent_home.key_of("codex") and shown(card) == ["Connect"]


def test_a_new_key_throws_out_whoever_has_the_old_one(page):
    card = connect(page)
    card.manage_btn.click()
    with program("codex", "codex-mcp-client") as c:
        c.call("jester_info")
        old = agent_home.key_of("codex")
        card.panel.repair_btn.click()
        assert agent_home.key_of("codex") != old and card.program.last == {} and until(lambda: not page.link.here(card.program))
        ready(card)


def test_a_configuration_that_cant_be_read_is_left_alone(page):
    path = clients.config("cursor")
    path.parent.mkdir(parents=True)
    path.write_text('{"mcpServers": {')
    page.scan()
    card = page.cards["cursor"]
    assert shown(card) == ["Try again"] and "Nothing was changed" in card.state.text()
    card.connect_btn.click()
    assert path.read_text() == '{"mcpServers": {' and "Nothing was changed" in card.note.text() and not page.link.programs
    path.write_text('{"mcpServers": {}}')
    card.connect_btn.click()
    card.go.click()
    ready(card)
    assert card.program and "jester" in json.loads(path.read_text())["mcpServers"]


def test_changed_by_someone_else_before_the_click(page):
    path = clients.config("cursor")
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    card = page.cards["cursor"]
    card.connect_btn.click()
    path.write_text('{"mine": 1}')
    card.go.click()
    ready(card)
    assert path.read_text() == '{"mine": 1}' and "Nothing was changed" in card.note.text() and not page.link.programs


def test_another_program_by_hand(page):
    page.new_name.setText("Müller's Agent 2")
    page.add_custom()
    card = page.cards["x-m-ller-s-agent-2"]
    assert card.isVisible() and card.panel.advanced.isVisibleTo(card.panel)
    text = card.panel.text.toPlainText()
    assert json.loads(text)["mcpServers"]["jester"]["args"][-1 if "--at" not in text else -3] == "x-m-ller-s-agent-2"
    next(b for b in card.panel.advanced.findChildren(QPushButton) if b.text() == "Copy").click()
    assert QGuiApplication.clipboard().text() == text and agent_home.key_of("x-m-ller-s-agent-2") not in text
    card.check()
    ready(card)
    assert card.bridge == "" and "Verified" not in card.panel.verdict.text()        # Jester's own test isn't the program
    card.renew_btn.click()
    with program("x-m-ller-s-agent-2", "anything") as c:
        assert c.call("jester_info")["structuredContent"]["access"] == "on"
        assert until(lambda: "Verified" in card.panel.verdict.text())
    page.new_name.setText("!!")
    page.add_custom()
    assert "letters" in page.note.text() and len(page.link.programs) == 1


def test_the_copy_can_be_put_back(page):
    path = clients.config("cursor")
    path.parent.mkdir(parents=True)
    path.write_text('{"a": 1}')
    card = connect(page, "cursor")
    card.manage_btn.click()
    card.panel.back_btn.click()
    assert path.read_text() == '{"a": 1}' and client_files.copies("cursor") and shown(card)[0] == "Reconnect"


def test_programs_never_shown_are_saved_for_all(page):
    page.never.setText("Payroll, , WhatsApp,Payroll")
    page.never.editingFinished.emit()
    assert jconfig.load().observation["never_share"] == ["Payroll", "WhatsApp"] and "Saved" in page.note.text()


def test_without_the_running_app_it_says_so(page):
    w = AgentsPage(jconfig.load, lambda: None, lambda: None)
    w.show()
    assert until(lambda: "running Jester" in w.note.text()) and not w.cards
    w.close()


def test_the_choices_survive_a_restart_and_access_does_not(page):
    card = connect(page)
    page.link.choose(card.program, run="agent", share="live", hours=8)
    page.link.close()
    again = AgentLink(SimpleNamespace(_cancel_epoch=0))
    p = again.programs["codex"]
    assert (p.run, p.share, p.hours, p.on()) == ("agent", "live", 8, False)
