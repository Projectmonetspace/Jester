"""Spending limits checked before a request is sent, not after.

Every paid call (planner, chooser, grounder, conductor, speech, each retry and each fallback model) asks
`check` first with a worst-case estimate: the prompt's size and the full `max_tokens` reply at the model's
price. A model with no known price is charged at `limits.unknown_price_per_m` (deliberately high), and if the
provider does not report what a call cost, that estimate is what gets recorded. Two caps apply:

- the task cap (`limits.max_cost_usd`): what one task may spend;
- the daily cap (`limits.max_daily_usd`): everything Jester spends in a day, kept in
  <data dir>/spend.json so it holds across restarts.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import threading
from pathlib import Path
from typing import Any

from .config import limit
from .paths import data_dir
from .providers.base import AllProvidersFailed

log = logging.getLogger(__name__)

CHARS_PER_TOKEN = 3.5      # a cautious average for English and code
IMAGE_TOKENS = 1600        # a ~1280 px screenshot on most vision models
DEFAULT_UNKNOWN = (5.0, 15.0)  # $ per 1M tokens in / out for a model whose price nobody knows
KEEP_DAYS = 31


class BudgetExceeded(AllProvidersFailed):
    """A call was not sent because it could pass a spending limit."""


def estimate_tokens(texts: list[str], images: int = 0) -> int:
    return int(sum(len(t) for t in texts) / CHARS_PER_TOKEN) + images * IMAGE_TOKENS


def worst_case(tokens_in: int, max_out: int, price_in: float | None, price_out: float | None,
               unknown: tuple[float, float] = DEFAULT_UNKNOWN) -> float:
    pin = unknown[0] if price_in is None else price_in
    pout = unknown[1] if price_out is None else price_out
    return (tokens_in * pin + max_out * pout) / 1_000_000


class Ledger:
    """What was spent per day, on disk. Thread-safe; tolerant of a missing or broken file."""

    def __init__(self, path: str | Path | None = None, today: Any = None) -> None:
        self.path = Path(path) if path else data_dir() / "spend.json"
        self._today = today or _dt.date.today
        self._lock = threading.Lock()

    def _read(self) -> dict[str, float]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {str(k): float(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def spent_today(self) -> float:
        with self._lock:
            return self._read().get(self._today().isoformat(), 0.0)

    def add(self, usd: float) -> None:
        if usd <= 0:
            return
        with self._lock:
            data = self._read()
            day = self._today()
            key = day.isoformat()
            data[key] = round(data.get(key, 0.0) + usd, 8)
            oldest = (day - _dt.timedelta(days=KEEP_DAYS)).isoformat()
            data = {k: v for k, v in data.items() if k >= oldest}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, indent=0, sort_keys=True), encoding="utf-8")
                tmp.replace(self.path)
            except OSError:
                log.warning("couldn't save today's spending to %s", self.path)


_shared: dict[str, Ledger] = {}
_shared_lock = threading.Lock()


def ledger(path: str | Path | None = None) -> Ledger:
    """One ledger per file for the whole process, so the agent, the conductor and speech share one lock."""
    p = str(Path(path) if path else data_dir() / "spend.json")
    with _shared_lock:
        if p not in _shared:
            _shared[p] = Ledger(p)
        return _shared[p]


class Budget:
    """The task cap and the daily cap for one Router (one task, or the long-lived conductor)."""

    def __init__(self, limits: dict[str, Any] | None = None, ledger_: Ledger | None = None,
                 task_limited: bool = True) -> None:
        lim = limits or {}
        self.task_cap = limit(lim, "max_cost_usd")          # None: no limit. 0: free models only
        self.daily_cap = limit(lim, "max_daily_usd")
        u = lim.get("unknown_price_per_m") or DEFAULT_UNKNOWN
        self.unknown = (float(u[0]), float(u[1]))
        self.ledger = ledger_ or ledger()
        self.task_limited = task_limited

    def check(self, estimate: float, task_spent: float, what: str = "this call") -> None:
        """Raise BudgetExceeded if `estimate` more could pass a cap. Free calls (estimate 0) always pass."""
        if estimate <= 0:
            return
        if 0 in (self.task_cap if self.task_limited else None, self.daily_cap):
            raise BudgetExceeded(f"stopped before {what}: your limit is $0, so only free models may be used")
        if self.task_limited and self.task_cap is not None and task_spent + estimate > self.task_cap:
            raise BudgetExceeded(f"stopped before {what}: up to ${estimate:.4f} more would pass this task's "
                                 f"${self.task_cap:.2f} limit (spent ${task_spent:.4f})")
        if self.daily_cap is not None:
            today = self.ledger.spent_today()
            if today + estimate > self.daily_cap:
                raise BudgetExceeded(f"stopped before {what}: up to ${estimate:.4f} more would pass today's "
                                     f"${self.daily_cap:.2f} limit (spent ${today:.4f} today)")

    def record(self, usd: float) -> None:
        self.ledger.add(usd)
