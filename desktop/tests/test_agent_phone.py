"""A connected program sees and uses the paired phone. The phone here is a protocol peer that answers as Hands.kt does."""
import base64

import pytest

from jester_desktop.app import ensure_qapp
from test_agent_link import linked, session, until
from test_background import rig  # noqa: F401
from test_together import pair  # noqa: F401

BUTTON = {"id": 1, "role": "button", "bounds": [10, 20, 200, 100], "name": "Send", "clickable": True, "enabled": True}
FIELD = {"id": 2, "role": "text_field", "bounds": [10, 200, 400, 100], "name": "Message", "editable": True, "value": "card 4111 1111 1111 1111"}
SCREEN = {"view": "p1", "app": "Messages", "package": "com.example.sms", "window": "Sam", "width": 1080, "height": 2400, "pictures": True, "elements": [BUTTON, FIELD]}


@pytest.fixture
def s(pair):
    app = ensure_qapp()
    link = linked(pair)
    link.choose(link.p, phone=pair.t.peers.pick(), share="demand")
    yield session(link)
    link.close()
    app.processEvents()


def look(s, **args):
    return s.call("jester_phone_observe", args)


def now(s, ticket):
    until(lambda: s.tickets[ticket["task_id"]].over)
    return s.call("jester_status", {"task_id": ticket["task_id"]})


def allow(pair, left=900):
    req = pair.phone.get("hands_request")
    pair.phone.say(dict(t="hands_state", id=req["id"], state="pending"))
    pair.phone.say(dict(t="hands_state", id=req["id"], state="on", left_s=left))
    return req


def did(pair, **more):
    ask = pair.phone.get("hands_do")
    pair.phone.say({"t": "hands_did", "id": ask["id"], "n": ask["n"], "done": len(ask.get("steps") or ()), "why": "", "changed": True, "screen": SCREEN, **more})
    return ask


def test_you_allow_it_on_the_phone_once_and_no_model_is_asked(pair, s):
    got = look(s)
    until(lambda: s.call("jester_status", {"task_id": got["task_id"]}).get("stage") == "awaiting_phone_approval")
    assert allow(pair)["who"] == s.program.name and not s.host.box
    did(pair)
    first = now(s, got)
    assert first["state"] == "done" and first["app"] == "Messages" and first["view"] == "p1"
    assert first["controls"][0] == "[1] button “Send”" and "4111" not in str(first)          # cleaned here as well
    act = s.call("jester_phone_act", {"steps": [{"do": "type", "element": 2, "text": "Hi"}, {"do": "tap", "element": 1}], "observe": "elements"})
    ask = did(pair, screen={**SCREEN, "view": "p2"})                                           # no second question
    assert ask["steps"] == [{"action": "type", "text": "Hi", "target": {"element": 2}}, {"action": "tap", "target": {"element": 1}}] and ask["view"] == "p1"
    end = now(s, act)
    assert end["state"] == "done" and end["summary"] == "2 steps done" and end["changed"] and end["view"] == "p2"
    assert not pair.seen and pair.router.usage.calls == 0


def test_a_picture_goes_back_and_its_places_are_the_phones(pair, s):
    got = look(s, detail="image")
    allow(pair)
    ask = did(pair, screen={**SCREEN, "picture": {"mime": "image/jpeg", "data": base64.b64encode(b"jpeg").decode(), "width": 540, "height": 1200}})
    assert ask["detail"] == "image" and "own" not in ask
    until(lambda: s.tickets[got["task_id"]].over)
    assert s.tickets[got["task_id"]].image == ("image/jpeg", b"jpeg")
    act = s.call("jester_phone_act", {"steps": [{"do": "tap", "x": 270, "y": 300}]})
    assert did(pair)["steps"] == [{"action": "tap", "target": {"x": 0.5, "y": 0.25}}]
    assert now(s, act)["state"] == "done"


@pytest.mark.parametrize("state,word", [("denied", "didn't allow"), ("unavailable", "can't now"), ("expired", "within a minute")])
def test_no_on_the_phone_is_said(pair, s, state, word):
    got = look(s)
    req = pair.phone.get("hands_request")
    pair.phone.say(dict(t="hands_state", id=req["id"], state=state))
    end = now(s, got)
    assert end["state"] == "unavailable" and word in end["reason"]
    look(s)
    assert pair.phone.get("hands_request")["id"] != req["id"]              # asked again only because the program asked again


def test_what_wasnt_done_is_said_and_stop_on_the_phone_ends_it(pair, s):
    got = look(s)
    req = allow(pair)
    did(pair)
    now(s, got)
    act = s.call("jester_phone_act", {"steps": [{"do": "tap", "element": 1}, {"do": "back"}]})
    did(pair, done=0, why="the user said no to it on the phone", changed=False)
    end = now(s, act)
    assert end["state"] == "failed" and "0 of 2" in end["summary"] and "said no" in end["summary"]
    pair.phone.say(dict(t="hands_state", id=req["id"], state="off"))
    until(lambda: not s.host.phones.allowed(s.program.id, s.program.phone))
    look(s)
    assert pair.phone.get("hands_request")["id"] != req["id"]


def test_it_ends_with_the_programs_access_or_when_you_choose_no_phone(pair, s):
    for end in (lambda: s.host.take(s.program), lambda: s.host.choose(s.program, phone="")):
        s.host.choose(s.program, phone=pair.t.peers.pick())
        s.host.give(s.program)
        got = look(s)
        req = allow(pair)
        did(pair)
        until(lambda: s.tickets[got["task_id"]].over)
        end()
        assert pair.phone.get("hands_stop")["id"] == req["id"] and not s.host.phones.allowed(s.program.id, pair.t.peers.pick())


def test_a_step_that_makes_no_sense_isnt_sent(pair, s):
    for steps in ([], [{"do": "tap"}], [{"do": "shell"}], [{"do": "tap", "element": 9}], [{"do": "swipe"}], [{"do": "type", "text": "a\x00b"}], [{"do": "back"}] * 11):
        with pytest.raises(ValueError):                 # what the program hears as the call's error
            s.call("jester_phone_act", {"steps": steps})
    assert not any(m["t"].startswith("hands") for m in list(pair.phone.inbox.queue))
