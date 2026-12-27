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
    with pytest.raises(BudgetExceeded, match="verify spending"):
        lg.spent_today()


@pytest.mark.parametrize("bad", ["[]", "{}", '{"2026-12-20":NaN}', '{"2026-12-20":-1}', '{"bad":0}'])
def test_bad_ledger_blocks_paid_requests_only(tmp_path, bad):
    path = tmp_path / "spend.json"
    path.write_text(bad)
    b = Budget({}, Ledger(path))
    with pytest.raises(BudgetExceeded):
        b.reserve(0.01, 0)
    b.reserve(0, 0).settle(0)
    assert path.read_text() == bad


def test_budget_refuses_before_the_call(tmp_path):
    b = Budget({"max_cost_usd": 0.05, "max_daily_usd": 1.0}, Ledger(tmp_path / "s.json"))
    b.check(0.01, 0.03)                              # fits
    with pytest.raises(BudgetExceeded, match="task"):
        b.check(0.03, 0.03)
    b.task_limited = False                           # the conductor: only the daily cap
    b.check(0.03, 0.03)
    b.ledger.add(0.99)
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


# ---------------------------------------------------------------- set aside before, corrected after

def test_two_requests_at_once_cannot_pass_the_cap_together(tmp_path):
    import threading
    led, got, start = Ledger(tmp_path / "spend.json"), [], threading.Barrier(12)

    def ask():
        b = Budget({"max_cost_usd": 5, "max_daily_usd": 1.0}, led)     # each its own task, one day
        start.wait()
        try:
            got.append(b.reserve(0.3, 0.0))
        except BudgetExceeded:
            pass
    ts = [threading.Thread(target=ask) for _ in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(got) == 3 and led.spent_today() == pytest.approx(0.9)
    [h.settle(0.01) for h in got]
    [h.settle(9.0) for h in got]                                        # only the first word counts
    assert led.spent_today() == pytest.approx(0.03)


def test_two_programs_at_once_cannot_either(tmp_path):
    import subprocess
    import sys
    code = ("import sys\nfrom jester_core.budget import Budget, BudgetExceeded, Ledger\n"
            "b, n = Budget({'max_daily_usd': 1.0, 'max_cost_usd': 99}, Ledger(sys.argv[1])), 0\n"
            "for _ in range(40):\n    try:\n        b.reserve(0.02, 0.0); n += 1\n    except BudgetExceeded:\n        pass\nprint(n)")
    ps = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "spend.json")], stdout=subprocess.PIPE, text=True) for _ in range(4)]
    assert sum(int(p.communicate(timeout=60)[0]) for p in ps) == 50      # 50 x $0.02, not one more or less
    assert Ledger(tmp_path / "spend.json").spent_today() == pytest.approx(1.0)


def test_calls_of_one_task_share_its_cap(tmp_path):
    b = Budget({"max_cost_usd": 0.10}, Ledger(tmp_path / "spend.json"))
    h = b.reserve(0.06, 0.0)
    with pytest.raises(BudgetExceeded, match="this task's"):
        b.reserve(0.06, 0.0)
    h.settle(0.01)
    b.reserve(0.06, 0.01).settle(0)


def test_after_a_kill_the_estimate_stays_counted(tmp_path):
    Budget({"max_daily_usd": 1.0}, Ledger(tmp_path / "s.json")).reserve(0.4, 0.0)      # never settled
    assert Ledger(tmp_path / "s.json").spent_today() == pytest.approx(0.4)


def test_midnight_and_a_full_disk(tmp_path, monkeypatch):
    import datetime
    day = [datetime.date(2026, 12, 31)]
    led = Ledger(tmp_path / "s.json", today=lambda: day[0])
    h = Budget({"max_daily_usd": 1.0}, led).reserve(0.4, 0.0)
    day[0] = datetime.date(2027, 1, 1)
    h.settle(0.1)                                                        # belongs to the day it was asked
    assert led.spent_today() == 0 and led._read()["2026-12-31"] == pytest.approx(0.1)
    from pathlib import Path
    monkeypatch.setattr(Path, "write_text", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(BudgetExceeded, match="save"):
        Budget({}, led).reserve(0.01, 0)
    led.add(0.9)
    assert led.spent_today() == pytest.approx(0.9)
    with pytest.raises(BudgetExceeded):
        Budget({"max_daily_usd": 1.0}, led).reserve(0.2, 0.0)


class _Paid(FakeProvider):
    """A provider that costs $1 per million tokens each way."""


def _paid(tmp_path, **kw):
    cfg = config.load(overrides={"roles": {"planner": ["groq:paid"]}, "limits": {"max_cost_usd": 5, "max_daily_usd": 5}})
    p = _Paid("groq", **kw)
    r = Router(cfg, providers={"groq": p})
    r.budget.ledger = Ledger(tmp_path / "spend.json")
    r._prices = lambda info: (1.0, 1.0)
    return r, p


def _ask(r, **kw):
    from jester_core.providers.base import Message
    return r.complete("planner", [Message("user", "hello " * 100)], **kw)


@pytest.mark.parametrize("err,counted", [
    ("refused", False), ("busy", False), ("key", False), ("timeout", True), ("garbage", True)])
def test_a_failed_call_counts_only_if_it_may_be_billed(tmp_path, err, counted):
    import httpx
    from jester_core.providers.base import AllProvidersFailed, AuthError, ProviderError, RateLimited

    def make():
        e = {"refused": ProviderError("no connection"), "busy": RateLimited("busy"), "key": AuthError("bad"),
             "timeout": ProviderError("timed out"), "garbage": ProviderError("unexpected response shape")}[err]
        e.__cause__ = httpx.ConnectError("refused") if err == "refused" else httpx.ReadTimeout("late") if err == "timeout" else None
        return e
    r, _ = _paid(tmp_path, script=[make()])
    with pytest.raises(AllProvidersFailed):
        _ask(r)
    spent = r.budget.ledger.spent_today()
    assert (spent > 0) == counted and spent == pytest.approx(r.usage.cost_usd) and r.budget._held == pytest.approx(0)


def test_stop_during_a_call_still_counts_it(tmp_path):
    import threading
    import time
    from jester_core.providers.base import Response, Usage
    from jester_core.providers.router import Cancelled
    r, p = _paid(tmp_path)
    go, stop = threading.Event(), threading.Event()
    p.complete = lambda req: (stop.set(), go.wait(5), Response("late", "groq", "paid", Usage(1000, 500)))[2]
    with pytest.raises(Cancelled):
        _ask(r, cancel=stop)
    assert r.budget.ledger.spent_today() > 0                             # set aside while nobody knows
    go.set()
    for _ in range(100):
        if r.usage.calls:
            break
        time.sleep(0.02)
    time.sleep(0.05)
    assert r.budget.ledger.spent_today() == pytest.approx(0.0015) == pytest.approx(r.usage.cost_usd)


def test_a_reply_without_token_counts_is_not_free(tmp_path):
    from jester_core.providers.base import Response, Usage
    r, p = _paid(tmp_path)
    p.complete = lambda req: Response("hi", "groq", "paid", Usage())
    _ask(r)
    assert r.usage.cost_usd > 0 and r.usage.unknown_cost_calls == 1


def test_a_stream_that_breaks_half_way_counts(tmp_path):
    from jester_core.providers.base import Message, ProviderError
    r, p = _paid(tmp_path)

    def broken(req):
        yield "half"
        raise ProviderError("cut")
    p.stream = broken
    s = r.stream("planner", [Message("user", "hello")])
    with pytest.raises(ProviderError):
        list(s)
    assert r.usage.cost_usd == pytest.approx(r.budget.ledger.spent_today()) and r.usage.cost_usd > 0


def test_cached_prompts_have_their_own_price():
    from jester_core.providers.base import Response, Usage
    from jester_core.usage import UsageTracker
    u = UsageTracker()
    assert u.add(Response("", "anthropic", "m", Usage(1_000_000, 0, cache_read=1_000_000)), 3.0, 15.0) == pytest.approx(0.3)
    assert u.add(Response("", "anthropic", "m", Usage(1_000_000, 0, cache_write=1_000_000)), 3.0, 15.0) == pytest.approx(3.75)


def test_speech_counts_what_the_reply_says(tmp_path):
    from jester_core import voice

    class Paid:
        def __init__(self, cost):
            self.cost = cost

        def transcribe(self, pcm16, *, partial=None):
            voice.note_use("stt", "openrouter", "m", {"cost": self.cost} if self.cost is not None else None)
            return voice.Transcript("hello", "test")
    second = b"\0" * 32000
    for cost, counted in ((0.000004, 0.000004), (None, voice.SPEECH_USD_PER_S)):
        led = Ledger(tmp_path / f"{cost}.json")
        voice.BudgetedTranscriber(Paid(cost), Budget({}, led, task_limited=False)).transcribe(second)
        assert led.spent_today() == pytest.approx(counted)
