"""Local admission hints, using existing role choices. Never starts a model test or a worker."""
from __future__ import annotations

import math
from dataclasses import dataclass

from jester_core.budget import worst_case
from jester_core.config import Config, limit, split_ref

from .orchestrator import comparison, validate
from .research_route import independent, listing_checks
from .research_models import alternatives, select


@dataclass(frozen=True)
class Estimate:
    workers: int
    per_worker: int
    coordinator: int
    planned: bool
    team_cost: float
    single_cost: float
    team_s: float | None
    single_s: float | None
    unknown_price: bool
    selection: str = ""

    @property
    def prefer_single(self) -> bool:
        # A tiny timing difference on an OK probe does not justify changing a route.
        return (self.team_s is not None and self.single_s is not None
                and self.team_s > 1.25 * self.single_s and self.team_cost >= self.single_cost
                and not self.unknown_price)

    def describe(self) -> str:
        workers = ("Up to " if self.planned else "") + str(self.workers)
        calls = self.workers * self.per_worker + self.coordinator
        price = " Unknown prices use your fallback rates." if self.unknown_price else ""
        timing = ("For a time comparison, use Measure speed in Settings → Models for the selected models."
                  if self.team_s is None or self.single_s is None else
                  f"Model time from saved short tests, parallel ≈{self.team_s:.2f} s vs single ≈{self.single_s:.2f} s.")
        choice = " Automatic routing favors one task." if self.prefer_single else ""
        return (f"{workers} readers × {self.per_worker} calls + {self.coordinator} coordinator calls. "
                f"Estimate for {calls} calls ≈${self.team_cost:.6f} vs one worker ≈${self.single_cost:.6f}.{price} "
                f"{timing}{choice} Excludes browsing, retries and queue time. Actual charges vary. "
                "Permissions, hardware and spending checks still apply." + (" " + self.selection if self.selection else ""))


def estimate(cfg: Config, goal: str, *, timing: bool = True) -> Estimate:
    """Count parallel and dependent stages, using the largest possible split when unplanned."""
    planned = False
    calls = 2
    if "|" in goal:
        workers, coordinator = len(validate(goal.split("|"))), 0
    elif pages := comparison(goal):
        workers, coordinator, calls = len(pages), 1, 1
    elif tasks := independent(goal):
        workers, coordinator = len(tasks), 0 if listing_checks(goal) else 1
    else:
        workers, coordinator, planned = 3, 2, True
    saved = None
    selection = ""
    if alternatives(cfg):
        from jester_core import speedtest
        saved = speedtest.saved()
        cfg, selection = select(cfg, saved)
    planner = cfg.roles["planner"][0]
    research = cfg.browser.get("research_model", "").strip() or planner
    merge = cfg.browser.get("coordinator_model", "").strip() or planner
    unknown = tuple(cfg.limits.get("unknown_price_per_m", [5.0, 15.0]))
    prices = {}
    fallback = False
    refs = {planner, research}
    if coordinator:
        refs.add(merge)
    for ref in refs:
        provider, model = split_ref(ref)
        if not model or provider not in cfg.providers:
            raise ValueError("Check role settings")
        price = cfg.model_info(provider, model).price_for()
        fallback |= None in price
        cost = worst_case(800, 200, *price, unknown=unknown)
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("Bad model price")
        prices[ref] = cost
    team_cost = workers * calls * prices[research] + coordinator * prices.get(merge, 0)
    if planned:
        caps = (limit(cfg.limits, key) for key in ("max_cost_usd", "max_daily_usd"))
        if any(cap is not None and team_cost > cap for cap in caps):
            workers = 2
            team_cost = workers * calls * prices[research] + coordinator * prices[merge]
    # An ordinary agent needs to choose pages and report back. Use the same work
    # count for both paths, plus one final response for a multi-source summary.
    serial = workers * calls + 1
    single_cost = serial * prices[planner]
    team_s = single_s = None
    if timing:
        from jester_core import speedtest
        if saved is None:
            saved = speedtest.saved()
        durations = {ref: saved.get(ref, {}).get("s") for ref in refs}
        if all(type(s) in (int, float) and 0 < s <= 600 for s in durations.values()):
            team_s = calls * durations[research] + coordinator * durations.get(merge, 0)
            single_s = serial * durations[planner]
    return Estimate(workers, calls, coordinator, planned, team_cost, single_cost, team_s, single_s, fallback, selection)
