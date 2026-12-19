"""Per-task limits: steps, cost, time and consecutive failures."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from ..usage import UsageTracker


@dataclass
class Limits:
    max_steps: int = 40
    max_cost_usd: float = 0.50
    max_minutes: float = 15
    max_consecutive_failures: int = 4
    clock: Callable[[], float] = time.monotonic
    started: float = field(default=0.0)

    def __post_init__(self) -> None:
        self.started = self.clock()

    @classmethod
    def from_config(cls, d: dict, clock: Callable[[], float] = time.monotonic) -> "Limits":
        keys = ("max_steps", "max_cost_usd", "max_minutes", "max_consecutive_failures")
        return cls(**{k: d[k] for k in keys if k in d}, clock=clock)

    def exceeded(self, steps: int, usage: UsageTracker, failures: int) -> str | None:
        if steps >= self.max_steps:
            return f"reached the step limit ({self.max_steps})"
        if self.max_cost_usd and usage.cost_usd >= self.max_cost_usd:
            return f"reached the cost limit (${self.max_cost_usd:.2f})"
        if (self.clock() - self.started) / 60 >= self.max_minutes:
            return f"reached the time limit ({self.max_minutes:g} min)"
        if failures >= self.max_consecutive_failures:
            return f"{failures} steps in a row failed"
        return None
