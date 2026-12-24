import time
from types import SimpleNamespace

import pytest
from jester_core import conductor, fastpath, spec
from jester_core.conductor import Route, fallback, parse, quick, route


@pytest.mark.parametrize("msg,intent", [
    ("stop", "stop"), ("Stop!", "stop"), ("don't do that", "stop"), ("never mind", "stop"), ("ruko", "stop"),
    ("mat karo", "stop"), ("no", "stop"),
    ("stop everything", "clear"), ("cancel all tasks", "clear"), ("clear the queue", "clear"),
    ("then email it to Sam", "queue"), ("after that open Spotify", "queue"), ("phir music chalao", "queue"),
    ("no, open Spotify instead", "replace"),
])
def test_clear_words_are_decided_locally(msg, intent):
    r = quick(msg, True, [])
    assert r is not None and r.intent == intent and r.source == "rule"


def test_queue_words_are_trimmed_from_the_task():
    assert quick("then email it to Sam", True, []).text == "email it to Sam"
    assert quick("no, open Spotify instead", True, []).text == "open Spotify"


@pytest.mark.parametrize("c", spec.load_json("fixtures/conductor.json")["cases"], ids=lambda c: c["message"])
def test_the_same_on_the_computer_and_the_phone(c):
    r = quick(c["message"], True, c.get("queued", []), "desktop", c.get("current", "Write the report"))
    assert (r and r.intent) == c["intent"]
    if "text" in c:
        assert r.text == c["text"]
    if "fallback" in c:
        assert fallback(c["message"]).intent == c["fallback"]


def test_your_next_task_does_not_wait_for_a_model():
    r = _Router('{"intent": "steer"}')
    assert route("open YouTube", "write the report", [], r).intent == "queue" and r.calls == []


def test_nothing_running_means_start_or_wait_your_turn():
    assert quick("open my calendar", False, []) is None
    assert quick("open my calendar", False, ["earlier task"]).intent == "queue"
    assert route("open my calendar", "", [], running=False).intent == "queue"


def test_fallback_without_a_model():
    assert fallback("use the cheaper one").intent == "steer"
    assert fallback("the blue one").intent == "steer"
    assert fallback("open my calendar and add lunch tomorrow").intent == "queue"


def test_parse_model_reply():
    assert parse('{"intent": "steer", "text": "cheaper"}', "x", 0) == Route("steer", "cheaper", None, "model")
    assert parse('ok {"intent":"queue"} done', "play music", 0).text == "play music"
    assert parse('{"intent": "cancel", "index": 2}', "skip it", 3).index == 1
    assert parse('{"intent": "cancel_queued", "index": 9}', "skip it", 2).index == 1  # out of range: the last one
    assert parse('{"intent": "cancel"}', "skip it", 0).intent == "steer"              # nothing queued
    with pytest.raises(ValueError):
        parse('{"intent": "dance"}', "x", 0)
    with pytest.raises(ValueError):
        parse("no json", "x", 0)


class _Router:
    def __init__(self, text=None, fail=False):
        self.text, self.fail, self.calls = text, fail, []

    def complete(self, role, messages, **kw):
        self.calls.append((role, messages, kw))
        if self.fail:
            raise RuntimeError("offline")
        return SimpleNamespace(response=SimpleNamespace(text=self.text))


def test_model_sees_the_current_task_and_the_queue():
    r = _Router('{"intent": "queue", "text": "add up the totals"}')
    out = route("the totals need adding up", "write the report", ["email Sam"], r)
    assert out == Route("queue", "add up the totals", None, "model")
    role, msgs, kw = r.calls[0]
    assert role == "planner" and kw["json_mode"] and kw["max_tokens"] <= 150
    assert not any(m.images for m in msgs)                      # text only: cheap
    assert "write the report" in msgs[1].text and "Queued 1: email Sam" in msgs[1].text


def test_model_failure_falls_back_and_clear_words_skip_the_model():
    assert route("the blue one", "t", [], _Router(fail=True)).intent == "steer"
    r = _Router('{"intent": "steer"}')
    assert route("stop", "t", [], r).intent == "stop" and r.calls == []


def test_intents_are_the_documented_ones():
    assert set(conductor.INTENTS) == {"steer", "queue", "replace", "stop", "cancel", "clear"}


def test_a_plain_order_is_never_kept_waiting_for_a_model():
    for c in spec.load_json("fixtures/fastpath.json")["busy"]:
        assert fastpath.while_busy(c["command"], c["platform"]) == c["means"], c
    r = _Router('{"intent": "queue"}')
    assert route("go to home screen", "t", [], r, platform="android") == Route("replace", "go to home screen")
    assert route("go back", "t", [], r).intent == "steer" and r.calls == []


def test_a_model_that_does_not_answer_is_not_waited_for(monkeypatch):
    from jester_core.providers.router import Cancelled

    class Silent(_Router):
        def complete(self, role, messages, cancel=None, **kw):
            while not cancel.is_set():
                time.sleep(0.02)
            raise Cancelled()
    monkeypatch.setattr(conductor.classify, "__kwdefaults__", {"timeout_s": 0.1})
    assert route("the blue one", "t", [], Silent()).intent == "steer"
