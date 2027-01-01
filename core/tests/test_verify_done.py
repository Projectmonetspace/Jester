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


def test_evidence_copied_with_its_role_and_state_counts():
    """A real model finished with 'tab "Mail page" (selected)' as its evidence, was told that this isn't on the screen, and went on."""
    for line, turns in (('button "Compose"', 2), ('[3] button "Compose" (focused) at 10%,5%', 2), ('button "Sent"', 3), ('saved "Compose"', 3)):
        done = {"action": "done", "summary": "Mail is open", "success": True, "evidence": line}
        res, fake = run([OPEN_MAIL, done, done])
        assert res.success and len(fake.requests) == turns, line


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


# ---------------------------------------------------------------- proof must be newer than what it proves

def _agent(script, dev, task, yes=True):
    cfg = config.load(overrides={"roles": {"planner": ["fake:demo"]}, "log": {"enabled": False}})
    fake = FakeProvider(script=script)

    class Yes(NullInteraction):
        def approve(self, *a):
            return yes
    a = Agent(cfg, dev, Yes(), Router(cfg, providers={"fake": fake}), settle_s=0)
    return a.run(task), fake


COMPOSE = {"actions": [{"action": "click", "target": {"element": 1}, "reason": "Compose"}]}
SUBJECT = {"action": "done", "summary": "Email sent", "success": True, "evidence": "Subject"}


def test_a_word_from_a_screen_on_the_way_does_not_show_that_it_was_sent():
    res, fake = _agent([OPEN_MAIL, COMPOSE, SUBJECT, SUBJECT], SimDevice(), "email Sam that I am late")
    assert res.verified is False and "couldn't confirm" in res.summary
    assert "you were told to send it, and no step has done that" in fake.requests[3].messages[-1].text


def test_the_same_word_is_fine_when_opening_it_was_all_you_asked():
    res, fake = _agent([OPEN_MAIL, COMPOSE, SUBJECT], SimDevice(), "open a new message window for me")
    assert res.verified is True and len(fake.requests) == 3


def test_after_sending_only_something_new_shows_it():
    from test_reliability import Mail
    send = {"actions": [{"action": "click", "target": {"element": 1}, "reason": "Sending"}]}

    def done(evidence):
        return {"action": "done", "summary": "Sent", "success": True, "evidence": evidence}
    res, _ = _agent([send, done("Message sent 1")], Mail(), "send the mail")
    assert res.verified is True
    typing = {"actions": [{"action": "type", "text": "Hello Sam", "target": {"element": 2}}]}
    res, fake = _agent([typing, send, done("Hello Sam"), done("Hello Sam")], Mail(), "send the mail")   # still in the box: not sent
    assert res.verified is False and "was already there before your last step" in fake.requests[3].messages[-1].text


def test_a_form_that_was_filled_in_is_shown_by_its_boxes():
    from test_reliability import Mail
    res, _ = _agent([{"actions": [{"action": "type", "text": "Asha Rao", "target": {"element": 2}}]},
                     {"action": "done", "summary": "Filled in", "success": True, "evidence": "Asha Rao"}], Mail(), "put Asha Rao in the subject")
    assert res.verified is True


def test_words_older_than_the_last_step_are_not_called_proof():
    """Nothing was sent or bought: no extra turn for it, but it isn't called confirmed either."""
    from jester_core.sim import SimScreen, _el
    button = _el(1, "button", "Next", 0, 0)
    dev = SimDevice(screens={"home": SimScreen("home", "App", [button, _el(2, "text", "Welcome", 0, 90)], on_click={1: "list"}),
                             "list": SimScreen("list", "App", [button, _el(2, "text", "Three letters", 0, 90)], on_click={1: "one"}),
                             "one": SimScreen("one", "App", [_el(2, "text", "Three letters", 0, 90), _el(3, "text", "Dear Sam", 0, 180)])})
    res, fake = _agent([OPEN_MAIL, OPEN_MAIL, {"action": "done", "summary": "ok", "success": True, "evidence": "Three letters"}], dev, "look at the newest one")
    assert res.verified is None and len(fake.requests) == 3
