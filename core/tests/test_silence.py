"""A model or a connection that says nothing: Jester must not wait for it for a minute."""
import threading
import time

import pytest

from jester_core import config
from jester_core.providers import base
from jester_core.providers.base import AllProvidersFailed, Message, ProviderError
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Cancelled, Router

MSGS = [Message("user", "hi")]


class Line(FakeProvider):
    """Streams its reply. silent: models that never say anything. stops: models that stop after the first word."""

    def __init__(self, silent=(), stops=(), wait=0.0):
        super().__init__("openrouter", script=None)
        self.silent, self.stops, self.wait, self.free, self.asked, self.fresh = silent, stops, wait, threading.Event(), [], 0

    def stream(self, req):
        self.asked.append(req.model)
        time.sleep(self.wait)
        if req.model in self.silent:
            self.free.wait(20)
        yield "one "
        if req.model in self.stops:
            self.free.wait(20)
        yield "two"
        return base.Response("one two", self.id, req.model)

    def new_connection(self):
        self.fresh += 1


def router(line, *models, silence=0.3, local=False, **over):
    cfg = config.load(overrides={"roles": {"planner": [f"openrouter:{m}" for m in models]}, **over})
    if local:
        cfg.providers["openrouter"]["local"] = True
    r = Router(cfg, providers={"openrouter": line})
    r.silence_s = silence
    r._extra = lambda info, role="planner": {"reasoning": {"effort": "low"}} if info.model.startswith("thinks") else None
    return r


def ask(r):
    t0 = time.monotonic()
    s = r.stream("planner", MSGS)
    return "".join(s), s.info.model, time.monotonic() - t0


def test_a_silent_model_is_left_for_the_next_one_and_asked_last_from_then_on():
    line = Line(silent=("a",))
    r = router(line, "a", "b")
    text, model, took = ask(r)
    assert (text, model) == ("one two", "b") and took < 2 and line.fresh >= 1
    assert ask(r)[1] == "b" and line.asked == ["a", "b", "b"] and r.first_available("planner").model == "b"
    line.free.set()


def test_where_every_reply_is_slow_it_waits_longer():
    line = Line(wait=0.5)                      # as on a slow connection: no model begins within the limit
    r = router(line, "a", "b", silence=0.2)
    assert ask(r)[1] == "b" and line.asked == ["a", "b"]
    r._silent.clear()
    assert ask(r)[1] == "a" and line.asked == ["a", "b", "a"]         # it has seen how long a reply takes here
    r = router(Line(silent=("a", "b"), wait=0.0), "a", "b", "c", "d", silence=0.2)
    assert [r._patience(r.provider("openrouter"), r.cfg.model_info("openrouter", "a"), "planner", None)] == [0.2]
    assert ask(r)[1] == "c" and r._in_vain == 0


def test_the_only_model_gets_longer():
    line = Line(wait=0.5)
    assert ask(router(line, "a"))[1] == "a"
    line = Line(silent=("a",))
    with pytest.raises(AllProvidersFailed, match="no answer"):
        ask(router(line, "a", silence=0.1))
    line.free.set()


def test_a_reply_that_stops_in_the_middle_ends():
    line = Line(stops=("a",))
    r = router(line, "a", "b")
    s = r.stream("planner", MSGS)
    with pytest.raises(ProviderError, match="no answer"):
        list(s)
    line.free.set()


@pytest.mark.parametrize("model,local", [("a", True), ("thinks-a", False)])
def test_your_own_computer_and_a_model_that_thinks_may_take_their_time(model, local):
    assert ask(router(Line(wait=0.6), model, "b", silence=0.1, local=local))[1] == model


def test_after_a_silence_the_next_call_has_a_new_connection():
    before = base._one_client()
    assert base._one_client() is before
    FakeProvider().new_connection()
    assert base._one_client() is not before


def test_the_pause_is_measured_between_the_words_not_over_the_whole_reply():
    class Steady(Line):
        def stream(self, req):
            for w in "abcdef":
                time.sleep(0.1)
                yield w
            return base.Response("abcdef", self.id, req.model)
    assert ask(router(Steady(), "a", "b"))[0] == "abcdef"


# ---------------------------------------------------------------- a second model beside a slow one

def test_a_model_that_is_slow_to_begin_gets_company_and_the_quicker_one_answers():
    line = Line(silent=("a",))
    r = router(line, "a", "b", silence=8)
    r.second_s = 0.2
    text, model, took = ask(r)
    assert (text, model) == ("one two", "b") and 0.2 <= took < 1.5 and line.asked == ["a", "b"]
    assert ask(r)[1] == "b" and line.asked == ["a", "b", "b"]         # "a" is asked last for a while
    line.free.set()


def test_the_first_one_still_answers_if_it_is_quicker_and_then_the_second_comes_later():
    class Slow(Line):
        def stream(self, req):
            self.asked.append(req.model)
            time.sleep(1.0 if req.model == "a" else 3.0)
            yield "x"
            return base.Response("x", self.id, req.model)
    line = Slow()
    r = router(line, "a", "b", silence=8)
    r.second_s = 0.2
    assert ask(r)[1] == "a" and line.asked == ["a", "b"] and "openrouter:a" not in r._silent
    r.second_s = 0.8
    assert ask(r)[1] == "a" and line.asked == ["a", "b", "a"]         # it didn't help the last time: 1.6 s now, with room for a busy Mac


def test_the_beaten_one_is_counted_and_a_limit_stops_only_the_second():
    line = Line(silent=("a",))
    r = router(line, "a", "b", silence=8, limits={"unknown_price_per_m": [1.0, 1.0]})
    r.second_s = 0.1
    ask(r)
    one = r.usage.cost_usd
    line.free.set()
    end = time.monotonic() + 3
    while r.usage.cost_usd <= one and time.monotonic() < end:
        time.sleep(0.02)
    assert r.usage.cost_usd > one and r.budget._held == 0
    line = Line(wait=0.5)
    r = router(line, "a", "b", silence=8, limits={"unknown_price_per_m": [1.0, 1.0], "max_cost_usd": 0.0009})
    r.budget.task_limited, r.second_s = True, 0.1
    assert ask(r)[1] == "a" and line.asked == ["a"]


@pytest.mark.parametrize("model,local", [("a", True), ("thinks-a", False)])
def test_no_company_for_your_own_computer_or_a_model_that_thinks(model, local):
    line = Line(wait=0.5)
    r = router(line, model, "b", local=local)
    r.second_s = 0.1
    assert ask(r)[1] == model and line.asked == [model]


def test_the_setting_turns_the_second_one_off_and_stop_ends_both():
    assert router(Line(), "a", planner={"second_model": False}).second_s is None
    line, stop = Line(silent=("a", "b")), threading.Event()
    r = router(line, "a", "b", silence=8)
    r.second_s = 0.1
    threading.Timer(0.4, stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        r.stream("planner", MSGS, cancel=stop)
    assert time.monotonic() - t0 < 1.5 and line.asked == ["a", "b"]
    line.free.set()
