"""Before a limit cuts a task off, the model hears of it and can finish cleanly."""
import pytest

from jester_core.safety.limits import Limits
from jester_core.sim import SimDevice
from jester_core.usage import UsageTracker
from test_loop import UI, agent


@pytest.mark.parametrize("steps,usd,minutes,turns,says", [
    (33, 0, 0, 33, ""), (34, 0, 0, 34, "steps (6 of 40 left)"), (39, 0, 0, 9, "steps (1 of 40 left)"),
    (5, 0.02, 0, 5, ""), (5, 0.043, 0, 50, "money"), (2, 0.034, 0, 2, "money"),     # 0.017 a turn: one more, not two
    (5, 0, 12.7, 5, ""), (5, 0, 12.8, 5, "time (about 2 min left)"), (5, 0, 14.9, 5, "time (about 1 min left)")])
def test_what_is_almost_used_up(steps, usd, minutes, turns, says):
    now = [0.0]
    limits = Limits(clock=lambda: now[0])
    now[0] = minutes * 60
    assert limits.nearly(steps, UsageTracker(cost_usd=usd), turns) == says


def test_no_limit_no_warning():
    assert Limits(max_cost_usd=None).nearly(1, UsageTracker(cost_usd=9.0), 1) == "" and Limits(max_steps=1).nearly(0, UsageTracker(), 0) == ""


def test_the_model_is_told_before_it_is_cut_off():
    wait = {"action": "wait", "ms": 1}
    a, fake, _ = agent([wait] * 2 + [{"action": "done", "summary": "Half of it is done; the rest is left", "success": False}],
                       UI(), SimDevice(), limits={"max_steps": 3})
    res = a.run("tidy up the drafts one by one")
    asked = [r.messages[-1].text for r in fake.requests]
    assert res.status == "failed" and ["Almost out of" in t for t in asked] == [False] * 2 + [True]
    assert "steps (1 of 3 left)" in asked[2] and "what is left" in asked[2]
