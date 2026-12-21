"""Outcome verification: "done" is checked against the screen, not taken on the model's word."""

from jester_core import config
from jester_core.loop import Agent, NullInteraction
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_core.sim import SimDevice


def run(script):
    cfg = config.load(overrides={"roles": {"planner": ["fake:demo"]}, "log": {"enabled": False}})
    fake = FakeProvider(script=script)
    a = Agent(cfg, SimDevice(), NullInteraction(), Router(cfg, providers={"fake": fake}), settle_s=0)
    return a.run("check my inbox for anything new"), fake


OPEN_MAIL = {"actions": [{"action": "click", "target": {"element": 1}}]}  # Launcher → Mail inbox


def test_evidence_on_the_screen_verifies():
    res, fake = run([OPEN_MAIL, {"action": "done", "summary": "Mail is open", "success": True,
                                 "evidence": "lunch on friday?  — SAM"}])  # case, spacing and dashes don't matter
    assert res.success and res.verified is True and len(fake.requests) == 2


def test_claimed_evidence_that_is_not_there_gets_one_more_turn():
    res, fake = run([OPEN_MAIL,
                     {"action": "done", "summary": "Sent", "success": True, "evidence": "Message sent"},
                     {"action": "done", "summary": "Mail is open", "success": True, "evidence": "Compose"}])
    assert res.success and res.verified is True and len(fake.requests) == 3
    assert "is not on the screen" in fake.requests[2].messages[-1].text


def test_still_not_there_finishes_unconfirmed_and_says_so():
    bad = {"action": "done", "summary": "Sent it", "success": True, "evidence": "Message sent"}
    res, fake = run([OPEN_MAIL, bad, bad])
    assert res.status == "done" and res.verified is False and len(fake.requests) == 3
    assert "couldn't confirm" in res.summary


def test_no_evidence_or_no_action_costs_nothing_extra():
    res, fake = run([OPEN_MAIL, {"action": "done", "summary": "Mail is open", "success": True}])
    assert res.success and res.verified is None and len(fake.requests) == 2
    res, fake = run([{"action": "done", "summary": "It's 4 pm", "success": True, "evidence": "nowhere"}])
    assert res.verified is None and len(fake.requests) == 1  # answered without acting: nothing to check
