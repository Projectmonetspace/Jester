"""Token and cost accounting per task."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from .providers.base import Response


@dataclass
class Ran:
    """One model that did one job in a task, as the replies reported it."""

    role: str
    provider: str
    model: str                   # the model id in the reply
    asked: str                   # the model id in the request
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    unknown_cost: bool = False
    hosts: list[str] = field(default_factory=list)
    instead_of: dict[str, str] = field(default_factory=dict)  # models that should have done it, and why they didn't


@dataclass
class UsageTracker:
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    unknown_cost_calls: int = 0
    estimated_usd: float = 0.0   # part of cost_usd that is a worst-case estimate (calls with no known price)
    calls: int = 0
    reasoning_tokens: int = 0    # hidden thinking, billed as output (part of tokens_out)
    by_model: dict[str, dict[str, float]] = field(default_factory=dict)
    ran: dict[tuple[str, str], Ran] = field(default_factory=dict)   # what really ran, per job and model
    failed: dict[str, dict[str, str]] = field(default_factory=dict)  # job -> {model: why}, when no model answered

    last_latency_ms: float = 0.0
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)   # the workers of one request add at once

    def add(self, resp: Response, price_in: float | None, price_out: float | None, *, role: str = "",
            asked: str = "", skipped: dict[str, str] | None = None) -> float | None:
        """Record one call. Returns its cost, or None when neither the provider nor the catalogue knows it.
        role: the job it did. asked: the model id in the request. skipped: models tried before it, and why not."""
        with self._lock:
            return self._add(resp, price_in, price_out, role, asked, skipped)

    def assume(self, usd: float) -> None:
        """Nobody can say what a call cost: count this much for it."""
        with self._lock:
            self.cost_usd += usd
            self.estimated_usd += usd

    def _add(self, resp: Response, price_in: float | None, price_out: float | None, role: str, asked: str,
             skipped: dict[str, str] | None) -> float | None:
        self.last_latency_ms = resp.latency_ms
        u = resp.usage
        cost = u.cost_usd
        if cost is None and price_in is not None and price_out is not None:
            cost = ((u.tokens_in - 0.9 * u.cache_read + 0.25 * u.cache_write) * price_in + u.tokens_out * price_out) / 1_000_000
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
        self.reasoning_tokens += u.reasoning
        if role:
            r = self.ran.setdefault((role, key), Ran(role, resp.provider, resp.model, asked or resp.model))
            r.calls += 1
            r.tokens_in += u.tokens_in
            r.tokens_out += u.tokens_out
            r.reasoning_tokens += u.reasoning
            r.cost_usd += cost or 0.0
            r.unknown_cost = r.unknown_cost or cost is None
            if resp.served_by and resp.served_by not in r.hosts:
                r.hosts.append(resp.served_by)
            r.instead_of.update(skipped or {})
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
