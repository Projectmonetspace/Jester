"""Jester checks for itself: what was typed, whether it is really done, and that nothing you approved happens twice."""
from __future__ import annotations

from dataclasses import replace

import pytest
from jester_core.datatypes import ActionResult, Element
from jester_core.providers.base import AuthError, ProviderError, RateLimited
from jester_core.sim import SimDevice
from jester_core.taskstore import TaskStore, done_steps, resume_text
from test_loop import UI, agent

SEND = {"action": "click", "target": {"element": 1}, "reason": "Sending the mail"}
DONE = {"action": "done", "summary": "Sent.", "success": True}


class Mail(SimDevice):
    """A box and a Send button. `types(text)` is what ends up in the box; `sends()` what pressing the button returns."""

    def __init__(self, types=lambda t: t, sends=lambda: ActionResult(ok=True), after="Message sent"):
        super().__init__()
        self.types, self.sends, self.after = types, sends, after
        self.box, self.note, self.sent, self.entered = "", "", 0, 0

    def observe(self):
        o = super().observe()
        o.app, o.window_title = "Mail", "Mail"
        o.elements = [replace(e) for e in (
            Element(1, "button", (0, 0, 80, 30), "Send", clickable=True),
            Element(2, "text_field", (0, 50, 300, 30), "Subject", value=self.box, editable=True, focused=True),
            Element(3, "text", (0, 100, 300, 30), self.note or "Drafts"))]
        return o

    def perform(self, action, points):
        if action["action"] == "type":
            if action["text"]:
                self.box = self.types(action["text"])
            self.entered += bool(action.get("submit"))
            return ActionResult(ok=True)
        r = self.sends()
        self.sent += 1
        if r.ok:
            self.note = f"{self.after} {self.sent}"
        return r


def run(script, dev, ui=None, task="send the mail", **kw):
    ui = ui or UI(approve=True)
    a, fake, _ = agent(script, ui, dev, **kw)
    a.model_waits = (0.0, 0.0, 0.0)
    return a, fake, ui, a.run(task)


# ---------------------------------------------------------------- what was typed

def typing(text="Invoices for May", **kw):
    return {"action": "type", "text": text, "target": {"element": 2}, "reason": "Subject", **kw}


def test_lost_letters_are_noticed_and_enter_is_not_pressed():
    dev = Mail(types=lambda t: t.replace("o", ""))
    _, fake, _, _ = run([typing(submit=True), DONE], dev, task="send the mail with the subject invoices for may")
    assert dev.entered == 0
    told = str(fake.requests[1].messages)
    assert "the box now shows “Invices fr May”, not your text, so Enter was not pressed" in told


@pytest.mark.parametrize("shows", [lambda t: t, lambda t: t.upper(), lambda t: t + " 2026", lambda t: "", lambda t: "\u2022" * 9])
def test_boxes_that_format_complete_or_hide_are_fine(shows):
    dev = Mail(types=shows)
    _, fake, _, _ = run([typing(submit=True), DONE], dev, task="send the mail with the subject invoices for may")
    assert dev.entered == 1 and "the box now shows" not in str(fake.requests[-1].messages)


# ---------------------------------------------------------------- really done

def test_words_that_were_there_before_prove_nothing():
    dev = Mail()
    _, fake, _, res = run([SEND, {**DONE, "evidence": "Subject"}, {**DONE, "evidence": "Message sent"}], dev)
    assert "was already on the screen before you began" in str(fake.requests[2].messages)
    assert res.success and res.verified is True and dev.sent == 1


def test_a_send_nobody_can_confirm_says_so():
    dev = Mail()
    _, _, _, res = run([SEND, DONE], dev)
    assert res.success and res.verified is False and "couldn't confirm" in res.summary


def test_done_right_after_a_failed_step_is_not_believed():
    dev = Mail(sends=lambda: ActionResult(ok=False, error="no such window"))
    _, fake, _, res = run([{**SEND, "target": {"element": 3}}, DONE, DONE], dev, task="show me what the drafts say")
    assert "not finished: your last step didn" in str(fake.requests[-1].messages) and res.verified is False


# ---------------------------------------------------------------- nothing twice

def test_the_same_approval_again_says_so_on_the_card():
    docs, ui = [], UI(approve=True)
    ui.hud = docs.append
    dev = Mail()
    run([SEND, SEND, {**DONE, "evidence": "Message sent 2"}], dev, ui)
    cards = [d.get("reply", "") for d in docs if d["state"] == "approval"]
    assert len(cards) == 2 and "already" not in cards[0] and "You already approved this once in this task, and it was done" in cards[1]


SAVE = {"action": "click", "target": {"element": 3}, "reason": "Saving", "risk": "submit"}


def test_what_was_approved_once_is_asked_again_even_if_the_model_calls_it_harmless():
    docs, ui = [], UI(approve=True)
    ui.hud = docs.append
    dev = Mail()
    dev.perform = lambda action, points: ActionResult(ok=True)            # nothing on the screen shows that it worked
    _, fake, _, _ = run([SAVE, {**SAVE, "risk": "none"}, {**SAVE, "risk": "none", "target": {"element": 2}}, DONE, DONE], dev, ui, task="save it")
    cards = [d.get("reply", "") for d in docs if d["state"] == "approval"]
    assert len(cards) == 2 and "You already approved this once" in cards[1]        # the other box was never asked about
    assert "It was approved and done, so it may have worked" in str(fake.requests[1].messages)


def test_a_failed_send_may_have_worked():
    dev = Mail(sends=lambda: ActionResult(ok=False, error="timed out"))
    _, fake, _, _ = run([SEND, {"action": "done", "summary": "no", "success": False}], dev)
    assert "timed out. It may still have gone through: look before you try again" in str(fake.requests[1].messages)


def test_the_intent_is_on_disk_before_it_happens(tmp_path):
    store, seen = TaskStore(tmp_path / "tasks.json"), []
    store.begin("send the mail", "act", [])
    dev = Mail(sends=lambda: (seen.append(TaskStore(tmp_path / "tasks.json").state["current"]), ActionResult(ok=True))[1])
    a, _, _ = agent([SEND, {**DONE, "evidence": "Message sent"}], UI(approve=True), dev)
    a.on_intent, a.on_checkpoint = store.intent, store.checkpoint
    a.run("send the mail")
    assert seen[0]["doing"]["approved"] == "send" and seen[0]["done"] == []      # a crash right here would know
    assert "doing" not in store.state["current"] and store.state["current"]["done"][0]["approved"] == "send"


def test_after_a_crash_in_the_middle_of_a_send_you_are_warned(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.begin("send the mail", "act", [])
    store.intent(3, "Sending the mail", "send")
    again = TaskStore(tmp_path / "tasks.json")                       # Jester was killed there, and starts again
    rec = again.recover()
    assert "not known whether this worked" in resume_text(rec)
    docs, ui = [], UI(approve=False)
    ui.hud = docs.append
    a, _, _ = agent([SEND], ui, Mail())
    a.earlier = done_steps(rec["task"])
    a.run(resume_text(rec))
    card = next(d for d in docs if d["state"] == "approval")
    assert "Before Jester was cut off, you approved “Sending the mail”, and it may have happened" in card["reply"]


def test_a_failed_intent_is_not_forgotten(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.begin("x y z", "act", [])
    store.intent(1, "Sending", "send")
    store.checkpoint(2, "Scrolling")
    assert [(d["did"], d.get("unsure", False)) for d in store.state["current"]["done"]] == [("Sending", True), ("Scrolling", False)]


# ---------------------------------------------------------------- no answer from the model

def test_a_dropped_connection_is_tried_again_without_doing_anything_twice():
    dev = Mail()
    _, fake, _, res = run([SEND, ProviderError("connection reset"), ProviderError("503", status=503), {**DONE, "evidence": "Message sent"}], dev)
    assert res.success and dev.sent == 1 and len(fake.requests) == 4


@pytest.mark.parametrize("err,calls", [(AuthError("bad key"), 1), (RateLimited("busy", retry_after=600), 1), (ProviderError("down"), 4)])
def test_it_gives_up_when_waiting_cannot_help(err, calls):
    _, fake, _, res = run([err] * 6, Mail())
    assert res.status == "error" and len(fake.requests) == calls and "All models failed" in res.summary


def test_a_send_that_changed_nothing_is_looked_at_again():
    dev = Mail()
    dev.after = ""
    dev.observe = (lambda real: lambda: (lambda o: (o.elements.pop(), o)[1])(real()))(dev.observe)       # the note is not readable
    _, fake, _, res = run([SEND, DONE, DONE], dev)
    assert "nothing on the screen changed" in str(fake.requests[-1].messages) and dev.sent == 1 and res.verified is False


def test_a_click_into_the_field_that_has_the_keyboard_worked():
    dev = Mail()
    click = {"action": "click", "target": {"element": 2}, "reason": "Subject"}
    real = dev.perform
    dev.perform = lambda a, p: ActionResult(ok=True) if a["action"] == "click" else real(a, p)
    _, fake, _, _ = run([{"actions": [click, typing()]}, DONE], dev, task="write the subject invoices for may")
    assert dev.box == "Invoices for May" and len(fake.requests) == 2            # one reply did both: no look in between


def test_done_after_a_step_that_was_never_possible_is_not_believed():
    dev = Mail()
    _, fake, _, res = run([typing(text="x" * 6000), DONE, DONE], dev, task="write the long text into the subject")
    assert dev.box == "" and res.verified is False and "not finished: your last step didn" in str(fake.requests[-1].messages)


def test_a_box_that_was_not_cleared_is_noticed():
    dev = Mail(types=lambda t: "First lin" + t)
    dev.box = "First line"
    _, fake, _, _ = run([typing(clear=True, submit=True), DONE], dev, task="send the mail with the subject invoices for may")
    assert dev.entered == 0 and "First linInvoices for May”, not your text" in str(fake.requests[1].messages)
