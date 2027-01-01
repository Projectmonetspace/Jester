"""No more tabs or windows are closed than you asked for."""
import json

import pytest

from jester_core import closing, config, spec
from jester_core.datatypes import ActionResult, Element, Observation
from jester_core.loop import Agent, NullInteraction
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router

CASES = json.loads((spec.spec_dir() / "fixtures" / "closing.json").read_text(encoding="utf-8"))
SCREEN = CASES["screen"]
SCREEN = Observation(SCREEN["platform"], SCREEN["width"], SCREEN["height"], [Element.from_dict(e) for e in SCREEN["elements"]], app=SCREEN["app"])


@pytest.mark.parametrize("case", CASES["what"], ids=lambda c: json.dumps(c["action"])[:70])
def test_what_a_step_closes(case):
    assert closing.what(case["action"], SCREEN) == case["is"]


@pytest.mark.parametrize("case", CASES["asked"], ids=lambda c: c["say"])
def test_how_many_you_asked_for(case):
    assert closing.asked(case["say"]) == case["n"]


class Browser:
    """Chrome as Jester reads it: the tabs in a row, each with its Close button. The next one is selected when one goes."""
    platform = "desktop"

    def __init__(self, *tabs, deaf=0):
        self.tabs, self.deaf, self.pressed = list(tabs), deaf, 0

    def observe(self):
        els = []
        for i, t in enumerate(self.tabs):
            els += [Element(2 * i + 1, "tab", (i * 200, 0, 200, 36), name=t, clickable=True, selected=i == len(self.tabs) - 1),
                    Element(2 * i + 2, "button", (i * 200 + 170, 8, 20, 20), name="Close", clickable=True)]
        return Observation("desktop", 1840, 1000, els, app="Google Chrome", window_title=self.tabs[-1] if self.tabs else "")

    def perform(self, action, points):
        self.pressed += 1
        if self.deaf:
            self.deaf -= 1
        elif action["action"] == "hotkey":
            self.tabs.pop()
        else:
            del self.tabs[points["target"][0] // 200]
        return ActionResult(True)


class UI(NullInteraction):
    def __init__(self, yes=False):
        super().__init__()
        self.yes, self.asked = yes, []

    def approve(self, prompt, category, timeout_s, control):
        self.asked.append(prompt)
        return self.yes


def run(task, browser, yes=False, steps=8, one=None, **more):
    """A model that closes the tab in front again and again, as a real one did."""
    script = []
    for i in range(steps):
        n = 2 * (len(browser.tabs) - i)
        script.append(one or {"action": "click", "target": {"element": max(n, 2)}, "reason": "Closing the selected tab"})
    cfg = config.load(overrides={"roles": {"actor": ["fake:demo"]}, "log": {"enabled": False}})
    fake, ui = FakeProvider(script=script), UI(yes)
    a = Agent(cfg, browser, ui, Router(cfg, providers={"fake": fake}), settle_s=0)
    for k, v in more.items():
        setattr(a, k, v)
    return a.run(task), ui, fake


CTRL_W = {"action": "hotkey", "keys": ["ctrl", "w"], "reason": "Closing the tab"}


@pytest.mark.parametrize("one", [None, CTRL_W], ids=["button", "keys"])
@pytest.mark.parametrize("task, left", [("close the tab about LLMs", 3), ("close the last two tabs", 2), ("close the tab, then close the other tab", 2)])
def test_a_model_that_goes_on_closing_is_stopped(task, left, one):
    b = Browser("Mail", "Jester - session", "Docs", "LLMs - Google Search")
    res, ui, fake = run(task, b, one=one)
    assert len(b.tabs) == left and not ui.asked             # refused, not asked: your words were clear
    seen = [r.messages[-1].text for r in fake.requests]
    assert "what is in front now is another one" in seen[1]
    assert any("kept open" in s for s in seen)


def test_all_of_them_means_all():
    b = Browser("Mail", "Jester - session", "Docs", "LLMs - Google Search")
    res, ui, _ = run("close all tabs", b, steps=4)
    assert b.tabs == [] and not ui.asked


def test_where_your_words_dont_say_you_are_asked():
    b = Browser("Mail", "Docs", "LLMs")
    res, ui, _ = run("tidy up my browser", b)
    assert b.tabs == ["Mail", "Docs"] and ui.asked == ["Close another tab? Jester has closed one already."] and res.status == "cancelled"
    b = Browser("Mail", "Docs", "LLMs")
    run("tidy up my browser", b, yes=True, steps=3)
    assert b.tabs == []


def test_one_that_didnt_visibly_work_is_asked_about_not_refused():
    b = Browser("Mail", "Docs", "LLMs", deaf=1)
    last = {"action": "click", "target": {"element": 6}, "reason": "Closing the tab"}
    _, ui, _ = run("close the tab about LLMs", b, yes=True, steps=2, one=last)
    assert b.tabs == ["Mail", "Docs"] and len(ui.asked) == 1


def test_a_task_nobody_looked_at_asks_before_it_closes_anything():
    """A connected program's task that began without a question."""
    b = Browser("Mail", "Docs", "LLMs")
    res, ui, _ = run("close the tab about LLMs", b, ask_closing=True)
    assert b.tabs == ["Mail", "Docs", "LLMs"] and ui.asked == ["Close this tab? Work that isn't saved may be lost."] and res.status == "cancelled"
    assert [c for c, _ in res.cards] == ["other"]
    b = Browser("Mail", "Docs", "LLMs")
    _, ui, _ = run("close the tab about LLMs", b, yes=True, ask_closing=True)
    assert b.tabs == ["Mail", "Docs"] and len(ui.asked) == 1              # one was asked for, and no more than one is closed


def test_finishing_after_a_refusal_is_done_not_failed():
    b = Browser("Mail", "Docs", "LLMs")
    cfg = config.load(overrides={"roles": {"actor": ["fake:demo"]}, "log": {"enabled": False}})
    close = lambda n: {"action": "click", "target": {"element": n}, "reason": "Closing the selected tab"}  # noqa: E731
    fake = FakeProvider(script=[close(6), close(4), {"action": "done", "summary": "Closed it", "success": True}])
    res = Agent(cfg, b, UI(), Router(cfg, providers={"fake": fake}), settle_s=0).run("close the tab about LLMs")
    assert res.status == "done" and res.success and b.tabs == ["Mail", "Docs"] and len(fake.requests) == 3
