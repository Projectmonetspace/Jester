"""Computer and phone together: the real session, background runner, link and store; a phone that speaks the protocol."""
import json
import time

import pytest
from fake_phone import Phone
from jester_core.memory import Memory
from jester_core.schedule import Schedules
from jester_desktop import scheduler, together
from jester_desktop.peer import Peers
from jester_desktop.together import Together, find_file, queue_file, safe_name
from test_background import DONE, OPEN, SEND, reply, rig, until  # noqa: F401
from test_scheduler import on_screen


@pytest.fixture
def pair(rig, tmp_path, monkeypatch):  # noqa: F811
    s = rig
    monkeypatch.setattr(scheduler, "screen_locked", lambda: s.locked)
    monkeypatch.setenv("JESTER_DOWNLOADS", str(tmp_path / "in"))
    s.locked, s.here = False, True
    s.device.begin_task = s.device.end_task = lambda: None
    s.schedules = Schedules()
    t = s.together = Together(s, Peers(port=0, folder=tmp_path / "link", name="My PC"))
    t.away = lambda: not s.here
    phone = Phone(0)
    code = t.peers.open_pairing()
    phone.port = t.peers.port
    assert phone.pair(code) == "" and phone.connect() == ""
    t.start()
    until(t.peers.connected)
    s.phone, s.t = phone, t
    yield s
    phone.close()
    t.close()


def ended(s, task, **kw):
    s.phone.say({"t": "state", "id": task["id"], "state": "ended", "m": f"e{task['id']}",
                 **{"ok": True, "status": "done", "text": "Opened it", "steps": 2, **kw}})


# ------------------------------------------------------------------------------ on my phone, …

def test_on_my_phone(pair):
    s = pair
    assert s.submit("on my phone, open WhatsApp") == "answer"
    assert s.hud.last["reply"] == "Working on it on Pixel 8: open WhatsApp"
    task = s.phone.get("task")
    assert task["text"] == "open WhatsApp" and task["done"] == []
    s.phone.say({"t": "state", "id": task["id"], "state": "running", "text": "Opening WhatsApp"})
    until(lambda: s.background.doing == "Opening WhatsApp")
    assert "Opening WhatsApp" in s.background.handle("what's running in the background")
    ended(s, task)
    until(lambda: s.told)
    assert s.told == [("Done on Pixel 8", "Opened it")]
    assert s.script == [] and s.seen == []                 # nothing of it ran here


def test_it_waits_for_the_phone_to_come_back(pair):
    s = pair
    s.phone.close()
    until(lambda: not s.t.peers.connected())
    s.submit("open the clock on my phone")
    assert "isn't connected right now" in s.hud.last["reply"]
    until(lambda: "Waiting for Pixel 8" in s.background.doing)
    s.phone.connect()
    ended(s, s.phone.get("task"), ok=False, status="failed", text="No clock app")
    until(lambda: s.told)
    assert s.told == [("It didn't finish on Pixel 8", "No clock app")]


def test_an_approval_on_the_phone_can_be_given_here(pair):
    s = pair
    s.submit("on my phone, text Sam that I'm late")
    task = s.phone.get("task")
    s.phone.say({"t": "ask", "id": task["id"], "q": "q1", "kind": "approve", "prompt": "Send to Sam?", "category": "send",
                 "details": "I'm late", "left_s": 60})
    until(lambda: s.hud.shown == ("approval", "Send to Sam?"))
    assert s.hud.last["reply"] == "I'm late" and s.hud.last["approval"]["category"] == "send"
    s.background.ui._shown_at = 0
    s.on_button("approve", False)
    got = s.phone.get("answer")
    assert (got["q"], got["kind"], got["id"]) == ("q1", "approve", task["id"])
    ended(s, task)
    until(lambda: s.told[-1:] == [("Done on Pixel 8", "Opened it")])


def test_answered_on_the_phone_first(pair):
    s = pair
    s.submit("on my phone, text Sam")
    task = s.phone.get("task")
    s.phone.say({"t": "ask", "id": task["id"], "q": "q1", "kind": "approve", "prompt": "Send?", "left_s": 60})
    until(lambda: s.hud.shown[0] == "approval")
    s.phone.say({"t": "asked", "id": task["id"], "q": "q1"})
    until(lambda: s.hud.shown[0] != "approval")
    assert s.phone.quiet("answer")
    s.phone.say({"t": "ask", "id": task["id"], "q": "q2", "kind": "ask", "prompt": "Which Sam?", "left_s": 60})
    until(lambda: s.background.asking)
    s.submit("Sam Lee")
    assert (got := s.phone.get("answer"))["kind"] == "answer" and got["text"] == "Sam Lee" and got["q"] == "q2"
    ended(s, task)


def test_esc_twice_stops_it_there(pair):
    s = pair
    s.submit("on my phone, play music")
    task = s.phone.get("task")
    s.stop()
    assert s.phone.get("stop")["id"] == task["id"]
    s.phone.close()
    until(lambda: not s.t.peers.connected() and not s.background.running)
    s.submit("on my phone, play music")
    until(lambda: s.t.peers._kept[s.phone.id])
    s.submit("stop it on my phone")
    until(lambda: not s.background.running)
    s.phone.connect()
    assert s.phone.quiet("task")                           # it was never delivered, so it never starts


def test_without_a_phone(rig, tmp_path):  # noqa: F811
    s = rig
    s.together = Together(s, Peers(port=0, folder=tmp_path))
    assert "No phone is connected yet" in s.together.handle("on my phone, open the camera")
    assert s.together.handle("show me what is on my phone") is None       # may well be about a web page
    assert not s.together.peers.listening


# ------------------------------------------------------------------------------ on my computer, …

def test_a_task_from_the_phone_runs_here(pair):
    s = pair
    on_screen(s)
    s.script += [reply({"action": "click", "target": {"element": 1}, "risk": "none", "reason": "Looking"}), reply(DONE)]
    s.device.observe = _plain(s)
    s.phone.say({"t": "task", "id": "t1", "text": "check my mail", "m": "1"})
    assert s.phone.get("state", where=lambda m: m["state"] == "running")["id"] == "t1"
    got = s.phone.get("state", where=lambda m: m["state"] == "ended")
    assert got["ok"] is True and got["text"] == "Two new messages" and s.did == ["click"]
    s.phone.say({"t": "task", "id": "t1", "text": "check my mail"})       # the same one again
    assert s.phone.quiet("state")


def _plain(s):
    from jester_core.datatypes import Element, Observation
    from PIL import Image
    return lambda: Observation("desktop", 640, 480, [Element(1, "button", (10, 10, 80, 20), "Inbox", clickable=True)],
                               0.0, "Mail", "Inbox", True, Image.new("RGB", (640, 480)))


def test_sending_can_be_approved_on_the_phone(pair):
    s = pair
    on_screen(s)
    s.script += [reply(SEND), reply(DONE), reply(DONE)]   # this screen never changes, so it is asked to look once more
    s.phone.say({"t": "task", "id": "t1", "text": "send the draft"})
    ask = s.phone.get("ask")
    assert ask["kind"] == "approve" and ask["id"] == "t1" and ask["category"] == "send" and s.did == []
    for wrong in ({"q": "nope", "kind": "approve"}, {"q": ask["q"], "kind": "resume"}, {"q": ask["q"], "kind": "answer", "text": "yes"}):
        s.phone.say({"t": "answer", "id": "t1", **wrong})
    time.sleep(0.4)
    assert s.did == []                                     # only a yes to this very question counts
    s.phone.say({"t": "answer", "id": "t1", "q": ask["q"], "kind": "approve"})
    assert s.phone.get("asked")["q"] == ask["q"]
    assert s.phone.get("state", where=lambda m: m["state"] == "ended")["ok"] and s.did == ["click"]
    s.phone.say({"t": "answer", "id": "t1", "q": ask["q"], "kind": "approve"})     # an old yes is worth nothing
    time.sleep(0.1)
    assert s.ui.answers.empty()


@pytest.mark.parametrize("then, did", [(["Send to all", "Send"], ["Send"]), (["Send to all"], [])], ids=["moved", "gone"])
def test_the_screen_changes_while_the_phone_decides(pair, then, did):
    """A yes from the phone can take a minute, and nobody looks at the computer. It counts for that button, wherever it is now."""
    from jester_core.datatypes import ActionResult, Element, Observation
    from PIL import Image
    s = pair
    s.names, hit = ["Send", "Send to all"], []

    def look():
        return Observation("desktop", 640, 480, [Element(i, "button", (10, 60 * i, 200, 40), n, clickable=True) for i, n in enumerate(s.names, 1)],
                           0.0, "Mail", "Inbox", True, Image.new("RGB", (640, 480)))

    def press(action, points):
        x, y = points["target"]
        hit.extend(e.name for e in look().elements if e.bounds[1] <= y < e.bounds[1] + 40)
        return ActionResult(True)
    s.device.observe, s.device.perform = look, press
    failed = {**DONE, "success": False, "summary": "It is gone"}
    s.script += [reply(SEND)] + ([reply(DONE), reply(DONE)] if did else [reply(failed)])
    s.phone.say({"t": "task", "id": "t1", "text": "send the draft"})
    q = s.phone.get("ask")["q"]
    s.names = then
    s.phone.say({"t": "answer", "id": "t1", "q": q, "kind": "approve"})
    got = s.phone.get("state", where=lambda m: m["state"] == "ended")
    assert hit == did and got["ok"] is bool(did)


def test_answered_here_before_the_phone_says_it_got_the_question(pair, monkeypatch):
    s = pair
    on_screen(s)
    say = s.phone.say
    monkeypatch.setattr(s.phone, "say", lambda m: None if m["t"] == "ack" else say(m))
    s.script += [reply(SEND), reply(DONE)]
    s.phone.say({"t": "task", "id": "t1", "text": "send the draft"})
    q = s.phone.get("ask")["q"]
    s.on_button("cancel", False)
    assert s.phone.get("asked")["q"] == q                  # else the old question stays on the phone


def test_approving_from_the_phone_can_be_turned_off(pair):
    s = pair
    on_screen(s)
    s.cfg.devices["approve_from_phone"] = False
    s.script += [reply(SEND), reply(DONE)]
    s.phone.say({"t": "task", "id": "t1", "text": "send the draft"})
    assert "Your computer needs you" in s.phone.get("note")["title"]
    assert s.phone.quiet("ask", 0.2)
    s.on_button("cancel", False)
    assert s.phone.get("state", where=lambda m: m["state"] == "ended")["status"] == "cancelled"


def test_it_waits_for_a_locked_or_busy_computer(pair):
    s = pair
    on_screen(s)
    s.t._locked = (0.0, False)
    s.locked = True
    s.phone.say({"t": "task", "id": "t1", "text": "check my mail"})
    assert "locked" in s.phone.get("state")["text"]
    s.phone.say({"t": "stop", "id": "t1"})
    assert s.phone.get("state")["status"] == "stopped" and s.did == [] and s.seen == []


def test_the_phone_stops_its_task(pair):
    s = pair
    on_screen(s)
    s.script += [reply(SEND)]
    s.phone.say({"t": "task", "id": "t1", "text": "send the draft"})
    s.phone.get("ask")
    s.phone.say({"t": "stop", "id": "t1"})
    assert s.phone.get("state", where=lambda m: m["state"] == "ended")["status"] == "stopped" and s.did == []


def test_a_reminder_and_a_background_task_from_the_phone(pair):
    s = pair
    s.phone.say({"t": "task", "id": "t1", "text": "remind me in 20 minutes to stretch"})
    assert "I'll remind you" in s.phone.get("state")["text"] and len(s.schedules.items) == 1
    s.script += [reply(OPEN), reply(DONE)]
    s.phone.say({"t": "task", "id": "t2", "text": "in the background, check my mail"})
    got = s.phone.get("state", where=lambda m: m["state"] == "ended")
    assert got["id"] == "t2" and got["text"] == "Two new messages" and s.tab.log[0] == "bg_open"


# ------------------------------------------------------------------------------ handing over

def test_continue_this_on_my_phone(pair):
    s = pair
    on_screen(s)
    s.device.observe = _plain(s)
    s.script += [reply({"action": "click", "target": {"element": 1}, "risk": "none", "reason": "Opening the inbox"},
                       facts={"ticket": "T-88", "password": "hunter2"}), reply(SEND)]
    s.submit("reply to Sam")
    until(lambda: s.hud.shown[0] == "approval")
    s.submit("continue this on my phone")
    task = s.phone.get("task")
    assert task["text"] == "reply to Sam" and [d["did"] for d in task["done"]] == ["Opening the inbox"]
    assert list(task["kept"]) == ["ticket"] and task["kept"]["ticket"].startswith("T-88")
    until(lambda: not s.running)
    assert s.did == ["click"]
    ended(s, task)
    until(lambda: s.told)
    s.submit("continue this on my phone")
    assert "no task here" in s.hud.last["reply"]           # not twice


def test_a_task_handed_to_the_computer_knows_what_was_done(pair):
    s = pair
    on_screen(s)
    s.script += [reply(DONE)]
    s.phone.say({"t": "task", "id": "t1", "text": "reply to Sam", "done": [{"step": 1, "did": "Found the mail"},
                                                                            {"step": 2, "did": "Sent it", "approved": "send"}],
                 "kept": {"ticket": "T-88", "password": "hunter2"}})
    s.phone.get("state", where=lambda m: m["state"] == "ended")
    prompt = s.seen[0][1].text
    assert "Found the mail" in prompt and "you approved this: send" in prompt and "began this task on their phone" in prompt
    assert "- ticket: T-88\n" in prompt and "hunter2" not in prompt
    until(lambda: s.current == "")
    assert any(d.get("task") == "reply to Sam" for d in s.hud.docs)       # the pill shows your words, not the note


# ------------------------------------------------------------------------------ memory, files, news

def test_memory_is_shared_both_ways(pair):
    s = pair
    s.submit("remember that my sister is Priya")
    s.t._wake.set()
    assert s.phone.get("memory", where=lambda m: m["facts"])["facts"][0]["text"] == "my sister is Priya"
    s.phone.say({"t": "memory", "facts": [{"text": "call me Sam", "added": time.time()},
                                          {"text": "my password is hunter2", "added": time.time()}], "gone": {}})
    until(lambda: len(Memory().facts) == 2)
    got = s.phone.get("memory")                            # it lacks what is only here
    assert {f["text"] for f in got["facts"]} == {"my sister is Priya", "call me Sam"}
    s.submit("forget my sister")
    s.t._wake.set()
    gone = s.phone.get("memory")
    assert [f["text"] for f in gone["facts"]] == ["call me Sam"] and len(gone["gone"]) == 1
    s.phone.say({"t": "memory", **{k: gone[k] for k in ("facts", "gone")}})
    assert s.phone.quiet("memory", 0.4)                    # both know the same: nothing more to say


def test_files_to_the_phone(pair, tmp_path, monkeypatch):
    s = pair
    f = tmp_path / "docs" / "Report June.pdf"
    f.parent.mkdir()
    f.write_bytes(b"%PDF" + bytes(200_000))
    s.cfg.files["folders"] = [str(f.parent)]
    s.submit("send report june to my phone")
    assert "Sending Report June.pdf to Pixel 8" in s.hud.last["reply"]
    head, end = s.phone.get("file"), s.phone.get("file_end")
    assert head["name"] == "Report June.pdf" and end["ok"] and s.phone.files[head["id"]] == f.read_bytes()
    s.phone.say({"t": "file_got", "id": head["id"], "ok": True})
    until(lambda: ("Sent", "Report June.pdf is on Pixel 8.") in s.told)
    assert list(together.outbox().glob("*")) == []


def test_a_file_waits_and_is_sent_again_if_it_didnt_arrive(pair, tmp_path):
    s = pair
    f = tmp_path / "a.txt"
    f.write_text("hello")
    queue_file(f)                                          # as `jester send` does
    s.t._wake.set()
    s.phone.get("file_end")
    s.phone.close()                                        # before it said that it has it
    until(lambda: not s.t.peers.connected())
    s.phone.connect()
    head = s.phone.get("file")
    s.phone.get("file_end")
    s.phone.say({"t": "file_got", "id": head["id"], "ok": False, "text": "no room"})
    until(lambda: ("A file wasn't sent", "a.txt: no room") in s.told)


def test_a_file_from_the_phone(pair, tmp_path):
    from jester_core import devices
    s = pair
    fid = "0123456789abcdef"
    for name in ("../../evil.sh", "photo.jpg", "photo.jpg"):
        s.phone.say({"t": "file", "id": fid, "name": name, "size": 5})
        s.phone.say(devices.chunk(fid, b"hello"))
        s.phone.say({"t": "file_end", "id": fid, "ok": True})
        assert s.phone.get("file_got")["ok"] is True
    assert sorted(p.name for p in (tmp_path / "in").iterdir()) == ["_.._evil.sh", "photo (2).jpg", "photo.jpg"]
    s.phone.say({"t": "file", "id": fid, "name": "big", "size": 3})
    s.phone.say(devices.chunk(fid, b"hello"))
    s.phone.say({"t": "file_end", "id": fid, "ok": True})
    assert s.phone.get("file_got")["ok"] is False
    s.phone.say({"t": "file", "id": fid, "name": "huge", "size": 10**13})
    assert "too big" in s.phone.get("file_got")["text"]
    assert len(list((tmp_path / "in").iterdir())) == 3 and not (tmp_path / "evil.sh").exists()


def test_news_reaches_the_phone_only_when_you_are_away(pair):
    s = pair
    s.tell("Reminder", "stretch")
    assert s.phone.quiet("note", 0.3)
    s.here = False
    s.tell("Reminder", "call Mum")
    assert s.phone.get("note")["text"] == "call Mum"


def test_a_background_task_asks_on_the_phone_when_you_are_away(pair):
    s = pair
    s.here = False
    s.script += [reply(OPEN), reply(SEND), reply(DONE)]
    s.submit("in the background, send the draft")
    ask = s.phone.get("ask")
    assert ask["kind"] == "approve" and s.tab.sent == 0
    s.phone.say({"t": "answer", "id": ask["id"], "q": ask["q"], "kind": "approve"})
    until(lambda: s.tab.sent == 1)


@pytest.mark.parametrize("raw,name", [("a.txt", "a.txt"), ("../a", "_a"), ("C:\\x\\y.exe", "C__x_y.exe"), ("", "file"), ("...", "file"),
                                      ("con.txt", "_con.txt"), (".bashrc", "bashrc"), ("x" * 300 + ".pdf", "x" * 150 + ".pdf"),
                                      ("छुट्टी.jpg", "छुट्टी.jpg"), (None, "file")])
def test_file_names(raw, name):
    assert safe_name(raw) == name


def test_finding_the_file_you_mean(tmp_path):
    import os
    (tmp_path / "sub").mkdir()
    for i, n in enumerate(["report.pdf", "report old.pdf", "sub/holiday photo.jpg", "id_rsa", "Screenshot 1.png", "x.crdownload"]):
        (tmp_path / n).write_text("x")
        os.utime(tmp_path / n, (1000 + i, 1000 + i))
    find = lambda w: (p := find_file(w, [tmp_path])) and p.name   # noqa: E731
    assert find("report") == "report.pdf" and find("report.pdf") == "report.pdf" and find("old report") == "report old.pdf"
    assert find("holiday photo") == "holiday photo.jpg" and find("id_rsa") is None and find("a message") is None
    assert find("latest download") == "Screenshot 1.png" and find("the last pdf") == "report old.pdf"
    assert find("last screenshot") == "Screenshot 1.png" and find(str(tmp_path / "report.pdf")) == "report.pdf"


def test_what_is_kept_on_disk_is_readable(pair):
    assert json.loads((pair.t.peers._store).read_text())["phones"]


def test_phone_check_and_hardware_recheck(pair, monkeypatch):
    from test_background import pc
    pc(monkeypatch)
    pair.phone.say({"t": "web_check"})
    status = pair.phone.get("web_status")
    assert status["single"] == status["pair"] == ""
    pc(monkeypatch, cpu="pentium")
    pair.phone.say({"t": "web_start", "jobs": [{"id": "a", "text": "mail"}, {"id": "b", "text": "news"}]})
    for _ in range(2):
        end = pair.phone.get("state")
        assert not end["ok"] and "Pentium" in end["text"]
    assert not pair.seen and not pair.tab.log
    pair.script += [reply(OPEN), reply(DONE)]
    pair.phone.say({"t": "web_start", "jobs": [{"id": "c", "text": "check mail"}]})
    assert pair.phone.get("state", where=lambda m: m["state"] == "ended")["ok"]


def test_phone_can_stop_each_browser_job(pair, monkeypatch):
    from jester_desktop.background import Background
    from test_background import pc
    pc(monkeypatch)
    seen = []

    def run(self, job, control, approved):
        seen.append((job.remote.id, job.browser_only, job.lane))
        control.sleep(8)
        return None
    monkeypatch.setattr(Background, "_one", run)
    msg = {"t": "web_start", "jobs": [{"id": "a", "text": "one"}, {"id": "b", "text": "two"}]}
    pair.phone.say(msg)
    until(lambda: len(seen) == 2)
    assert sorted(seen) == [("a", True, 1), ("b", True, 2)]
    pair.phone.say({"t": "stop", "id": "b"})
    assert pair.phone.get("state")["id"] == "b"
    assert pair.background.running
    pair.phone.say({"t": "stop", "id": "a"})
    assert pair.phone.get("state")["id"] == "a"
    pair.phone.say(msg)
    pair.phone.say({"t": "web_check"})
    pair.phone.get("web_status")
    assert len(seen) == 2


def test_phone_research_requires_permission_and_stops_both_children(pair, monkeypatch):
    from test_background import pc
    from jester_desktop.background import Background
    pc(monkeypatch)
    pair.phone.say({"t": "web_check"})
    assert "Enable" in pair.phone.get("web_status")["research"]
    pair.phone.say({"t": "research_start", "jobs": [{"id": "deny", "text": "x | y"}]})
    assert not pair.phone.get("state")["ok"]
    pair.cfg.browser["orchestrator"] = True
    calls = []

    def one(self, job, control, approved, *, research):
        calls.append((job.lane, control))
        control.stop_event.wait(6)
        return None
    monkeypatch.setattr(Background, "_one", one)
    msg = {"t": "research_start", "jobs": [{"id": "go", "text": "a | b"}]}
    pair.phone.say(msg)
    until(lambda: len(calls) == 2)
    pair.phone.say({"t": "research_stop", "id": "go", "number": 2})
    until(lambda: dict(calls)[2].stopped)
    assert not dict(calls)[1].stopped
    pair.phone.say({"t": "stop", "id": "go"})
    assert pair.phone.get("state", where=lambda m: m["state"] == "ended")["status"] == "stopped"
    assert all(c.stopped for _, c in calls)
    pair.phone.say(msg)
    pair.phone.say({"t": "web_check"})
    pair.phone.get("web_status")
    assert len(calls) == 2


def test_automatic_phone_research_rechecks_pc_routing_and_budget(pair, monkeypatch):
    from test_background import pc
    from jester_desktop import research_route
    pc(monkeypatch)
    pair.cfg.browser["orchestrator"] = True
    monkeypatch.setattr(research_route, "affordable", lambda cfg, text: False)
    for tid, goal, expected in [
        ("mixed", "Compare prices in Pune and Delhi and message Sam", "single task"),
        ("budget", "Compare Chrome and Firefox", "estimated research cost"),
    ]:
        pair.phone.say({"t": "research_start", "automatic": True, "jobs": [{"id": tid, "text": goal}]})
        response = pair.phone.get("state", where=lambda m: m["state"] == "ended")
        assert not response["ok"] and expected in response["text"]


def test_stop_delivered_task_before_receipt_acknowledgement(pair, monkeypatch):
    phone = pair.phone
    say = phone.say
    monkeypatch.setattr(phone, "say", lambda msg: None if isinstance(msg, dict) and msg.get("t") == "ack" else say(msg))
    pair.submit("on my phone, open the clock")
    task = phone.get("task")
    assert any(m["t"] == "task" and m["id"] == task["id"] for _, m in pair.t.peers._kept[phone.id].values())
    pair.stop()
    assert phone.get("stop", timeout=2)["id"] == task["id"]
    assert all(m["t"] != "task" for _, m in pair.t.peers._kept[phone.id].values())
