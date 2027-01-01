"""Whole requests that need no model. Shared with the phone: fixtures/direct.json."""
import os

import pytest

from jester_core import direct, spec
from jester_core.config import load
from jester_core.datatypes import ActionResult, Element, Observation
from jester_core.loop import Agent
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_core.tools import ToolBox
from jester_core.tools.files import Files

F = spec.load_json("fixtures/direct.json")


@pytest.mark.parametrize("c", F["cases"], ids=lambda c: c["command"])
def test_what_is_done_without_a_model(c):
    d = direct.match(c["command"], c.get("opened", ""))
    assert (d.kind if d else None) == c["kind"]
    if d is None:
        return
    assert (d.url, d.tool, d.args, d.folder) == (c.get("url", ""), c.get("tool", ""), c.get("args", {}), c.get("folder", ""))
    if d.value is not None:
        assert (d.sum, direct.answer(d), direct.keys(d.sum)) == (c["sum"], c["answer"], c["keys"])
    else:
        assert d.app == c.get("app", "")


@pytest.mark.parametrize("c", F["shows"], ids=lambda c: f"{c['text']}: {c['sum']}")
def test_what_a_display_says(c):
    assert direct.shows(c["text"], direct.value(c["sum"])) is c["yes"]


class Desk:
    """A computer with a calculator of its own, and an app in front."""
    platform = "desktop"

    def __init__(self, front="Files", broken="", names=("Calculator", "Files")):
        self.front, self.broken, self.names, self.line, self.did = front, broken, list(names), "", []

    def app_names(self):
        return self.names

    def observe(self):
        els = [Element(1, "text_field", (0, 0, 300, 40), name="", value=self.line, editable=True, focused=True)] if self.front == "Calculator" else \
            [Element(1, "button", (0, 0, 90, 40), name="Send", clickable=True), Element(2, "button", (100, 0, 90, 40), name="Next", clickable=True),
             Element(3, "text_field", (0, 50, 300, 40), name="Title", value=self.line, editable=True)]
        return Observation("desktop", 800, 600, els, app=self.front, window_title=self.front)

    def perform(self, action, points):
        self.did.append(action["action"] if action["action"] != "hotkey" else "+".join(action["keys"]))
        name = action["action"]
        if name == "open_app":
            self.front = action["name"]
        elif name == "type":
            self.line += action["text"]
        elif action.get("keys") == ["escape"]:
            self.line = ""
        elif action.get("keys") == ["enter"]:
            self.line = self.broken or f"{eval(self.line):,}"        # noqa: S307
        return ActionResult(True)


def agent(tmp_path, monkeypatch, device, replies=(), **safety):
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "home"))
    cfg = load(None, {"log": {"enabled": False}, "safety": safety})
    fake = FakeProvider(list(replies))
    asked = []

    class UI:
        def hud(self, state): pass
        def approve(self, prompt, *a): asked.append(prompt); return True        # noqa: E702
        def handoff(self, *a): return False
        def ask(self, *a): return None
        def point(self, *a): return True
    a = Agent(cfg, device, UI(), Router(cfg, providers={"openrouter": fake}), settle_s=0)
    a.asked, a.fake = asked, fake
    return a


def test_a_sum_is_worked_out_without_a_model_or_a_look_at_the_screen(tmp_path, monkeypatch):
    class Blind(Desk):
        def observe(self): raise AssertionError("no need to look")
    a = agent(tmp_path, monkeypatch, Blind())
    r = a.run("What is 847 × 36?")
    assert (r.status, r.summary, r.verified, r.usage.calls, r.plain) == ("done", "847 × 36 = 30,492", True, 0, True)


@pytest.mark.parametrize("front", ["Files", "Calculator"])
def test_the_calculator_does_the_sum_and_its_display_is_read(tmp_path, monkeypatch, front):
    d = Desk(front)
    d.line = "99" if front == "Calculator" else ""
    a = agent(tmp_path, monkeypatch, d)
    r = a.run("Open Calculator and calculate 847 × 36.")
    assert (r.status, r.verified, r.usage.calls, a.asked) == ("done", True, 0, [])
    assert r.summary == "847 × 36 = 30,492. Calculator shows it." and d.line == "30,492"
    assert d.did == (["open_app"] if front == "Files" else []) + ["escape", "type", "enter"]


def test_a_wrong_display_is_never_called_done(tmp_path, monkeypatch):
    monkeypatch.setattr(direct, "DISPLAY_WAIT_S", 0.1)
    a = agent(tmp_path, monkeypatch, Desk(broken="30,493"))
    a.local_only = True
    r = a.run("Open Calculator and calculate 847 × 36.")
    assert r.status == "failed" and not r.success and "doesn't show" in r.summary and r.usage.calls == 0


def test_what_a_simple_calculator_reads_differently_goes_to_the_model(tmp_path, monkeypatch):
    d = Desk()
    a = agent(tmp_path, monkeypatch, d)
    a.local_only = True
    assert a.run("Open Calculator and calculate 2+3*4").status == "failed" and "type" not in d.did


def files(tmp_path, a):
    (tmp_path / "Work").mkdir(exist_ok=True)
    f = Files([str(tmp_path / "Work")])
    a.tools = ToolBox(f.tools())
    return tmp_path / "Work"


def test_a_file_is_written_moved_and_deleted_without_a_model(tmp_path, monkeypatch):
    a = agent(tmp_path, monkeypatch, Desk())
    work = files(tmp_path, a)
    r = a.run("Create a file called notes.txt in the Work folder with the text hello.")
    assert (r.status, r.usage.calls, r.plain, a.asked) == ("done", 0, True, []) and (work / "notes.txt").read_text() == "hello"
    assert a.run("rename notes.txt to old.txt").success and not (work / "notes.txt").exists() and (work / "old.txt").read_text() == "hello"
    assert a.run("delete the file old.txt").success and not (work / "old.txt").exists()
    assert a.asked == [f"Delete Work{os.sep}old.txt?"] and not a.fake.requests
    listed = a.run("list the files in the Work folder")
    assert listed.success and listed.plain is False         # what is in your folder is yours: an external agent gets it only with your yes


def test_a_file_that_is_there_is_only_replaced_with_your_yes(tmp_path, monkeypatch):
    a = agent(tmp_path, monkeypatch, Desk())
    work = files(tmp_path, a)
    (work / "notes.txt").write_text("mine")
    a.ui.approve = lambda prompt, *x: a.asked.append(prompt)
    assert a.run("Create a file called notes.txt in the Work folder with the text hello.").status == "cancelled"
    assert a.asked == [f"Replace Work{os.sep}notes.txt?"] and (work / "notes.txt").read_text() == "mine"


def test_a_folder_that_isnt_there_is_not_made_up(tmp_path, monkeypatch):
    a = agent(tmp_path, monkeypatch, Desk())
    work = files(tmp_path, a)
    a.local_only = True
    assert a.run("Create a file called n.txt in the Taxes folder with the text hello.").status == "failed" and not list(work.iterdir())


def test_an_address_goes_to_the_browser_and_a_blocked_one_doesnt(tmp_path, monkeypatch):
    class Web(Desk):
        def open_url(self, url, app):
            self.did.append((url, app))
            return ActionResult(True)
    d = Web()
    a = agent(tmp_path, monkeypatch, d)
    r = a.run("go to example.com/a in Firefox")
    assert (r.status, r.usage.calls, d.did) == ("done", 0, [("https://example.com/a", "Firefox")])
    a = agent(tmp_path, monkeypatch, Web(), blocked_apps=["example.com"])
    r = a.run("go to example.com/a")
    assert r.status == "failed" and "blocked" in r.summary and a.device.did == []


def test_an_address_you_named_is_not_asked_about_but_one_from_an_agent_is(tmp_path, monkeypatch):
    class Web(Desk):
        def open_url(self, url, app):
            self.did.append(url)
            return ActionResult(True)
    a = agent(tmp_path, monkeypatch, Web())
    assert a.run("go to http://192.168.1.5/status").success and a.asked == []
    a = agent(tmp_path, monkeypatch, Web())
    a.direct = direct.Direct("go_to", url="http://192.168.1.5/status")
    assert a.run("external request").success and a.asked == ["Open 192.168.1.5 on your own network?"]
    a = agent(tmp_path, monkeypatch, Web())
    assert a.run("go to example.com/?q=" + "a" * 400).success and "a lot of data" in a.asked[0]


def control(a, app, *steps):
    a.direct, a.local_only = direct.Direct("control", app=app, steps=steps), True
    return a.run("external request")


def test_a_named_control_in_the_named_program_and_nowhere_else(tmp_path, monkeypatch):
    d = Desk()
    a = agent(tmp_path, monkeypatch, d)
    r = control(a, "Files", {"action": "click", "control": "next"})
    assert (r.status, d.did, a.asked, r.usage.calls) == ("done", ["click"], [], 0)
    assert control(a, "Calculator", {"action": "click", "control": "next"}).status == "failed"
    assert control(a, "Files", {"action": "click", "control": "Nothing"}).status == "failed"
    assert d.did == ["click"]
    control(a, "Files", {"action": "click", "control": "Send"})            # what would ask you for a model asks you here too
    assert d.did == ["click", "click"] and len(a.asked) == 1 and "send" in a.asked[0].lower()


def test_blocked_apps_and_never_hold_for_an_external_agent_too(tmp_path, monkeypatch):
    d = Desk()
    a = agent(tmp_path, monkeypatch, d, blocked_apps=["files"])
    assert control(a, "Files", {"action": "click", "control": "next"}).status == "failed" and d.did == []
    a = agent(tmp_path, monkeypatch, d, never=["send"])
    assert control(a, "Files", {"action": "click", "control": "Send"}).status == "failed" and d.did == []


def test_stop_ends_it_between_two_steps(tmp_path, monkeypatch):
    d = Desk()
    a = agent(tmp_path, monkeypatch, d)
    real = d.perform
    d.perform = lambda action, points: (real(action, points), a.control.stop())[0]
    r = a.run("Open Calculator and calculate 847 × 36.")
    assert r.status == "stopped" and d.did == ["open_app"]


def test_a_page_cant_pass_for_a_program():
    def o(app, title):
        return Observation("desktop", 1, 1, app=app, window_title=title)
    assert direct.is_front(o("notepad", "a.txt - Notepad"), "Notepad") and direct.is_front(o("ApplicationFrameHost", "Calculator"), "Calculator")
    assert direct.is_front(o("WINWORD", "Letter - Word"), "Microsoft Word") and direct.is_front(o("chrome", "x - Google Chrome"), "browser")
    assert not direct.is_front(o("chrome", "Notepad"), "Notepad") and not direct.is_front(o("gedit", "Notepad - gedit"), "Notepad")


def test_windows_and_programs_by_their_name(tmp_path, monkeypatch):
    d = Desk()
    d.window = lambda op, app, blocked, control: (d.did.append((op, app)), ActionResult(True, data={"summary": "Minimized Files."}))[1]
    a = agent(tmp_path, monkeypatch, d)
    a.direct = direct.Direct("window", app="Files", args={"op": "minimize"})
    r = a.run("external request")
    assert (r.status, r.summary, d.did, r.usage.calls) == ("done", "Minimized Files.", [("minimize", "Files")], 0)
    a = agent(tmp_path, monkeypatch, d)
    a.direct = direct.Direct("app", app="Calculator")
    r = a.run("external request")
    assert (r.status, r.summary, r.verified, d.front) == ("done", "Opened Calculator", True, "Calculator")


def test_a_question_of_jesters_own_is_never_answered_by_a_program(tmp_path, monkeypatch):
    d = Desk()
    d.own_window_in_front = lambda: True
    a = agent(tmp_path, monkeypatch, d)
    assert control(a, "Files", {"action": "click", "control": "next"}).status == "failed" and d.did == []
