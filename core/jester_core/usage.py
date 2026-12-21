"""Token and cost accounting per task."""

from __future__ import annotations

from dataclasses import dataclass, field

from .providers.base import Response


@dataclass
class UsageTracker:
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    unknown_cost_calls: int = 0
    estimated_usd: float = 0.0   # part of cost_usd that is a worst-case estimate (calls with no known price)
    calls: int = 0
    by_model: dict[str, dict[str, float]] = field(default_factory=dict)

    def add(self, resp: Response, price_in: float | None, price_out: float | None) -> float | None:
        """Record one call. Returns its cost, or None when neither the provider nor the catalogue knows it."""
        u = resp.usage
        cost = u.cost_usd
        if cost is None and price_in is not None and price_out is not None:
            cost = (u.tokens_in * price_in + u.tokens_out * price_out) / 1_000_000
        self.calls += 1
        self.tokens_in += u.tokens_in
        self.tokens_out += u.tokens_out
        if cost is None:
            self.unknown_cost_calls += 1
        else:
            self.cost_usd += cost
        key = f"{resp.provider}:{resp.model}"
        m = self.by_model.setdefault(key, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0})
        m["calls"] += 1
        m["tokens_in"] += u.tokens_in
        m["tokens_out"] += u.tokens_out
        m["cost_usd"] += cost or 0.0
        return cost

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    def summary(self) -> str:
        cost = f"${self.cost_usd:.4f}"
        if self.unknown_cost_calls:
            cost += (f" (incl. ${self.estimated_usd:.4f} estimated for {self.unknown_cost_calls} call(s) with "
                     "unknown price)" if self.estimated_usd else
                     f" (+{self.unknown_cost_calls} call(s) with unknown price)")
        return f"{self.calls} model call(s), {self.tokens_in} in / {self.tokens_out} out tokens, {cost}"
