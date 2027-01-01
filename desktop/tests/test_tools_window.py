import json

import pytest

from jester_core import config as jconfig
from jester_core import onboard, skills
from jester_core.tools import mcp
from jester_core.tools.kit import Kit
from PySide6.QtCore import Qt


@pytest.fixture
def qapp():
    from jester_desktop.app import ensure_qapp

    return ensure_qapp()


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    from jester_desktop.tools_window import ToolsWindow

    monkeypatch.setattr(onboard, "keychain_save", lambda name, value: name == "MY_TOKEN")
    state = {"cfg": jconfig.load(), "loads": 0}
    state["cfg"].browser["port"] = 0

    def kit():
        return state["kit"]

    def reload():
        state["loads"] += 1
        state["cfg"] = jconfig.load(state["cfg"].source or None)
        state["cfg"].browser["port"] = 0
        state["kit"] = Kit(state["cfg"], link=state["kit"].browser)
    state["kit"] = Kit(state["cfg"])
    state["kit"].browser.start()
    w = ToolsWindow(lambda: state["cfg"], kit, reload)
    w.state = state
    w.show()
    yield w
    w.close()
    state["kit"].close()


def test_folders(win, tmp_path):
    d = tmp_path / "Reports"
    d.mkdir()
    win.add_folder(str(d))
    assert win.state["loads"] == 1 and win.folders.count() == 1
    assert str(d.resolve()) in jconfig.load().files["folders"][0]
    win.add_folder("~")
    assert "too much" in win.folder_error.text() and win.folders.count() == 1
    win.folders.setCurrentRow(0)
    win.remove_folder()
    assert win.folders.count() == 0 and jconfig.load().files["folders"] == []


def test_a_connection_is_shown_in_full_before_it_is_added(win):
    win.paste.setPlainText('{"mcpServers": {"notes": {"command": "no-such-program-x", "args": ["--all"], "disabled": true,'
                           ' "env": {"MY_TOKEN": "abc"}}}}')
    win.add_server()
    assert "no-such-program-x --all" in win.mcp_note.text() and mcp.load() == {}
    win.cancel_server()
    assert mcp.load() == {} and win.add_btn.text() == "Add"
    win.add_server()
    win.add_server()
    assert mcp.load()["notes"]["env"] == {"MY_TOKEN": "${MY_TOKEN}"} and "keychain" in win.mcp_note.text()
    win.paste.setPlainText("{broken")
    win.add_server()
    assert win.mcp_note.text() and list(mcp.load()) == ["notes"]


def test_skills(win, tmp_path):
    (tmp_path / "SKILL.md").write_text("---\nname: lead-research\n---\nLook on LinkedIn first.\n\n## Verification\nThe list has 5 names.\n", encoding="utf-8")
    win.import_skill(str(tmp_path / "SKILL.md"))
    assert "only guides" in win.skill_note.text() and win.skill_list.count() == 1
    assert skills.Skills().items[0]["check"] == "The list has 5 names."
    win.skill_list.setCurrentRow(0)
    win.delete_skill()
    assert win.skill_list.count() == 0 and skills.Skills().items == []


def test_pairing_shows_a_code_until_it_is_used(win):
    import httpx

    assert "No browser" in win.browser_state.text() and (win.folder_path / "manifest.json").is_file()
    win.new_code()
    code, link = win.code.text().replace(" ", ""), win.state["kit"].browser
    assert len(code) == 6 and win.code.isVisible()
    r = httpx.post(f"http://127.0.0.1:{link.port}/pair", content=json.dumps({"code": code, "name": "Google Chrome"}),
                   headers={"Origin": "chrome-extension://" + "a" * 32}, trust_env=False)
    assert r.status_code == 200
    win.refresh()
    assert not win.code.isVisible() and "Paired with Google Chrome" in win.browser_state.text()
    win.unpair()
    assert "No browser" in win.browser_state.text()


def test_the_selection_survives_a_refresh(win):
    s = skills.Skills()
    s.save("one", "do one")
    s.save("two", "do two")
    win.refresh()
    win.skill_list.setCurrentRow(1)
    win.refresh()
    assert win.skill_list.currentItem().data(Qt.ItemDataRole.UserRole) == "two"


def test_schedules(win, monkeypatch, tmp_path):
    from jester_desktop import autostart

    woken = []
    win.on_schedules = lambda: woken.append(1)
    win.new_schedule.setText("check my email")
    win.add_schedule()
    assert "couldn't find a time" in win.schedule_note.text() and win.schedule_list.count() == 0
    win.new_schedule.setText("every day at 9 check my email")
    win.add_schedule()
    assert win.schedule_list.count() == 1 and win.new_schedule.text() == "" and woken
    win.schedule_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert not win.plan.items[0]["on"]
    win.refresh()
    assert win.schedule_list.item(0).checkState() == Qt.CheckState.Unchecked
    win.pause_schedules()
    assert win.pause_btn.text() == "Resume all" and win.plan.paused
    win.schedule_list.setCurrentRow(0)
    win.remove_schedule()
    assert win.schedule_list.count() == 0 and not win.pause_btn.isEnabled()
    turned = []
    monkeypatch.setattr(autostart, "turn", turned.append)
    win.at_login.toggle()
    assert turned == [win.at_login.isChecked()]


def test_the_firewall_that_turns_the_phone_away(win, qapp, tmp_path, monkeypatch):
    """Windows drops the phone's knock without a word: the page says so before you try, and one press lets it in."""
    import socket
    import time
    from types import SimpleNamespace

    from jester_desktop import firewall, peer
    from jester_desktop.together import Together

    wall, asked = ["closed"], []
    monkeypatch.setattr(firewall, "state", lambda port: wall[0])

    def allow(port, far=False):
        asked.append((port, far))
        if len(asked) == 1:
            return "you said no to Windows' question"
        wall[0] = "open"
        return ""

    monkeypatch.setattr(firewall, "allow", allow)
    peers = peer.Peers(port=0, folder=tmp_path / "link", name="My PC")
    win.together = Together(SimpleNamespace(cfg=win.state["cfg"], tell=lambda *a: None, kit=win.state["kit"]), peers)
    win.together._start_next = win.together._share_memory = lambda: None

    def until(ok):
        end = time.monotonic() + 5
        while not ok() and time.monotonic() < end:
            time.sleep(0.02)
        win.refresh()
        assert ok()

    try:
        win.connect_phone()
        assert "firewall turns your phone away" in win.phone_note.text() and not win.phone_wall.isHidden()
        assert asked == []                                              # nothing changes without your click
        win.phone_wall.click()
        until(lambda: not win._wall_busy)
        assert "you said no" in win.phone_note.text() and not win.phone_wall.isHidden()
        win.phone_wall.click()
        until(lambda: not win._wall_busy)
        assert "lets your phone in now" in win.phone_note.text() and win.phone_wall.isHidden()
        assert asked == [(peers.port, False)] * 2
        win.connect_phone(), win.connect_phone()                        # a new code
        assert "firewall" not in win.phone_note.text() and "Nothing from your phone" not in win.phone_note.text()
        win._shown_at -= 30
        win.refresh()
        assert "Nothing from your phone has reached" in win.phone_note.text()
        socket.create_connection(("127.0.0.1", peers.port), 5).close()
        until(lambda: peers.reached)
        assert "Nothing from your phone" not in win.phone_note.text()
    finally:
        win.together.close()


def test_connecting_a_phone(win, qapp, tmp_path, monkeypatch):
    import time
    from types import SimpleNamespace

    from fake_phone import Phone
    from jester_core import devices
    from jester_desktop import peer
    from jester_desktop.together import Together, outbox

    monkeypatch.setattr(peer, "addresses", lambda: ["192.168.1.20"])
    win.refresh()
    assert not win.phone_connect.isEnabled()               # `jester tools` in a terminal: the app does the pairing
    peers = peer.Peers(port=0, folder=tmp_path / "link", name="My PC")
    session = SimpleNamespace(cfg=win.state["cfg"], tell=lambda *a: None, kit=win.state["kit"])
    win.together = Together(session, peers)
    win.together._start_next = win.together._share_memory = lambda: None
    win.phone_connect.setEnabled(True)
    try:
        win.connect_phone()
        shown = win.phone_code.text()
        assert not win.phone_code.isHidden() and len(devices.clean_code(shown)) == 10
        assert "192.168.1.20" in win.phone_note.text() and win.phone_connect.text() == "Cancel"
        phone = Phone(peers.port)
        assert phone.pair(shown.lower()) == "" and phone.connect() == ""
        end = time.monotonic() + 5
        while not peers.connected() and time.monotonic() < end:
            time.sleep(0.02)
        win.refresh()
        assert win.phone_code.isHidden() and "Pixel 8 is connected" in win.phone_note.text()
        assert "Pixel 8" in win.phone_list.item(0).text() and "● connected" in win.phone_list.item(0).text()
        win.phone_boxes["share_memory"].setChecked(False)
        assert win.state["cfg"].devices["share_memory"] is False and win.state["cfg"].devices["approve_from_phone"] is True
        win.phone_list.setCurrentRow(0)
        win.forget_phone()
        assert win.phone_list.count() == 0 and not peers.phones and not win.phone_forget.isEnabled()
        assert not outbox().exists()
        phone.close()
    finally:
        win.together.close()


def test_parallel_page_checks_capacity_before_each_start(win, monkeypatch):
    from test_background import pc
    sent = []
    win.on_task = sent.append
    monkeypatch.setattr(type(win.kit().browser), "connected", property(lambda _: True))
    pc(monkeypatch, cpu="intel pentium silver")
    win.shell.show_page(win.parallel_index)
    assert "Pentium" in win.swarm_state.text() and "silver" in win.hardware.text()
    assert not win.swarm_run.isEnabled() and win.single_run.isEnabled()
    win.first_task.setText("check mail")
    win.single_run.click()
    assert sent == ["in the background, check mail"]
    pc(monkeypatch)
    win.check_pc()
    assert not win.allow_swarm.isChecked() and not win.swarm_run.isEnabled()
    win.allow_swarm.click()
    assert win.swarm_run.isEnabled() and jconfig.load().browser["swarm"]
    win.allow_swarm.click()
    assert not win.swarm_run.isEnabled() and not jconfig.load().browser["swarm"]
    win.allow_swarm.click()
    win.second_task.setText("read news")
    pc(monkeypatch, free=1)
    win.swarm_run.click()
    assert len(sent) == 1 and "Close other apps" in win.swarm_state.text()
    pc(monkeypatch)
    win.check_pc()
    win.swarm_run.click()
    assert sent[-1] == "swarm: check mail | read news"


def test_orchestrator_is_opt_in_and_checks_resources_again(win, monkeypatch):
    from test_background import pc
    sent = []
    win.on_task = sent.append
    monkeypatch.setattr(type(win.kit().browser), "connected", property(lambda _: True))
    pc(monkeypatch, count=4, ram=8, free=4)
    win.shell.show_page(win.parallel_index)
    win.allow_swarm.click()
    assert not win.allow_team.isEnabled() and not win.team_run.isEnabled()
    pc(monkeypatch)
    win.check_pc()
    assert win.allow_team.isEnabled() and not win.allow_team.isChecked()
    win.allow_team.click()
    assert win.team_run.isEnabled() and jconfig.load().browser["orchestrator"]
    win.research_goal.setText("compare museums")
    pc(monkeypatch, free=2)
    win.team_run.click()
    assert not sent
    pc(monkeypatch)
    win.check_pc()
    win.team_run.click()
    assert sent == ["orchestrate: compare museums"]


def test_capacity_reason_survives_rechecking_and_recovers(win, monkeypatch):
    from types import SimpleNamespace

    from jester_desktop import capacity
    from test_background import pc

    pc(monkeypatch)
    win.on_task = lambda _: None
    monkeypatch.setattr(type(win.kit().browser), "connected", property(lambda _: True))
    now = [100.0]
    ticks = iter([(50, 100), (51, 200), (149, 300)])
    monkeypatch.setattr(capacity, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(capacity, "cpu_ticks", lambda: next(ticks))
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    win.admission = capacity.Admission()
    win.check_pc()
    now[0] += 3
    assert "busy" in win.admission.check("balanced", active=True)
    win.check_pc()
    assert "busy" in win.swarm_state.text()
    assert not win.swarm_run.isEnabled() and win.single_run.isEnabled()
    now[0] += 11
    win.check_pc()
    assert "busy" not in win.swarm_state.text()


def test_connections_links_to_external_agents_without_granting_access(win, qapp):
    from PySide6.QtWidgets import QPushButton

    win.runner = object()
    win.shell.show_page(next(i for i, row in enumerate(win.shell.rows) if row.text() == "Connections"))
    qapp.processEvents()
    button, = (b for b in win.shell.pages.currentWidget().findChildren(QPushButton)
               if b.text().startswith("External agents"))
    assert button.isVisible()
    button.click()
    assert win.shell.pages.currentIndex() == win.agents_index
    assert not win.agent_link and not win.agent_text.toPlainText()
    assert not win.agent_phone.isChecked() and not win.agent_preview.isChecked()


def test_external_agent_page_can_test_and_revoke_a_live_session(win, qapp):
    import time
    win.runner = object()
    win.shell.show_page(win.agents_index)
    assert not win.agent_link and not win.agent_copy.isEnabled()
    win.agent_enable.click()
    try:
        assert win.agent_link and win.agent_link.address
        win.agent_client.setCurrentText("Codex")
        assert "[mcp_servers.jester]" in win.agent_text.toPlainText()
        win.agent_test.click()
        end = time.monotonic() + 12
        while not win.agent_test.isEnabled() and time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.005)
        assert "Connected" in win.agent_note.text()
    finally:
        win.agent_disable.click()
    assert not win.agent_link.address and not win.agent_text.toPlainText()


def test_asking_less_is_your_choice_and_ends_with_a_click(win, qapp):
    from types import SimpleNamespace

    from jester_desktop.agent_link import DesktopSession
    from jester_desktop.agent_work import read
    win.runner = SimpleNamespace(_cancel_epoch=0, cfg=win.cfg())
    win.shell.show_page(win.agents_index)
    assert list(win.agent_modes) == ["ask", "auto", "full"] and [b.text() for b in win.agent_modes.values()] == ["Ask for approval", "Approve for me", "Full access"]

    def chosen():
        return [k for k, b in win.agent_modes.items() if b.isChecked()]
    assert chosen() == ["ask"] and win.agent_trust.isHidden() and not win.agent_stop.isEnabled()
    win.agent_enable.click()
    link = win.agent_link
    assert link.mode == "ask" and win.agent_stop.isEnabled()
    win.agent_modes["full"].click()
    win.refresh()
    assert link.mode == "ask" and not win.agent_trust.isHidden() and chosen() == ["full"]        # nothing is allowed yet
    assert not win.agent_caps["read"].isChecked() and win.agent_caps["tasks"].isChecked()
    for tick in win.agent_caps.values():
        tick.setChecked(False)
    win.agent_allow.click()
    assert link.mode == "ask" and "at least one" in win.agent_note.text()
    win.agent_caps["apps"].setChecked(True)
    win.agent_apps.setText("Notepad, Calculator")
    told = []
    win.on_agents = told.append
    win.agent_allow.click()
    client = DesktopSession(link)
    assert link.grant_of(client).covers(read("jester_open_app", {"app": "Notepad"})) and not link.grant_of(client).covers(read("jester_open_app", {"app": "Excel"}))
    assert "open programs in Notepad, Calculator" in win.agent_allowed.text() and ("29:5" in win.agent_allowed.text() or "30:00" in win.agent_allowed.text())
    assert not win.agent_revoke.isHidden() and win.agent_trust.isHidden() and chosen() == ["full"] and told[-1].startswith("Full access")
    win.refresh()
    win.agent_revoke.click()
    assert link.grant_of(client) is None and win.agent_revoke.isHidden() and not win.agent_allowed.text() and chosen() == ["ask"] and told[-1] == ""
    win.agent_modes["auto"].click()
    assert link.mode == "auto" and "low-risk" in win.agent_allowed.text()
    link.runner._cancel_epoch += 1                          # Stop, from anywhere
    win.refresh()
    assert link.mode == "ask" and chosen() == ["ask"]
    stopped = []
    link.runner.stop = lambda: stopped.append(1)
    win.agent_modes["auto"].click()
    win.agent_stop.click()
    assert stopped == [1] and link.mode == "ask" and chosen() == ["ask"] and "Stopped" in win.agent_note.text()
    win.agent_disable.click()
    win.agent_modes["auto"].click()                         # chosen before the session begins
    win.agent_enable.click()
    assert win.agent_link.mode == "auto"
    win.agent_disable.click()
    win.agent_enable.click()
    assert win.agent_link.mode == "ask" and chosen() == ["ask"]                     # a new session starts at the beginning
    win.agent_disable.click()
    win.agent_modes["full"].click()                         # one click for the session and for full access
    win.agent_allow.click()
    assert win.agent_link.mode == "full" and win.agent_link.address
    win.agent_disable.click()


def test_one_command_starts_the_client_with_the_session(win, qapp):
    from PySide6.QtGui import QGuiApplication
    from jester_desktop.agent_link import config_file
    win.runner = object()
    win.agent_client.setCurrentText("Claude Code")
    assert "Copy start command" in win.agent_hint.text() and not win.agent_start.isEnabled()
    win.agent_enable.click()
    key = win.agent_link.token
    win.agent_start.click()
    said = QGuiApplication.clipboard().text()
    assert said.startswith("claude --mcp-config ") and key not in said + win.agent_note.text()
    assert key in config_file("Claude Code").read_text(encoding="utf-8")
    win.agent_client.setCurrentText("Codex")
    assert win.agent_start.isHidden() and "config.toml" in win.agent_hint.text()
    win.agent_disable.click()
    assert not config_file("Claude Code").exists()


@pytest.mark.parametrize("since", ["", "my own words"])
def test_the_copied_key_leaves_the_clipboard_with_the_session(win, qapp, since):
    from PySide6.QtGui import QGuiApplication
    win.runner = object()
    win.agent_enable.click()
    key = win.agent_link.token
    assert key not in win.agent_text.toPlainText()
    win.agent_copy.click()
    clipboard = QGuiApplication.clipboard()
    assert key in clipboard.text() and key not in win.agent_note.text()
    if since:
        clipboard.setText(since)
    win.agent_disable.click()
    assert clipboard.text() == since


def test_profiles_show_the_effective_limit_and_explain_the_ceiling(win, monkeypatch):
    from test_background import pc
    pc(monkeypatch, "Core", 12, 32, 10)
    win.check_pc()
    assert "Workstation profile" in win.hardware.text()
    win.cfg().browser["capacity"] = "economy"
    win.check_pc()
    assert "Economy profile" in win.hardware.text() and "Detected Workstation" in win.hardware.text()
    assert not win.swarm_run.isEnabled() and "Economy" in win.swarm_state.text()


def test_research_estimate_is_local_does_not_start_or_enable_anything(win, monkeypatch):
    from jester_core import speedtest

    calls = []
    win.on_task = calls.append
    win.cfg().roles["planner"] = ["fake:m"]
    win.cfg().providers["fake"] = {"kind": "fake"}
    monkeypatch.setattr(speedtest, "saved", lambda: {})
    win.estimate_button.click()
    assert "Enter a web" in win.estimate_note.text()
    win.research_goal.setText("Compare Chrome and Firefox")
    win.estimate_button.click()
    assert "2 readers" in win.estimate_note.text() and "Measure speed" in win.estimate_note.text()
    win.research_goal.setText("one | one")
    assert not win.estimate_note.text()
    win.estimate_button.click()
    assert "No task started" in win.estimate_note.text()
    assert not calls and not win.allow_team.isChecked()


def test_research_model_review_and_off_switch(win, monkeypatch, qapp):
    import time
    from jester_core import speedtest
    from jester_desktop.research_dialog import ResearchDialog
    cfg = win.cfg()
    cfg.providers["fake"] = {"kind": "fake", "models": [{"id": n, "free": True} for n in ["a", "b"]]}
    times = {"fake:a": {"s": 2, "at": time.time()}, "fake:b": {"s": 1, "at": time.time()}}
    monkeypatch.setattr(speedtest, "saved", lambda: times)
    monkeypatch.setattr(speedtest, "run", lambda *_: pytest.fail("ran a model test"))
    dialog = ResearchDialog(cfg, win)
    dialog.show()
    qapp.processEvents()
    assert dialog.height() <= 520
    assert "off" in dialog.preview.text()
    for name, ref in (("research_model", "fake:a"), ("research_alternate", "fake:b")):
        box = dialog.choices[name]
        box.setCurrentIndex(box.findData(ref))
    assert "Readers use fake:b" in dialog.preview.text()
    assert not jconfig.load().browser["research_alternate"]
    dialog.save()
    cfg = jconfig.load()
    assert cfg.browser["research_model"] == "fake:a" and cfg.browser["research_alternate"] == "fake:b"
    again = ResearchDialog(cfg, win)
    again.choices["research_alternate"].setCurrentIndex(0)
    again.save()
    assert not jconfig.load().browser["research_alternate"]
