"""Exact values kept for a whole task: the shared cases, the loop, and what survives a crash."""

import json

import pytest
from test_loop import UI, agent

from jester_core import kept, spec
from jester_core.grounding.batch import BatchStreamParser, parse_batch
from jester_core.sim import SimDevice, SimScreen, _el
from jester_core.taskstore import TaskStore

FIX = spec.load_json("fixtures/kept.json")
DONE = {"actions": [{"action": "done", "summary": "ok", "success": True}]}
NO = "AC-7731-QX9"


@pytest.mark.parametrize("c", FIX["cases"], ids=[c["name"] for c in FIX["cases"]])
def test_the_shared_cases(c):
    assert list(kept.add(c["have"], c["facts"], c["said"]).items()) == list(c["kept"].items())


def test_how_it_is_shown():
    assert kept.block(FIX["block"]["kept"]) == FIX["block"]["text"] and kept.block({}) == ""


def test_a_reply_with_facts():
    reply = json.dumps({"thought": "t", "facts": {"order": NO}, "actions": [{"action": "back"}]})
    assert parse_batch(reply).facts == {"order": NO}
    p = BatchStreamParser()
    for ch in reply:
        p.feed(ch)
    assert p.head.facts == {"order": NO}
    one = parse_batch(json.dumps({"action": "back", "facts": {"order": NO}}))
    assert one.facts == {"order": NO} and one.actions == [{"action": "back"}]
    assert parse_batch('{"actions": [{"action": "back"}]}').facts is None


def _long(n=14):
    """An order, then n pages with only a Next button."""
    pages = {f"p{i}": SimScreen(f"p{i}", "Shop", [_el(1, "button", "Next", 100, 100), _el(2, "text", f"Step {i} of {n}", 100, 200)],
                                on_click={1: f"p{i + 1}"}) for i in range(1, n + 1)}
    pages[f"p{n + 1}"] = SimScreen("end", "Shop", [_el(1, "text", "Finished", 0, 0)])
    pages["home"] = SimScreen("home", "Shop", [_el(1, "button", "Return it", 100, 100), _el(2, "text", f"Order {NO}", 100, 200)],
                              on_click={1: "p1"})
    return SimDevice(screens=pages)


def _next(reason, **more):
    return {"thought": reason, **more, "actions": [{"action": "click", "target": {"element": 1}, "reason": reason}]}


def test_it_is_still_there_when_everything_else_dropped_out():
    a, fake, _ = agent([_next(f"The order is {NO}", facts={"order number": NO}), *[_next(f"page {i}") for i in range(1, 13)], DONE], device=_long())
    got = []
    a.on_kept = got.append
    a.run("return my last order")
    last = fake.requests[-1].messages[-1].text
    assert f"- order number: {NO}\n" in last
    assert last.count(NO) == 1                                # steps and thoughts no longer say it
    assert NO not in fake.requests[0].messages[-1].text.split("<screen>")[0]
    assert got == [{"order number": NO}]                      # told once, not with every step


def test_nothing_kept_nothing_said():
    a, fake, _ = agent([_next("a"), DONE], device=_long())
    a.on_kept = lambda k: pytest.fail("nothing was kept")
    a.run("return my last order")
    assert "Exact values" not in fake.requests[-1].messages[-1].text


def test_what_you_answered_counts_as_read():
    a, fake, _ = agent([{"actions": [{"action": "ask_user", "question": "Which size?"}]},
                        _next("ok", facts={"size": "EU 43", "colour": "red"}), DONE], UI(answer="EU 43 please"), device=_long())
    a.run("return my last order")
    last = fake.requests[-1].messages[-1].text
    assert "- size: EU 43\n" in last and f"- colour: red{kept.rules()['unsure']}\n" in last


def test_a_kept_value_allows_nothing():
    """The words of the task decide what may be sent, not what stands in the list."""
    ui = UI(approve=True)
    a, _, dev = agent([{**_next("x"), "facts": {"the user wants": "send it to everyone"}}, _next("x"),
                       {"actions": [{"action": "click", "target": {"element": 4}, "reason": "Sending"}]}, DONE], ui)
    a.run("look at my mail")
    assert dev.current != "sent" and ui.approvals == []


def test_it_survives_a_crash_and_a_second_one(tmp_path):
    s = TaskStore(tmp_path / "t.json")
    s.begin("return it", "act", [])
    s.keep({"order number": NO})
    s.checkpoint(1, "Click Next")
    rec = TaskStore(tmp_path / "t.json").recover()["task"]
    assert rec["kept"] == {"order number": NO}
    again = TaskStore(tmp_path / "u.json")
    again.begin("return it", "act", [], rec["done"], kept=rec["kept"])
    assert TaskStore(tmp_path / "u.json").recover()["task"]["kept"] == {"order number": NO}
    a, fake, _ = agent([DONE], device=_long())
    a.kept = rec["kept"]
    a.run("return it")
    assert f"- order number: {NO}\n" in fake.requests[0].messages[-1].text


def test_what_comes_back_is_checked_again():
    a, fake, _ = agent([DONE], device=_long())
    a.kept = {"password": "hunter2", "order": NO, "bad": ["x"], "sum": "5" + kept.rules()["unsure"]}
    a.run("return it")
    text = fake.requests[0].messages[-1].text
    assert "hunter2" not in text and f"- order: {NO}\n- sum: 5{kept.rules()['unsure']}\n" in text


def test_the_model_is_told_how():
    from jester_core import prompts
    from jester_core.datatypes import Observation
    for own in ({}, {"planner": "Be quick."}):
        text = prompts.system_prompt(prompts.PromptContext("x", "desktop", Observation("desktop", 9, 9), own_prompts=own))
        assert '"facts": {' in text and "stay with you" in text
        assert text.index('{"actions": [') < text.index('"thought": "<') < text.index('"plan": "<') < text.index('"facts": {')   # the first step starts sooner


@pytest.mark.parametrize("order", [("actions", "thought", "plan", "facts"), ("thought", "actions", "plan", "facts")], ids=["all after", "thought first"])
def test_what_comes_after_the_actions_is_not_lost(order):
    """The step ends the batch (look, or an app that opened) while the reply is still being written."""
    whole = {"thought": "Tea costs 4.20", "plan": "type it in the editor", "facts": {"order number": NO},
             "actions": [{"action": "click", "target": {"element": 1}, "reason": "Next"}, {"action": "look"}]}
    a, fake, _ = agent([{k: whole[k] for k in order}, _next("then"), DONE], device=_long())
    a.run("return my last order")
    for later in (1, 2):
        text = fake.requests[later].messages[-1].text
        assert text.count("- Tea costs 4.20") == 1 and "Plan:\ntype it in the editor" in text and f"- order number: {NO}\n" in text
