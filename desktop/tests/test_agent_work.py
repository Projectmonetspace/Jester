"""What connected programs may do without a question, and several of their requests at once."""
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox

from jester_core.config import load
from jester_core.direct import Direct
from jester_core.loop import TaskResult
from jester_core.tools.kit import Kit
from jester_core.usage import UsageTracker
from jester_desktop import agent_link, agent_work
from jester_desktop.agent_work import Grant, from_words, read
from jester_desktop.app import ensure_qapp
from test_agent_link import Runner, decide, linked, session, until


@pytest.fixture
def link(tmp_path, monkeypatch):
    app = ensure_qapp()
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "home"))
    cfg = load(None)
    (tmp_path / "Work").mkdir()
    cfg.files["folders"] = [str(tmp_path / "Work")]
    runner = Runner()
    runner.cfg = cfg
    runner.kit = Kit(cfg)
    runner.toasts = []
    runner._toast = runner.toasts.append
    runner.busy = False
    runner.free = lambda: not runner.busy
    server = linked(runner)
    server.work = tmp_path / "Work"
    yield server
    server.close()
    app.processEvents()


def trust(link, *capabilities, apps=(), minutes=30):
    link.set_policy(link.p, "full", minutes, capabilities or [c for c in agent_work.CAPABILITIES if c != "read"], apps)


def ends(link, **more):
    """The task on the screen is over."""
    r, link.runner.busy = link.runner.finished, False
    r(TaskResult("", **{"status": "done", "summary": "Opened it", "success": True, "steps": 1, "usage": UsageTracker(), "plain": True, **more}), False)


def over(s, t):
    until(lambda: s.tickets[t["task_id"]].over)
    return s.call("jester_status", {"task_id": t["task_id"]})


def test_showing_the_desktop_is_every_window(link):
    w = read("jester_window", {"action": "show_desktop"})
    assert w.capability == "windows" and w.what.args == {"op": "show_desktop"} and not w.app
    s = session(link)
    with pytest.raises(ValueError, match="which program"):
        s.call("jester_window", {"action": "minimize"})
    trust(link, "windows")
    s.call("jester_window", {"action": "show_desktop"})
    until(lambda: link.runner.actions)
    assert link.box is None
    ends(link)
    trust(link, "windows", apps=["Notepad"])            # a yes for some programs is none for all windows
    s.call("jester_window", {"action": "show_desktop"})
    until(lambda: link.box is not None)
    decide(link, False)


# ---------------------------------------------------------------- what a request is

@pytest.mark.parametrize("name,args", [
    ("jester_open_app", {"app": "Jester"}), ("jester_click", {"app": "Jester", "control": "Yes"}), ("jester_type", {"app": "jester 1.0", "text": "x"}),
    ("jester_calculate", {"expression": "import os"}), ("jester_calculate", {"expression": "1+1", "show_in": "Terminal"}),
    ("jester_window", {"action": "explode", "app": "Files"}), ("jester_window", {"action": "close", "app": "Files"}), ("jester_close", {}), ("jester_hotkey", {"app": "Files", "keys": []}),
    ("jester_browser", {"action": "go_to", "url": "javascript:alert(1)"}), ("jester_browser", {"action": "go_to"}),
    ("jester_browser", {"action": "back", "url": "https://example.com"}), ("jester_files", {"action": "run", "path": "x"}),
    ("jester_files", {"action": "write", "path": "x"}), ("jester_files", {"action": "delete", "path": "x", "text": "y"}),
    ("jester_type", {"app": "Files", "text": "a\x1bb"}), ("jester_open_app", {"app": "Files", "allow": True}), ("jester_type", {"app": "Files", "text": 5})])
def test_what_isnt_a_request(link, name, args):
    s = session(link)
    with pytest.raises(ValueError):
        s.call(name, args)
    assert not link.line and not link.box


def test_what_a_request_says_it_does():
    assert read("jester_type", {"app": "Notepad", "text": "hi", "control": "Name", "submit": True}).said == "Type “hi” in Notepad, field “Name”, then press Enter"
    assert read("jester_close", {"app": "Notepad"}).always
    assert read("jester_browser", {"action": "go_to", "url": "http://192.168.1.1/reset"}).always
    assert not read("jester_browser", {"action": "go_to", "url": "https://example.com/a"}).always
    assert read("jester_hotkey", {"app": "Notepad", "keys": ["Control", "S"]}).what.steps[0]["keys"] == ["ctrl", "s"]
    words = from_words("Open Calculator and calculate 847 × 36.")
    assert (words.capability, words.what.kind) == ("calculate", "calculator") and from_words("write a poem in Notepad") is None


@pytest.mark.parametrize("keys,mac,out", [
    ({"win", "r"}, False, True), ({"alt", "tab"}, False, True), ({"alt", "f4"}, False, True), ({"ctrl", "alt", "t"}, False, True), ({"ctrl", "w"}, False, True),
    ({"ctrl", "s"}, False, False), ({"enter"}, False, False), ({"cmd", "space"}, True, True), ({"cmd", "q"}, True, True), ({"cmd", "s"}, True, False)])
def test_keys_that_lead_out_of_the_program(keys, mac, out):
    assert agent_work.leaves(keys, mac) is out


def test_one_question_covers_the_simple_steps_of_a_task(link):
    """Ask for approval: open the program, then work in it. The yes to the first step said that it covers the others."""
    s, other = session(link), session(link)
    t = s.call("jester_open_app", {"app": "Notepad"})
    assert t["state"] == "pending" and "Open Notepad" in link.box.text() and "more simple steps in Notepad" in link.box.informativeText()
    decide(link, True)
    ends(link)
    done = over(s, t)
    assert done["state"] == "done" and done["summary"] == "Opened it" and done["asked"] == 1     # its own words need no second question
    for name, args in (("jester_type", {"app": "notepad", "text": "hi"}), ("jester_hotkey", {"app": "Notepad", "keys": ["ctrl", "s"]}),
                       ("jester_window", {"action": "maximize", "app": "Notepad"})):
        t = s.call(name, args)
        assert t["state"] == "running" and not link.box, name
        ends(link)
        assert over(s, t)["asked"] == 0
    assert link.asked == {"task": 1} and "in Notepad" in link.grants(link.p)[0][0]
    for who, name, args in ((s, "jester_open_app", {"app": "Calculator"}), (s, "jester_browser", {"action": "go_to", "url": "https://example.com"}),
                            (s, "jester_close", {"app": "Notepad"}), (s, "jester_hotkey", {"app": "Notepad", "keys": ["win", "r"]}),
                            (s, "jester_task", {"task": "Write a poem in Notepad"}), (other, "jester_open_app", {"app": "Notepad"})):
        assert who.call(name, args)["state"] == "pending", (name, args)
        decide(link, False)
    assert len(link.runner.actions) == 4


def test_a_yes_in_ask_mode_ends(link):
    s = session(link)
    t = s.call("jester_open_app", {"app": "Notepad"})
    decide(link, True)
    ends(link)
    over(s, t)
    link.runner._cancel_epoch += 1                                       # Stop
    t = s.call("jester_open_app", {"app": "Notepad"})
    assert t["state"] == "pending" and not link.grants(link.p)
    decide(link, True)
    ends(link)
    over(s, t)
    s.grant.until = time.monotonic()
    assert s.call("jester_open_app", {"app": "Notepad"})["state"] == "pending"


SUM = [("jester_task", {"task": "Open Calculator and calculate 847 × 36"}), ("jester_task", {"task": "Use the calculator to work out 847 times 36"}),
       ("jester_calculate", {"expression": "847*36", "show_in": "Calculator"})]


@pytest.mark.parametrize("name,args", SUM)
@pytest.mark.parametrize("mode,questions", [("ask", 1), ("auto", 0), ("full", 0)])
def test_the_calculator_task_in_each_mode(link, mode, questions, name, args):
    link.set_policy(link.p, mode, 30, agent_work.SINGLE)
    s = session(link)
    t = s.call(name, args)
    assert bool(link.box) is bool(questions)
    if questions:
        decide(link, True)
    assert link.runner.direct.kind == "calculator"                       # no model
    ends(link, summary="847 × 36 = 30,492", spans={"start": 0.2, "input": 0.3, "verify": 0.1})
    done = over(s, t)
    assert done["summary"].endswith("30,492") and done["asked"] == questions and done["calls"] == 0 and done["cost_usd"] == 0
    assert done["measured"]["by"] == "local" and done["measured"]["questions"] == ({"request": 1} if questions else {})
    assert done["measured"]["seconds"]["start"] == 0.2 and link.asked == ({"task": 1} if questions else {})


@pytest.mark.parametrize("mode", ["auto", "full"])
def test_ordinary_work_needs_no_question_when_you_chose_so(link, mode):
    """For every client alike: a subagent is a connection of its own."""
    link.set_policy(link.p, mode, 30, [c for c in agent_work.CAPABILITIES if c != "read"])
    for s in (session(link), session(link)):
        for name, args in (("jester_open_app", {"app": "Notepad"}), ("jester_type", {"app": "Notepad", "text": "hi"}),
                           ("jester_browser", {"action": "go_to", "url": "https://example.com"}), ("jester_task", {"task": "Write a poem in Notepad"}),
                           ("jester_task", {"task": "Find the height of the Eiffel Tower"})):
            t = s.call(name, args)
            assert t["state"] == "running" and not link.box, (name, args)
            ends(link, plain=name != "jester_task", summary="It is 330 m tall")
            got = over(s, t)
            assert got["summary"] == "It is 330 m tall" and got["asked"] == 0
        assert over(s, s.call("jester_files", {"action": "write", "path": "a.txt", "text": "x"}))["state"] == "done"
        (link.work / "a.txt").unlink()
    assert not link.asked
    assert "jester_start" not in {t["name"] for t in s.tools()}


def test_approve_for_me_asks_about_what_isnt_low_risk(link):
    link.set_policy(link.p, "auto")
    (link.work / "old.txt").write_text("keep")
    s = session(link)
    for name, args in (("jester_open_app", {"app": "Windows Terminal"}), ("jester_open_app", {"app": "Registry Editor"}), ("jester_open_app", {"app": "Bitwarden"}),
                       ("jester_hotkey", {"app": "Notepad", "keys": ["win", "r"]}), ("jester_close", {"app": "Notepad"}),
                       ("jester_files", {"action": "delete", "path": "old.txt"}), ("jester_browser", {"action": "go_to", "url": "http://10.0.0.1/"}),
                       ("jester_task", {"task": "Install a program"}), ("jester_task", {"task": "Change my password on example.com"})):
        t = s.call(name, args)
        assert t["state"] == "pending", (name, args)
        decide(link, False)
        assert over(s, t)["state"] == "denied"
    assert not link.runner.actions and link.current(link.p) == "auto"
    s.call("jester_task", {"task": "Close Notepad"})
    assert link.runner.more["ask_closing"]                               # asked when something closes: no question came before it


@pytest.mark.parametrize("mode", ["ask", "auto", "full"])
def test_a_risky_click_is_asked_once_and_where_it_happens(link, mode):
    """The card shows who gets what. A question before it, about the same click, would be the second one."""
    link.set_policy(link.p, mode, 30, agent_work.SINGLE)
    s = session(link)
    for control, asks in (("Send", True), ("Delete", True), ("Buy now", True)):
        t = s.call("jester_click", {"app": "Notepad", "control": control})
        assert t["state"] == "running" and not link.box
        # Only full access does without the question when the card's own rules see nothing in it
        assert (link.runner.more.get("ask_act") is None) is (mode == "full"), control
        ends(link, cards=[("send", 2.0)])
        got = over(s, t)
        assert got["asked"] == 1 and got["measured"]["questions"] == {"action": 1} and got["measured"]["seconds"]["action_approval"] == 2.0
    assert link.asked == {"action": 3}


def test_full_access_within_programs_covers_nothing_else(link):
    trust(link, "apps", "files", "tasks", "control", apps=["Calculator"])
    s = session(link)
    t = s.call("jester_click", {"app": "Excel", "control": "Submit"})
    assert t["state"] == "running" and link.runner.more.get("ask_act") and not link.runner.more.get("routine")
    ends(link)
    over(s, t)
    assert s.call("jester_task", {"task": "Write a poem"})["state"] == "pending"        # where a model works can't be told beforehand
    decide(link, True)
    assert not link.runner.more.get("routine")


def test_a_sum_touches_nothing_and_asks_nothing(link):
    link.runner.busy = True
    s = session(link)
    for name, args in (("jester_calculate", {"expression": "847 * 36"}), ("jester_task", {"task": "What is 847 × 36?"})):
        got = s.call(name, args)
        assert got["state"] == "done" and "30,492" in got["summary"] and got["calls"] == 0 and got["cost_usd"] == 0
    assert not link.box and not link.runner.actions


def test_trust_covers_only_what_you_chose(link):
    trust(link, "apps", "files", apps=["Calculator"])
    s = session(link)
    t = s.call("jester_open_app", {"app": "calculator"})
    assert t["state"] == "running" and not link.box
    ends(link)
    assert over(s, t)["asked"] == 0
    for name, args in (("jester_open_app", {"app": "Calculator Pro"}), ("jester_open_app", {"app": "Terminal"}),
                       ("jester_window", {"action": "minimize", "app": "Calculator"}), ("jester_browser", {"action": "go_to", "url": "https://example.com"}),
                       ("jester_task", {"task": "Write a poem in Calculator"})):
        assert s.call(name, args)["state"] == "pending", name
        decide(link, False)
    assert s.call("jester_tasks", {})["allowed"]["what"].startswith("open programs")


def test_some_things_are_asked_every_time(link):
    trust(link, *agent_work.CAPABILITIES)
    (link.work / "old.txt").write_text("keep")
    s = session(link)
    for name, args in (("jester_close", {"app": "Notepad"}), ("jester_hotkey", {"app": "Notepad", "keys": ["cmd" if sys.platform == "darwin" else "ctrl", "w"]}), ("jester_type", {"app": "KeePassXC", "text": "x"}),
                       ("jester_browser", {"action": "go_to", "url": "http://10.0.0.1/"}), ("jester_files", {"action": "delete", "path": "old.txt"}),
                       ("jester_files", {"action": "write", "path": "old.txt", "text": "new"}), ("jester_files", {"action": "write", "path": "x.bat", "text": "dir"})):
        assert s.call(name, args)["state"] == "pending", (name, args)
        decide(link, False)
    assert (link.work / "old.txt").read_text() == "keep" and not link.runner.actions


def test_you_are_asked_once_about_a_replacement(link):
    (link.work / "old.txt").write_text("keep")
    s = session(link)
    t = s.call("jester_files", {"action": "write", "path": "old.txt", "text": "new"})
    assert "Replace" in link.box.text() and "new" in link.box.text()
    decide(link, True)
    assert over(s, t)["state"] == "done" and (link.work / "old.txt").read_text() == "new" and link.asked == {"task": 1}
    t = s.call("jester_files", {"action": "write", "path": "old.txt", "text": "third"})
    (link.work / "old.txt").write_text("changed by you meanwhile")
    decide(link, True)
    until(lambda: s.tickets[t["task_id"]].over)
    assert (link.work / "old.txt").read_text() == "changed by you meanwhile" and s.state == "failed"


def test_a_file_is_free_for_the_next_request(link):
    trust(link, "files")
    s = session(link)
    for _ in range(2):
        t = s.call("jester_files", {"action": "write", "path": "a.txt", "text": "x"})
        assert over(s, t)["state"] == "done"
        (link.work / "a.txt").unlink()


def test_what_a_file_says_is_shown_to_you_first(link):
    trust(link, "files")
    (link.work / "a.txt").write_text("private words")
    s = session(link)
    for yes in (False, True):
        t = s.call("jester_files", {"action": "read", "path": "a.txt"})
        until(lambda: link.box)
        assert "private words" in link.box.text() and "private" not in str(s.call("jester_status", {"task_id": t["task_id"]}))
        decide(link, yes)
        assert ("private words" in str(over(s, t))) is yes


def test_once_for_a_task(link):
    s, other = session(link), session(link)
    start = {"goal": "Tidy my notes", "capabilities": ["files", "apps"], "apps": ["Notepad"]}
    link.set_policy(link.p, "auto")
    assert s.call("jester_start", start)["state"] == "unavailable"           # not needed there
    link.set_policy(link.p, "ask")
    assert s.call("jester_start", {**start, "apps": []})["state"] == "unavailable"
    with pytest.raises(ValueError):
        s.call("jester_start", {**start, "apps": ["Jester"]})
    t = s.call("jester_start", start)
    assert "Tidy my notes" in link.box.text() and "Notepad" in link.box.text()
    decide(link, False)
    assert s.state == "denied" and not link.grants(link.p)
    t = s.call("jester_start", start)
    decide(link, True)
    assert over(s, t)["steps_left"] == agent_work.TASK_STEPS
    for i in range(3):
        assert over(s, s.call("jester_files", {"action": "write", "path": f"n{i}.txt", "text": "x"}))["state"] == "done"
    assert link.asked["task"] == 2 and s.grant.steps == agent_work.TASK_STEPS - 3 and len(link.runner.toasts) == 3    # you see what is done
    assert other.call("jester_files", {"action": "write", "path": "o.txt", "text": "x"})["state"] == "pending"        # not for another program
    decide(link, False)
    with pytest.raises(ValueError):
        other.call("jester_finish", {"task_id": t["task_id"]})
    assert s.call("jester_finish", {"task_id": t["task_id"]})["steps"] == 3 and not link.grants(link.p)
    assert s.call("jester_files", {"action": "write", "path": "p.txt", "text": "x"})["state"] == "pending"


def test_the_steps_of_a_task_run_out(link, monkeypatch):
    monkeypatch.setattr(agent_work, "TASK_STEPS", 2)
    s = session(link)
    s.call("jester_start", {"goal": "Notes", "capabilities": ["files"], "apps": []})
    decide(link, True)
    for i in range(2):
        over(s, s.call("jester_files", {"action": "write", "path": f"n{i}.txt", "text": "x"}))
    assert s.call("jester_files", {"action": "write", "path": "n3.txt", "text": "x"})["state"] == "pending"


@pytest.mark.parametrize("end", ["time", "clock", "back", "revoke", "stop", "mode", "disconnect"])
def test_trust_ends(link, monkeypatch, end):
    trust(link, "files")
    s = session(link)
    assert over(s, s.call("jester_files", {"action": "write", "path": "a.txt", "text": "x"}))["state"] == "done"
    if end == "time":
        link.p.trust.until = time.monotonic()
    elif end == "clock":
        link.p.trust.wall = time.time()
    elif end == "back":
        link.p.trust.wall = time.time() + 9000
    elif end == "revoke":
        link.revoke(link.p)
    elif end == "stop":
        link.runner._cancel_epoch += 1
    elif end == "mode":
        link.set_policy(link.p, "ask")
    else:
        link.close()
        link._listen({})
        link.give(link.p)
        s = session(link)
    assert s.call("jester_files", {"action": "write", "path": "b.txt", "text": "x"})["state"] == "pending" and not link.grants(link.p)
    assert not (link.work / "b.txt").exists()


def test_full_access_is_for_the_session_and_outlives_a_client(link):
    trust(link, "files")
    first, other = session(link), session(link)
    for i, s in enumerate((first, other)):
        assert over(s, s.call("jester_files", {"action": "write", "path": f"{i}.txt", "text": "x"}))["state"] == "done"
    first.close()
    assert over(other, other.call("jester_files", {"action": "write", "path": "c.txt", "text": "x"}))["state"] == "done"
    assert link.grants(link.p)[0][1] > 1700


def test_the_emergency_stop_ends_work_waiting_work_and_what_was_allowed(link):
    trust(link)
    s = session(link)
    a, b = s.call("jester_open_app", {"app": "A"}), s.call("jester_open_app", {"app": "B"})
    assert (a["state"], b["state"]) == ("running", "queued")
    link.runner.stop = lambda: setattr(link.runner, "_cancel_epoch", link.runner._cancel_epoch + 1)
    control = link.runner.control
    link.stop_all()
    assert control.stopped and not link.grants(link.p) and link.current(link.p) == "ask" and not link.on(link.p)
    assert {t.state for t in s.tickets.values()} == {"cancelled"} and len({a["task_id"], b["task_id"]} & set(s.tickets)) == 2
    assert link.runner._cancel_epoch == 1


def test_revoking_while_it_works_asks_about_the_next_step(link):
    trust(link)
    s = session(link)
    a, b = s.call("jester_open_app", {"app": "A"}), s.call("jester_open_app", {"app": "B"})
    link.revoke(link.p)
    assert not link.runner.control.stopped                              # what runs goes on
    ends(link)
    until(lambda: link.box)
    assert over(s, a)["state"] == "done" and s.tickets[b["task_id"]].state == "pending"


# ---------------------------------------------------------------- what is handed over

@pytest.mark.parametrize("asked,answer,places,review", [
    ("Write a poem in Notepad", "Wrote it", {"Notepad Untitled - Notepad", "tool:files.write"}, False),
    ("What is the weather in Goa?", "31 degrees and sunny", {"chrome Weather in Goa - Google Search", "tool:browser.open"}, False),
    ("Summarise my newest mail", "Sam asks about Friday", set(), True),
    ("What does it say there?", "Sam asks about Friday", {"chrome Inbox (3) - Gmail"}, True),
    ("What does the page say?", "The key is sk-" + "abcdefghijklmnopqrstuvwx", set(), True),
    ("Look it up", "Room 4", {"tool:notion.search"}, True),
    ("Look it up", "Room 4", {"tool:files.read"}, True),
    ("What is the number?", "4111 1111 1111 1111", set(), True)])
@pytest.mark.parametrize("mode", ["ask", "auto", "full"])
def test_only_what_may_be_private_is_shown_to_you_first(link, mode, asked, answer, places, review):
    trust(link) if mode == "full" else link.set_policy(link.p, mode)
    s = session(link)
    t = s.call("jester_task", {"task": asked})
    if link.box:
        decide(link, True)
    ends(link, summary=answer, plain=False, places=frozenset(places))
    if review:
        until(lambda: link.box)
        assert "summary" not in s.call("jester_status", {"task_id": t["task_id"]})
        decide(link, False)
        got = over(s, t)
        assert "summary" not in got and got["withheld"] and got["measured"]["questions"]["share"] == 1
    else:
        got = over(s, t)
        assert got["summary"] == answer and "share" not in got["measured"]["questions"]


def test_no_tool_changes_what_is_allowed():
    names = {*agent_work.TOOLS, "jester_start", "jester_finish"}
    assert not any(w in n for n in names for w in ("policy", "trust", "approve", "allow", "mode", "grant"))
    for doc in (*agent_work.TOOLS.values(), agent_work.START, agent_work.FINISH):
        assert doc["inputSchema"]["additionalProperties"] is False and len(doc["description"]) < 400


def test_an_ended_grant_says_so():
    g = Grant.make(["files"], [], 5, 0)
    assert not g.over(0) and g.over(1) and g.covers(read("jester_files", {"action": "write", "path": "a", "text": ""}))


# ---------------------------------------------------------------- several at once

def test_requests_wait_their_turn_and_one_has_the_screen(link):
    trust(link, "apps", apps=["A", "B", "C"])
    s = session(link)
    a, b, c = (s.call("jester_open_app", {"app": n}) for n in "ABC")
    assert [a["state"], b["state"], c["state"]] == ["running", "queued", "queued"] and (b["position"], c["position"]) == (1, 2)
    assert len({x["task_id"] for x in (a, b, c)}) == 3 and link.runner.actions == ["Open A"]
    assert s.call("jester_cancel", {"task_id": b["task_id"]})["state"] == "cancelled"
    assert not link.runner.control.stopped                              # the others go on
    ends(link)
    until(lambda: len(link.runner.actions) == 2)
    assert link.runner.actions == ["Open A", "Open C"] and link.runner._cancel_epoch == 0
    ends(link)
    assert over(s, a)["state"] == over(s, c)["state"] == "done" and not link.turn.isActive()       # nothing looks while nothing waits


def test_files_are_made_while_the_screen_is_in_use(link):
    trust(link, "files")
    link.runner.busy = True
    s = session(link)
    made = [s.call("jester_files", {"action": "write", "path": f"{i}.txt", "text": str(i)}) for i in range(6)]
    assert all(over(s, t)["state"] == "done" for t in made) and [(link.work / f"{i}.txt").read_text() for i in range(6)] == list("012345")
    asked = s.call("jester_files", {"action": "delete", "path": "1.txt"})
    assert asked["state"] == "queued" and not link.box                   # no question over what you are doing
    link.runner.busy = False
    until(lambda: link.box)
    assert "Delete" in link.box.text()
    decide(link, False)


def test_as_many_at_once_as_this_computer_takes(link, monkeypatch):
    trust(link, "files")
    now, most, lock, go = [0], [0], threading.Lock(), threading.Event()

    def slow(box, work, cancel, hide):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        go.wait(5)
        with lock:
            now[0] -= 1
        return TaskResult("", "done", "x", True, 1, UsageTracker(), plain=True)
    monkeypatch.setattr(agent_work, "do_files", slow)
    for slots in (1, 3):
        monkeypatch.setattr(link, "_slots", lambda: slots)
        go.clear()
        most[0] = 0
        s = session(link)
        for i in range(5):
            s.call("jester_files", {"action": "write", "path": f"{i}.txt", "text": ""})
        until(lambda: now[0] == slots)
        assert len(link.line) == 5 - slots
        go.set()
        until(lambda: all(t.over for t in s.tickets.values()))
        assert most[0] == slots


def test_a_client_cant_fill_the_line(link):
    link.runner.busy = True
    s = session(link)
    for _ in range(agent_link.MAX_OPEN):
        assert s.call("jester_open_app", {"app": "A"})["state"] == "queued"
    assert s.call("jester_open_app", {"app": "A"})["state"] == "unavailable"
    other = session(link)
    assert other.call("jester_open_app", {"app": "B"})["position"] == agent_link.MAX_OPEN + 1
    for t in s.tickets.values():
        t.until = 0
    link.pump()
    assert {t.state for t in s.tickets.values()} == {"expired"} and len(link.line) == 1
    for _ in range(50):
        over(other, other.call("jester_calculate", {"expression": "1+1"}))
    assert len(other.tickets) <= agent_link.MAX_KEPT and any(not t.over for t in other.tickets.values())


def test_nobody_sees_or_stops_anothers(link):
    a, b = session(link), session(link)
    t, u = a.call("jester_open_app", {"app": "A"}), b.call("jester_open_app", {"app": "B"})
    for name in ("jester_status", "jester_cancel"):
        with pytest.raises(ValueError):
            b.call(name, {"task_id": t["task_id"]})
    assert [x["task_id"] for x in b.call("jester_tasks", {})["tasks"]] == [u["task_id"]]
    b.close()
    assert link.box and a.state == "pending" and not link.line
    decide(link, True)
    assert link.runner.actions == ["Open A"] and not b.tickets[u["task_id"]].outcome
    a.close()
    assert link.runner.control.stopped


def test_stop_during_a_question_ends_everything_that_waits(link):
    s = session(link)
    for n in "AB":
        s.call("jester_open_app", {"app": n})
    link.runner._cancel_epoch += 1
    decide(link, True)
    link.pump()
    assert not link.runner.actions and {t.state for t in s.tickets.values()} <= {"denied", "cancelled"} and not link.line


@pytest.mark.parametrize("mode", ["ask", "auto", "full"])
def test_what_fails_without_a_model_never_goes_on_to_one(link, mode):
    """A model costs money and sees the screen. Only the client's own, later request can lead to one."""
    trust(link) if mode == "full" else link.set_policy(link.p, mode)
    s = session(link)
    for name, args in SUM:
        t = s.call(name, args)
        if link.box:
            decide(link, True)
        ran = len(link.runner.actions)
        ends(link, status="failed", success=False, summary="Not done: the calculator doesn't show the result")
        got = over(s, t)
        assert got["state"] == "failed" and "doesn't show" in got["summary"] and "use_model" in got["hint"] and got["calls"] == 0
        assert not link.box and len(link.runner.actions) == ran
    t = s.call("jester_task", {**SUM[0][1], "use_model": True})
    assert bool(link.box) is (mode == "ask")
    if link.box:
        assert "may cost money" in link.box.informativeText()
        decide(link, True)
    assert link.runner.direct is None
    ends(link, summary="30,492", plain=False)
    assert over(s, t)["summary"] == "30,492" and over(s, t)["measured"]["by"] == "model"


def test_what_it_cost_is_a_number_and_unknown_is_said(link):
    s = session(link)
    t = s.call("jester_task", {"task": "Write a poem"})
    decide(link, True)
    usage = SimpleNamespace(calls=3, cost_usd=0.0123, unknown_cost_calls=1)
    ends(link, usage=usage)
    done = over(s, t)
    assert (done["calls"], done["cost_usd"], done["calls_without_a_price"]) == (3, 0.0123, 1)


def test_a_cancelled_file_that_was_already_made_isnt_called_cancelled(link, monkeypatch):
    trust(link, "files")
    go = threading.Event()
    real = agent_work.do_files

    def slow(box, work, cancel, hide):
        out = real(box, work, cancel, hide)
        go.wait(5)
        return out
    monkeypatch.setattr(agent_work, "do_files", slow)
    s = session(link)
    t = s.call("jester_files", {"action": "write", "path": "a.txt", "text": "x"})
    until(lambda: (link.work / "a.txt").exists())
    s.call("jester_cancel", {"task_id": t["task_id"]})
    go.set()
    assert over(s, t)["state"] == "done"


def test_no_folder_no_files(link):
    link.runner.kit = None
    trust(link, "files")
    s = session(link)
    t = s.call("jester_files", {"action": "write", "path": "a.txt", "text": "x"})
    assert over(s, t)["state"] == "failed" and "may not use any folder" in over(s, t)["summary"]


def test_a_single_step_answers_with_its_result(link):
    """The client needn't ask again: the call waits for the end, and taking it back takes the request back."""
    sent = []

    class Pipe:
        def write(self, b):
            if b'"method"' not in b:
                sent.append(agent_link.json.loads(b))

        def abort(self):
            pass
        deleteLater = abort
    pipe = Pipe()
    s = link.peers[pipe] = session(link)
    s.initialized = s.ready = True
    trust(link, "files")
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "jester_files", "arguments": {"action": "write", "path": "a.txt", "text": "x"}}}
    link._reply(pipe, call)
    until(lambda: sent)
    assert sent[0]["id"] == 1 and sent[0]["result"]["structuredContent"]["state"] == "done" and not link.waiting
    assert list(link.peers) == [pipe]


def test_the_question_cant_be_answered_by_what_it_is_about(link):
    s = session(link)
    s.call("jester_open_app", {"app": "A"})
    assert not link.box.button(QMessageBox.StandardButton.Yes).isEnabled() and link.box.defaultButton() is link.box.button(QMessageBox.StandardButton.No)
    assert sys.platform != "linux" or link.box.windowTitle().startswith("Jester")
