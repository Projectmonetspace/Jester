"""Before another company gets your task, you are asked. The cases both cores share: spec/fixtures/other_company.json."""
import json
import threading
from pathlib import Path

import pytest

from jester_core import config
from jester_core.datatypes import Element, Observation
from jester_core.loop import Agent, NullInteraction
from jester_core.providers.base import Message, ProviderError
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import AllProvidersFailed, Router

CASES = json.loads((Path(__file__).parents[2] / "spec/fixtures/other_company.json").read_text(encoding="utf-8"))["cases"]
PROVIDERS = {p: {"kind": "fake", "models": [{"id": m, "vision": True, "coords": "norm1000"} for m in "ab"]} for p in ("one", "two", "ollama")}


def _router(chain, fails, rule="ask", roles=("planner",)):
    cfg = config.load(overrides={"roles": {r: chain for r in roles}, "providers": PROVIDERS, "safety": {"other_company": rule}})
    sent = []

    def reply(pid):
        def answer(req):
            sent.append(f"{pid}:{req.model}")
            if f"{pid}:{req.model}" in fails:
                raise ProviderError(f"{pid}: server error (500)", pid, 500)
            return "fine"
        return answer
    return Router(cfg, providers={p: FakeProvider(p, responder=reply(p)) for p in PROVIDERS}), sent


@pytest.mark.parametrize("how", ["complete", "stream"])
@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_shared_cases(case, how):
    r, sent = _router(case["chain"], case["fails"], case["rule"])
    questions = []
    if case["answer"] is not None:
        r.may_leave = lambda a, b: questions.append([a, b]) or case["answer"]
    ok = True
    try:
        got = r.complete("planner", [Message("user", "hi")]) if how == "complete" else "".join(r.stream("planner", [Message("user", "hi")]))
        assert got
    except AllProvidersFailed as e:
        ok = False
        assert "another company" in str(e)
    assert (sent, questions, ok) == (case["sent"], case["questions"], case["ok"])


def test_one_answer_holds_for_the_task_and_its_helpers():
    r, sent = _router(["one:a", "two:a"], ["one:a"])
    asked = []
    r.may_leave = lambda a, b: asked.append((a, b)) or True
    r.complete("planner", [Message("user", "hi")])
    helper = r.fork(r.cfg)
    helper.complete("planner", [Message("user", "hi")])
    r.complete("planner", [Message("user", "hi")])
    assert asked == [("one", "two")] and sent.count("two:a") == 3


def test_two_helpers_ask_you_once():
    r, sent = _router(["one:a", "two:a"], ["one:a"])
    asked, waiting = [], threading.Event()

    def ask(a, b):
        asked.append((a, b))
        waiting.wait(5)
        return True
    r.may_leave = ask
    both = [threading.Thread(target=lambda h=r.fork(r.cfg): h.complete("planner", [Message("user", "hi")])) for _ in range(2)]
    for t in both:
        t.start()
    while not asked:
        pass
    waiting.set()
    for t in both:
        t.join(5)
    assert asked == [("one", "two")] and sent.count("two:a") == 2


def test_a_slow_model_is_not_raced_against_another_company_you_didnt_allow():
    r, sent = _router(["one:a", "two:a"], [])
    r.second_s, slow = 0.05, threading.Event()
    first = r._providers["one"].responder
    r._providers["one"].responder = lambda req: slow.wait(0.6) or first(req)
    r.may_leave = lambda a, b: pytest.fail("nobody is asked while the first one still works on it")
    assert "".join(r.stream("planner", [Message("user", "hi")])) == "fine" and sent == ["one:a"]


def test_a_click_is_never_worth_a_question():
    r, sent = _router(["one:a", "two:a"], ["one:a"], roles=("planner", "chooser"))
    r.may_leave = lambda a, b: pytest.fail("asked")
    with pytest.raises(AllProvidersFailed):
        r.decide("chooser", "state", {"next": {"type": "choice", "instructions": "Which one?", "criteria": {"1": "OK", "other": "none of these"}}})
    assert sent == ["one:a"]


class You(NullInteraction):
    def __init__(self, yes):
        super().__init__()
        self.yes, self.cards = yes, []

    def approve(self, prompt, category, timeout_s, control):
        self.cards.append((prompt, category, timeout_s))
        return self.yes


class Screen:
    platform = "desktop"

    def observe(self):
        from PIL import Image
        return Observation("desktop", 100, 100, [Element(1, "button", (0, 0, 9, 9), name="OK", clickable=True)], image=Image.new("RGB", (100, 100)))

    def perform(self, action, points):
        raise AssertionError("nothing to do here")


@pytest.mark.parametrize("yes", [True, False])
def test_the_card_says_who_gets_what_and_only_your_click_sends_it(yes):
    done = json.dumps({"action": "done", "summary": "ok", "success": True})
    cfg = config.load(overrides={"roles": {"planner": ["one:a", "two:a"], "chooser": []}, "providers": PROVIDERS, "log": {"enabled": False}})
    one = FakeProvider("one", responder=lambda req: (_ for _ in ()).throw(ProviderError("one: refused (403)", "one", 403)))
    two = FakeProvider("two", responder=lambda req: done)
    you = You(yes)
    a = Agent(cfg, Screen(), you, Router(cfg, providers={"one": one, "two": two, "ollama": FakeProvider("ollama")}), settle_s=0)
    a.model_waits = ()
    got = a.run("look at this")
    assert len(you.cards) == 1
    prompt, category, wait = you.cards[0]
    assert "One can't do this right now" in prompt and "to Two?" in prompt and "on the screen" in prompt and "picture" in prompt
    assert category == "other_company" and wait >= 20
    assert got.success is yes and bool(two.requests) is yes


@pytest.mark.parametrize("yes", [True, False])
def test_finding_a_spot_asks_too(yes):
    cfg = config.load(overrides={"roles": {"planner": ["one:a"], "grounder": ["one:a", "two:a"]}, "providers": PROVIDERS, "log": {"enabled": False}})
    one = FakeProvider("one", responder=lambda req: (_ for _ in ()).throw(ProviderError("one: server error (500)", "one", 500)))
    two = FakeProvider("two", responder=lambda req: '{"x": 500, "y": 500}')
    you = You(yes)
    a = Agent(cfg, Screen(), you, Router(cfg, providers={"one": one, "two": two, "ollama": FakeProvider("ollama")}), settle_s=0)
    from types import SimpleNamespace
    st = SimpleNamespace(grounded=set(), logger=SimpleNamespace(write=lambda *a, **k: None), step=1)
    a._log_model = lambda *args: None
    obs = Screen().observe()
    if yes:
        assert a._ground(st, "the big button", obs) == {"x": 0.5, "y": 0.5}
    else:
        with pytest.raises(LookupError, match="another company"):
            a._ground(st, "the big button", obs)
    assert len(you.cards) == 1 and bool(two.requests) is yes
