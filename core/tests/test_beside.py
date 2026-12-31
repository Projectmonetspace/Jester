"""The clicker and the planner asked at the same moment: a sure click that comes first is taken, else the planner's answer is already
on its way. One after the other, two of three clicker questions only made you wait for the planner's (measured 24 December 2026)."""

import json
import threading
import time

import pytest

from jester_core import config
from jester_core.loop import Agent
from jester_core.providers.base import Decision, Provider, ProviderError, Response, Usage
from jester_core.providers.router import Router
from jester_core.sim import SimDevice

from test_chooser import DONE, OPEN_MAIL, pick
from test_loop import UI


class Line(Provider):
    """Models with a time of their own: `picks` and `script` are (seconds, answer)."""

    def __init__(self, script, picks):
        super().__init__("openrouter")
        self.script, self.picks = list(script), list(picks)
        self.asked, self.finished, self.prompts = [], 0, []
        self.t0 = time.monotonic()
        self.lock = threading.Lock()

    def note(self, what):
        with self.lock:
            self.asked.append((what, time.monotonic() - self.t0))

    def _complete(self, req):
        raise AssertionError("streams only")

    def stream(self, req):
        self.note("planner")
        self.prompts.append("\n".join(m.text for m in req.messages))
        wait, say = self.script.pop(0)
        time.sleep(wait)
        yield json.dumps(say)
        self.finished += 1
        return Response(json.dumps(say), self.id, req.model, Usage(100, 10, cost_usd=0.001))

    def decide(self, model, state, questions, timeout_s=None):
        self.note("clicker")
        wait, say = self.picks.pop(0)
        time.sleep(wait)
        if isinstance(say, Exception):
            raise say
        return Decision(say, self.id, model, Usage(100, 0, cost_usd=0.0001))


def agent(script, picks, start="home", **planner):
    cfg = config.load(overrides={"roles": {"planner": ["openrouter:deepseek/deepseek-v4.1-flash-1214"], "chooser": ["openrouter:liquid/d1.3"],
                                           "chooser_vision": []}, "planner": planner, "log": {"enabled": False}})
    line = Line(script, picks)
    dev = SimDevice(start=start)
    router = Router(cfg, providers={"openrouter": line})
    return Agent(cfg, dev, UI(approve=True), router, settle_s=0), line, dev, router


COMPOSE = {"action": "click", "target": {"element": 1}, "reason": "Compose"}


def at(line, what):
    return [t for w, t in line.asked if w == what]


def test_both_are_asked_at_once_and_a_sure_click_wins():
    a, line, dev, router = agent([(0, OPEN_MAIL), (1.0, COMPOSE), (0, DONE)], [(0.3, pick("e1")), (0.1, pick("other"))])
    r = a.run("write a mail")
    assert r.success and r.chooser_steps == 1 and dev.current == "compose"
    assert abs(at(line, "clicker")[0] - at(line, "planner")[1]) < 0.3   # before either had answered
    assert at(line, "planner")[2] - at(line, "planner")[1] < 0.9        # nobody waited for the planner's own answer
    time.sleep(1.1)
    assert line.finished == 3                                           # it was let finish, so what it cost is known
    assert router.usage.cost_usd == pytest.approx(0.0032) and router.usage.estimated_usd == 0


def test_where_the_clicker_passes_nothing_was_lost():
    a, line, dev, _ = agent([(0, OPEN_MAIL), (0.8, COMPOSE), (0, DONE)], [(0.7, pick("other")), (0.7, pick("other"))])
    t0 = time.monotonic()
    r = a.run("write a mail")
    assert r.success and r.chooser_steps == 0 and dev.current == "compose"
    assert time.monotonic() - t0 < 1.9                                  # one after the other: 0.7 + 0.8 + 0.7


def test_a_planner_that_begins_first_goes_on():
    a, line, dev, _ = agent([(0, OPEN_MAIL), (0.05, COMPOSE), (0, DONE)], [(0.4, pick("e2")), (0.4, pick("other"))])
    r = a.run("write a mail")
    assert r.success and r.chooser_steps == 0 and dev.current == "compose"


def test_a_clicker_that_fails_costs_nothing():
    a, line, dev, _ = agent([(0, OPEN_MAIL), (0.2, COMPOSE), (0, DONE)], [(0, ProviderError("down", "openrouter")), (0, pick("other"))])
    assert a.run("write a mail").success and dev.current == "compose"


def test_when_the_screen_says_the_last_step_failed_the_planner_is_asked_again_and_told():
    a, line, dev, _ = agent([(0, OPEN_MAIL), (0.6, COMPOSE), (0, DONE)], [(0.1, pick("e1", worked=0.1))])
    assert a.run("write a mail").success
    assert "did not work" not in line.prompts[1] and "the screen suggests this did not work" in line.prompts[2]


def test_a_risky_pick_still_goes_to_the_planner():
    a, line, dev, _ = agent([(0, {"action": "click", "target": {"element": 1}, "reason": "Open Mail"}), (0.3, DONE)], [(0, pick("e1"))])
    before = a.gate.evaluate
    a.gate.evaluate = lambda act, obs, *k, **kw: (setattr(d := before(act, obs, *k, **kw), "decision", "ask"), d)[1] if act.get("reason") == "Click Compose" else before(act, obs, *k, **kw)
    r = a.run("write a mail")
    assert r.success and r.chooser_steps == 0


@pytest.mark.parametrize("why", ["setting", "free"])
def test_one_after_the_other_when_you_say_so_or_the_planner_is_free(why):
    a, line, dev, router = agent([(0, OPEN_MAIL), (0, DONE)], [(0.2, pick("e1")), (0, pick("other"))], **({"side_by_side": False} if why == "setting" else {}))
    if why == "free":                              # a free tier counts its requests: none is spent in vain
        router._prices = lambda info: (0.0, 0.0)
    a.run("write a mail")
    assert [w for w, _ in line.asked][:4] == ["planner", "clicker", "clicker", "planner"]
