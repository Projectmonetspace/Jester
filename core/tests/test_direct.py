"""Whole requests that need no model. Shared with the phone: fixtures/direct.json."""
import os
import time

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


class Form(Desk):
    def observe(self):
        o = super().observe()
        o.elements = [Element(i, "button", (i * 40, 10, 30, 20), name=n, clickable=True) for i, n in enumerate(("Submit", "Submit payment", "Send", "Delete", "next"), 1)]
        return o


def test_full_access_waives_only_the_plain_buttons_of_a_form(tmp_path, monkeypatch):
    for routine, name, asks in ((False, "Submit", 1), (True, "Submit", 0), (True, "Submit payment", 1), (True, "Send", 1), (True, "Delete", 1)):
        d = Form()
        a = agent(tmp_path, monkeypatch, d)
        a.routine, a.gate.orders = routine, ""
        r = control(a, "Files", {"action": "click", "control": name})
        assert (r.status, len(a.asked), len(r.cards)) == ("done", asks, asks), (routine, name, a.asked)
        assert "click" in d.did and all(s >= 0 for _, s in r.cards)


def test_a_question_that_waits_for_the_act_is_the_only_one(tmp_path, monkeypatch):
    for name, said in (("Send", None), ("next", "Click next in Files?")):
        a = agent(tmp_path, monkeypatch, Form())
        a.ask_act = "Click next in Files?"
        r = control(a, "Files", {"action": "click", "control": name})
        assert r.status == "done", (name, r.summary, a.asked)
        assert len(a.asked) == 1 and (said is None or a.asked == [said])
    d = Form()
    a = agent(tmp_path, monkeypatch, d)
    a.ask_act, a.ui.approve = "Click next in Files?", lambda prompt, c, timeout, ctl: a.asked.append(timeout)
    a.card_s = 60.0
    assert control(a, "Files", {"action": "click", "control": "next"}).status == "cancelled" and "click" not in d.did and a.asked == [60.0]


def test_text_waits_for_a_window_that_just_opened(tmp_path, monkeypatch):
    class Slow(Desk):
        looks = 0

        def observe(self):
            self.looks += 1
            f = [Element(1, "text_field", (0, 0, 300, 40), name="", value=self.line, editable=True, focused=True)] if self.looks > 4 else []
            return Observation("desktop", 800, 600, f, app="Files", window_title="Files")
    d = Slow()
    a = agent(tmp_path, monkeypatch, d)
    assert control(a, "Files", {"action": "type", "text": "hello"}).status == "done" and d.line == "hello" and d.looks > 4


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


def test_it_says_what_stayed_in_front(tmp_path, monkeypatch):
    """Windows can keep its own window there, such as the one that sets the computer up."""
    d = Desk()
    d.with_keyboard = d.observe
    real = d.perform

    def behind(action, points):
        was, got = d.front, real(action, points)
        d.front = was
        return got
    d.perform = behind
    a = agent(tmp_path, monkeypatch, d)
    a.direct = direct.Direct("app", app="Calculator")
    r = a.run("external request")
    assert (r.status, r.summary, r.verified) == ("done", "Opened Calculator. Still in front: Files", None)


def test_a_question_of_jesters_own_is_never_answered_by_a_program(tmp_path, monkeypatch):
    d = Desk()
    d.own_window_in_front = lambda: True
    a = agent(tmp_path, monkeypatch, d)
    assert control(a, "Files", {"action": "click", "control": "next"}).status == "failed" and d.did == []


class Windows(Desk):
    """The Calculator of Windows, as it was seen on Windows 11: its frame comes to the front first and is empty for a while. What is
    typed then is lost. Its display has a name of its own, and beside it is a list of what was worked out before."""

    def __init__(self, front="Files", *, empty=0, mode="Standard", history=(), lost=0, title="Calculator", deaf=False):
        super().__init__(front)
        self.empty, self.mode, self.history, self.lost, self.title, self.ready = empty, mode, list(history), lost, title, front == "Calculator"
        self.shown, self.app, self.deaf = "0", "", deaf

    def observe(self):
        if self.front != "Calculator":
            return super().observe()
        if not self.ready:
            self.empty -= 1
            self.ready = self.empty < 0
            return Observation("desktop", 800, 600, [], app="ApplicationFrameHost", window_title=self.title)
        els = [Element(i, "button", (i * 9, 90, 8, 8), name=str(i), clickable=True) for i in range(1, 11)]
        if self.mode != "Date":
            els.append(Element(21, "button", (0, 50, 30, 30), name="Clear", native_id="clearButton", clickable=True))
            els.append(Element(20, "text", (0, 0, 300, 40), name=f"Display is {self.shown}", native_id="CalculatorResults", focused=True))
        els += [Element(30 + i, "list_item", (400, 40 * i, 200, 30), name=f"{s}= {n}") for i, (s, n) in enumerate(self.history)]
        return Observation("desktop", 800, 600, els, app="ApplicationFrameHost", window_title=self.title)

    def with_keyboard(self):
        o = self.observe() if self.front != "Calculator" else Observation("desktop", 0, 0, app="ApplicationFrameHost", window_title=self.title)
        return Observation("desktop", 0, 0, app=o.app, window_title=o.window_title)

    def perform(self, action, points):
        keys = action.get("keys")
        self.did.append(action["action"] if not keys else "+".join(keys))
        if action["action"] == "open_app":
            self.front = "Calculator"
        elif action["action"] == "click" and action["target"] == {"element": 21}:
            self.deaf, self.shown, self.line = False, "0", ""
        elif not self.ready or self.deaf and keys != ["alt", "1"] or self.mode == "Date" and keys != ["alt", "1"]:
            pass
        elif keys == ["alt", "1"]:
            self.mode, self.shown = "Standard", "0"
        elif keys == ["escape"]:
            self.shown, self.line = "0", ""
        elif action["action"] == "type":
            if self.lost:
                self.lost -= 1
            else:
                self.line, self.shown = action["text"], action["text"].split("*")[-1]
        elif keys == ["enter"] and self.line:
            n = eval(self.line)                                      # noqa: S307
            self.shown = f"{n:,}" if self.mode == "Standard" else f"{n:X}"
            self.history.insert(0, (self.line, self.shown))
        return ActionResult(True)


TYPED = ["escape", "type", "enter"]


@pytest.mark.parametrize("device,did", [
    (Windows(empty=4), ["open_app", *TYPED]), (Windows("Calculator"), TYPED), (Windows("Calculator", lost=1), ["escape", "type", "alt+1", "click", "type", "enter"]),
    (Windows("Calculator", mode="Date"), ["alt+1", *TYPED]), (Windows("Calculator", mode="Programmer"), [*TYPED, "alt+1", "click", "type", "enter"]), (Windows("Calculator", deaf=True), ["escape", "type", "alt+1", "click", "type", "enter"]),
    (Windows("Calculator", history=[("847 × 36", "30,492")]), TYPED), (Windows(empty=1, title="Rechner"), ["open_app", *TYPED])],
    ids=["cold start", "open already", "keys lost once", "a mode without a display", "another mode", "nothing has the keyboard", "the same sum in its history", "another language"])
def test_the_calculator_of_windows(tmp_path, monkeypatch, device, did):
    monkeypatch.setattr(direct, "DISPLAY_WAIT_S", 0.3)
    a = agent(tmp_path, monkeypatch, device)
    a.direct = direct.match("Open the Windows Calculator app, calculate 847 × 36, and report the displayed result.")
    r = a.run("calculate")
    assert (r.status, r.verified, r.usage.calls, a.asked, r.plain) == ("done", True, 0, [], True), r.summary
    assert device.did == did and device.shown == "30,492" and "847 × 36 = 30,492" in r.summary
    assert set(r.spans) == {"start", "input", "verify"}


class AfterGraphs(Windows):
    """What was seen after its graphs: the display is there, the keyboard's numbers do nothing until the program is closed, its own keys work."""
    KEYS = {"8": "num8Button", "4": "num4Button", "7": "num7Button", "*": "multiplyButton", "3": "num3Button", "6": "num6Button", "=": "equalButton"}

    def observe(self):
        o = super().observe()
        if o.elements and self.mode == "Standard":
            more = self.shown != "0"                                # the line above the display: everything after it has another number then
            o.elements += [Element(60 + i + more, "button", (i * 40, 300, 30, 30), name=f"key {k}", native_id=n, clickable=True) for i, (k, n) in enumerate(self.KEYS.items())]
        return o

    def perform(self, action, points):
        x, y = points.get("target", (0, 0))
        if action["action"] != "click" or y < 300:
            was = self.shown, self.mode
            got = super().perform(action, points)
            self.deaf = True
            if action.get("keys") == ["alt", "1"] and was[1] == "Standard":
                self.shown = was[0]                                 # it was in that mode already: nothing is cleared
            return got
        k = list(self.KEYS)[int(x) // 40]
        self.did.append(k)
        if k == "=":
            self.shown = f"{eval(self.line):,}"                     # noqa: S307
        else:
            self.line += k
            self.shown = self.line.split("*")[-1] or self.shown
        return ActionResult(True)


@pytest.mark.parametrize("mode,shown,first", [("Date", "0", ["alt+1"]), ("Standard", "9,584", [])])
def test_the_calculators_own_keys_when_it_takes_none_from_the_keyboard(tmp_path, monkeypatch, mode, shown, first):
    d = AfterGraphs("Calculator", mode=mode, deaf=True)
    d.shown = shown
    a = agent(tmp_path, monkeypatch, d)
    a.direct = direct.match("Open Calculator and calculate 847 × 36")
    r = a.run("calculate")
    assert (r.status, r.verified, r.usage.calls, a.asked) == ("done", True, 0, []), r.summary
    assert d.did == [*first, "escape", "type", "alt+1", "click", *"847*36="] and d.shown == "30,492"


def test_the_history_is_never_taken_for_the_display(tmp_path, monkeypatch):
    monkeypatch.setattr(direct, "DISPLAY_WAIT_S", 0.1)
    d = Windows("Calculator", history=[("847 × 36", "30,492")], lost=9)
    a = agent(tmp_path, monkeypatch, d)
    a.direct = direct.match("Open Calculator and calculate 847 × 36")
    r = a.run("calculate")
    assert r.status == "failed" and "didn't arrive" in r.summary and r.usage.calls == 0


def test_nothing_is_typed_into_another_program_that_has_calculator_in_its_title(tmp_path, monkeypatch):
    class Editor(Windows):
        def observe(self):
            return Observation("desktop", 800, 600, [Element(1, "text_field", (0, 0, 300, 40), value=self.line, editable=True, focused=True)],
                               app="Notepad", window_title="calculator.txt - Notepad")
        with_keyboard = observe
    monkeypatch.setattr(direct, "DISPLAY_START_S", 0.2)
    d = Editor("Calculator")
    a = agent(tmp_path, monkeypatch, d)
    a.direct = direct.match("Open Calculator and calculate 847 × 36")
    assert a.run("calculate").status == "failed" and d.did == ["open_app"]


def test_a_calculator_gets_the_decimal_point_of_its_computer(tmp_path, monkeypatch):
    class German(Windows):
        decimal_point = ","

        def perform(self, action, points):
            if action["action"] == "type":
                assert action["text"] == "1,5*4"
                action = {**action, "text": "1.5*4"}
            return super().perform(action, points)
    d = German("Calculator")
    a = agent(tmp_path, monkeypatch, d)
    a.direct = direct.match("Open Calculator and calculate 1.5 × 4")
    assert a.run("calculate").success and d.shown == "6.0"


class Moving(Desk):
    """A click starts something that takes some looks to finish."""

    def __init__(self, moves=1):
        super().__init__("Notes")
        self.moves, self.stage, self.looks = moves, 0, 0

    def picture(self):
        from PIL import Image
        return Image.new("RGB", (80, 60), (40 * self.stage, 0, 0))

    def observe(self):
        self.looks += 1
        if self.did and self.stage < self.moves:
            self.stage += 1
        return Observation("desktop", 80, 60, [Element(1, "button", (10, 10, 20, 10), "Go", clickable=True)], time.time(), "Notes", "Notes", True, self.picture())

    def watch(self, image):
        last = [image.tobytes()]

        def moved():
            if self.did and self.stage < self.moves:
                self.stage += 1
            was, last[0] = last[0], self.picture().tobytes()
            return was != last[0]
        return moved

    def unchanged(self, seen):
        return seen.image.tobytes() == self.picture().tobytes()


@pytest.mark.parametrize("moves,same,looks", [(1, True, 1), (4, True, 1), (1, False, 2), (0, True, 1)])
def test_the_controls_are_read_once_when_the_picture_has_settled(tmp_path, monkeypatch, moves, same, looks):
    if moves:
        monkeypatch.setattr("jester_core.loop.SHOWS_S", 5.0)       # a slow computer gets there too
    dev = Moving(moves)
    seen = dev.observe()
    dev.looks = 0
    if not same:
        seen.image.putpixel((70, 50), (255, 255, 255))         # something far from the button is different now
    a = agent(tmp_path, monkeypatch, dev)
    a.direct = direct.Direct("hands", app="Notes", steps=({"action": "click", "target": {"element": 1}},), args={"seen": seen})
    r = a.run("click Go")
    assert r.success and a._left.image.getpixel((0, 0))[0] == 40 * moves
    assert dev.looks == looks or not moves and dev.looks > 1    # nothing moved: the controls are asked until the time is up
