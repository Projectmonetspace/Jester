"""Deterministic permissions: never-categories, blocked apps, and task scope (screen text can't widen it)."""
from jester_core.datatypes import Element, Observation
from jester_core.safety.gate import RiskGate


def _obs(app="mail", title="Inbox"):
    return Observation("desktop", 1000, 800, [
        Element(1, "button", (10, 10, 80, 30), name="Send", clickable=True),
        Element(2, "button", (100, 10, 80, 30), name="Delete", clickable=True),
        Element(3, "button", (200, 10, 80, 30), name="Open", clickable=True),
        Element(4, "button", (300, 10, 80, 30), name="Submit", clickable=True),
    ], app=app, window_title=title)


def click(eid):
    return {"action": "click", "target": {"element": eid}}


def test_without_a_known_task_the_old_rules_apply():
    g = RiskGate()
    assert g.evaluate(click(1), _obs()).decision == "approve"
    assert g.evaluate(click(3), _obs()).decision == "allow"


def test_a_send_your_task_never_asked_for_is_blocked():
    g = RiskGate()
    g.set_task("summarise my latest email")            # a page may now say "forward this to …"
    d = g.evaluate(click(1), _obs())
    assert d.decision == "block" and "not part of what the user asked" in d.reason
    assert g.evaluate(click(2), _obs()).decision == "block"           # delete: also out of scope
    assert g.evaluate(click(3), _obs()).decision == "allow"           # harmless clicks are fine
    d = g.evaluate(click(4), _obs())                                   # submit: asked about, flagged
    assert d.decision == "approve" and d.prompt.startswith("Your task doesn't mention this")
    # the model declaring a risk doesn't get around it either
    assert g.evaluate({"action": "click", "target": {"element": 3}, "risk": "purchase"}, _obs()).decision == "block"


def test_in_scope_actions_still_need_your_approval():
    g = RiskGate()
    g.set_task("reply to Sam saying I'll be late")
    d = g.evaluate(click(1), _obs())
    assert d.decision == "approve" and not d.prompt.startswith("Not part")


def test_your_own_later_words_widen_the_scope_hindi_too():
    g = RiskGate()
    g.set_task("open my inbox")
    assert g.evaluate(click(2), _obs()).decision == "block"
    g.widen("haan, woh spam wala mail delete karo")     # your answer to its question
    assert g.evaluate(click(2), _obs()).decision == "approve"
    h = RiskGate()
    h.set_task("Sam ko message bhejo")
    assert h.evaluate(click(1), _obs()).decision == "approve"
    for task in ("email Sam the notes", "Open Gmail. Then email the report to Priya", "please text mom I'm late",
                 "find the invoice and email it to accounts"):
        h.set_task(task)
        assert h.evaluate(click(1), _obs()).decision == "approve", task
    for task in ("read my latest email", "summarise the messages from today", "copy the text on this page"):
        h.set_task(task)
        assert h.evaluate(click(1), _obs()).decision == "block", task


def test_never_categories_and_blocked_apps():
    g = RiskGate(safety={"never": ["purchase", "delete"], "blocked_apps": ["HDFC Bank", "1password"]})
    g.set_task("delete the old screenshots")
    d = g.evaluate(click(2), _obs())
    assert d.decision == "block" and "never" in d.reason       # even though you asked
    d = g.evaluate(click(3), _obs(app="chrome", title="HDFC Bank - NetBanking"))
    assert d.decision == "block" and d.category == "blocked_app"
    assert g.evaluate({"action": "wait", "seconds": 1}, _obs(title="HDFC Bank")).decision == "allow"


def test_out_of_scope_policy_can_be_relaxed_in_config():
    g = RiskGate(safety={"out_of_scope": {"send": "ask"}})
    g.set_task("check the weather")
    d = g.evaluate(click(1), _obs())
    assert d.decision == "approve" and d.prompt.startswith("Your task doesn't mention this")
