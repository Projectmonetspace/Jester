"""Spending limits are checked before a call is sent, cover fallbacks and unknown prices, and hold across days."""
import datetime as dt

import pytest

from jester_core import budget, config
from jester_core.budget import Budget, BudgetExceeded, Ledger
from jester_core.providers.base import Message, ProviderError, Usage
from jester_core.providers.fake import FakeProvider  # noqa: F401
from jester_core.providers.router import Router


def test_ledger_keeps_days_apart_and_survives_a_broken_file(tmp_path):
    day = [dt.date(2026, 12, 20)]
    lg = Ledger(tmp_path / "spend.json", today=lambda: day[0])
    lg.add(0.25)
    lg.add(0.5)
    assert lg.spent_today() == pytest.approx(0.75)
    day[0] = dt.date(2026, 12, 21)
    assert lg.spent_today() == 0
    lg.add(0.1)
    assert Ledger(tmp_path / "spend.json", today=lambda: day[0]).spent_today() == pytest.approx(0.1)
    (tmp_path / "spend.json").write_text("not json")
    assert lg.spent_today() == 0


def test_budget_refuses_before_the_call(tmp_path):
    b = Budget({"max_cost_usd": 0.05, "max_daily_usd": 1.0}, Ledger(tmp_path / "s.json"))
    b.check(0.01, 0.03)                              # fits
    with pytest.raises(BudgetExceeded, match="task"):
        b.check(0.03, 0.03)
    b.task_limited = False                           # the conductor: only the daily cap
    b.check(0.03, 0.03)
    b.record(0.99)
    with pytest.raises(BudgetExceeded, match="today"):
        b.check(0.02, 0.0)
    b.check(0.0, 0.0)                                # free calls always pass


class _Priced(FakeProvider):
    """A paid model whose provider never reports the cost."""
    def _complete(self, req):
        r = super()._complete(req)
        r.usage = Usage(tokens_in=1000, tokens_out=100, cost_usd=None)
        return r

    @property
    def calls(self):
        return len(self.requests)


def _router(tmp_path, limits, providers, roles):
    cfg = config.load(tmp_path / "none.toml", overrides={"limits": limits, "roles": roles})
    for pid in providers:
        cfg.providers[pid] = {"kind": "fake"}
    r = Router(cfg, providers=providers)
    r.budget.ledger = Ledger(tmp_path / "spend.json")
    r.budget.task_limited = True
    return r


def test_unknown_price_counts_as_the_worst_case_and_stops_the_next_call(tmp_path):
    p = _Priced("paid", script=["ok"] * 5)
    r = _router(tmp_path, {"max_cost_usd": 0.01, "unknown_price_per_m": [5.0, 15.0]}, {"paid": p},
                {"planner": ["paid:mystery-model"]})
    msgs = [Message("user", "x" * 3500)]          # ~1000 tokens: worst case 1000*5 + 600*15 per 1M = $0.014
    with pytest.raises(BudgetExceeded):
        r.complete("planner", msgs)
    assert p.calls == 0                            # refused before anything was sent
    r.budget.task_cap = 0.05
    r.complete("planner", msgs)
    assert r.usage.cost_usd == pytest.approx(0.014, rel=0.01) and r.usage.estimated_usd > 0
    assert r.budget.ledger.spent_today() == pytest.approx(r.usage.cost_usd)
    r.complete("planner", msgs)
    r.complete("planner", msgs)
    with pytest.raises(BudgetExceeded):            # 3 x 0.014 spent: a fourth could pass $0.05
        r.complete("planner", msgs)
    assert p.calls == 3


def test_free_and_fake_models_are_never_blocked(tmp_path):
    p = _Priced("fake", script=["ok"])
    r = _router(tmp_path, {"max_cost_usd": 0.0001, "max_daily_usd": 0.0001}, {"fake": p}, {"planner": ["fake:m"]})
    r.complete("planner", [Message("user", "y" * 100000)])
    assert p.calls == 1


def test_budget_exceeded_is_not_a_reason_to_try_the_next_model(tmp_path):
    a, b = _Priced("pa", script=["a"]), _Priced("pb", script=["b"])
    r = _router(tmp_path, {"max_cost_usd": 0.001}, {"pa": a, "pb": b}, {"planner": ["pa:m1", "pb:m2"]})
    with pytest.raises(BudgetExceeded):
        r.complete("planner", [Message("user", "z" * 7000)])
    assert a.calls == b.calls == 0
    assert isinstance(BudgetExceeded("x"), ProviderError)


def test_shared_ledger_is_one_per_file(tmp_path):
    assert budget.ledger(tmp_path / "a.json") is budget.ledger(tmp_path / "a.json")


def test_a_reply_cut_off_by_stop_counts_as_the_worst_case(tmp_path):
    p = _Priced("paid", script=["ok"])
    r = _router(tmp_path, {"max_cost_usd": 1.0}, {"paid": p}, {"planner": ["paid:m"]})
    info = r.cfg.model_info("paid", "m")
    info.price_in = info.price_out = 1.0   # a known price, but the size of a cut-off reply is not known
    from jester_core.providers.base import Response
    assert r._cost(Response("", "paid", "m"), info, 0.02, cut=True) == pytest.approx(0.02)
    assert r.usage.estimated_usd == pytest.approx(0.02)
