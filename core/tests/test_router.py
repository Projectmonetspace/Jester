import threading
import time

import pytest

from jester_core import config
from jester_core.providers.base import AuthError, Image, Message, ProviderError, RateLimited
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import AllProvidersFailed, Cancelled, Router

MSGS = [Message("system", "s"), Message("user", "u", [Image("AAAA", "image/jpeg", 4, 4)])]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(chain, providers, extra=None, clock=None):
    over = {"roles": {"actor": chain}, "safety": {"other_company": "always"},
            "providers": {"a": {"kind": "fake", "models": [{"id": "m", "vision": True, "price_in": 1.0, "price_out": 2.0}]},
                          "b": {"kind": "fake", "models": [{"id": "m", "vision": False}]},
                          **(extra or {})}}
    cfg = config.load(overrides=over)
    return Router(cfg, providers=providers, clock=clock or Clock())


def test_falls_back_on_rate_limit_and_cools_down():
    clock = Clock()
    a = FakeProvider("a", script=[RateLimited("429", "a", retry_after=12), '{"action":"done"}'])
    b = FakeProvider("b", script=["from b", "from b again"])
    r = make(["a:m", "b:m"], {"a": a, "b": b}, clock=clock)
    first = r.complete("actor", MSGS)
    assert first.response.text == "from b"
    assert [x.outcome.split(";")[0] for x in first.attempts] == ["rate limited", "ok"]
    second = r.complete("actor", MSGS)  # a still cooling down
    assert second.response.text == "from b again" and "cooling down" in second.attempts[0].outcome
    clock.t += 13
    third = r.complete("actor", MSGS)
    assert third.info.provider == "a"


def test_images_stripped_for_text_only_model():
    b = FakeProvider("b", script=["ok"])
    r = make(["b:m"], {"b": b})
    res = r.complete("actor", MSGS)
    assert not res.sent_images
    assert all(not m.images for m in b.requests[0].messages)


def test_missing_key_is_skipped_instantly():
    b = FakeProvider("b", script=["ok"])
    r = make(["groq:some-model", "b:m"], {"b": b})
    res = r.complete("actor", MSGS)
    assert res.info.provider == "b"
    assert "no key" in res.attempts[0].outcome and "GROQ_API_KEY" in res.attempts[0].outcome


def test_auth_failure_disables_provider():
    a = FakeProvider("a", script=[AuthError("bad key", "a")])
    b = FakeProvider("b", script=["1", "2"])
    r = make(["a:m", "b:m"], {"a": a, "b": b})
    r.complete("actor", MSGS)
    res = r.complete("actor", MSGS)
    assert res.attempts[0].outcome.startswith("skipped")
    assert len(a.requests) == 1


def test_all_failed_reports_each_attempt():
    a = FakeProvider("a", script=[ProviderError("a: server error (500)", "a")])
    r = make(["a:m"], {"a": a})
    with pytest.raises(AllProvidersFailed) as e:
        r.complete("actor", MSGS)
    assert "a:m" in str(e.value) and "500" in str(e.value)


def test_cost_from_catalogue_prices_when_provider_reports_none():
    class NoCost(FakeProvider):
        def _complete(self, req):
            resp = super()._complete(req)
            resp.usage.cost_usd = None
            return resp
    a = NoCost("a", script=["x" * 400])
    r = make(["a:m"], {"a": a})
    res = r.complete("actor", MSGS)
    u = res.response.usage
    assert res.cost_usd == pytest.approx((u.tokens_in * 1.0 + u.tokens_out * 2.0) / 1e6)
    assert r.usage.cost_usd == pytest.approx(res.cost_usd)


def test_unknown_price_counts_the_worst_case_estimate():
    class NoCost(FakeProvider):
        def _complete(self, req):
            resp = super()._complete(req)
            resp.usage.cost_usd = None
            return resp
    b = NoCost("b", script=["ok"])
    r = make(["b:m"], {"b": b})
    res = r.complete("actor", MSGS)
    assert res.cost_usd and res.cost_usd > 0        # never $0: the pre-call worst case is what gets counted
    assert r.usage.unknown_cost_calls == 1 and r.usage.estimated_usd == pytest.approx(res.cost_usd)
    assert "unknown price" in r.usage.summary()


def test_cancel_interrupts_slow_call():
    def slow(req):
        time.sleep(2)
        return "late"
    a = FakeProvider("a", responder=slow)
    r = make(["a:m"], {"a": a})
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        r.complete("actor", MSGS, cancel=cancel)
    assert time.monotonic() - t0 < 1.0
    r.close()


def test_json_mode_only_when_model_supports_it():
    a = FakeProvider("a", script=["{}", "{}"])
    r = make(["a:m"], {"a": a})
    r.complete("actor", MSGS, json_mode=True)
    assert a.requests[0].json_mode is False  # catalogue entry has no json_mode
