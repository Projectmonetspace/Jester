"""Spending limits checked before a request is sent, not after.

Every paid call (planner, chooser, grounder, conductor, speech, each retry and each fallback model) first sets aside
(`reserve`) a worst-case estimate: the prompt's size and the full `max_tokens` reply at the model's
price. A model with no known price is charged at `limits.unknown_price_per_m` (deliberately high), and if the
provider does not report what a call cost, that estimate is what gets recorded. Setting aside is one step for all threads
and all Jester programs on this computer, so two requests at once can't pass a cap together; when the reply is there, the
real cost takes the estimate's place. If Jester is killed in between, the estimate stays counted. Two caps apply:

- the task cap (`limits.max_cost_usd`): what one request may spend, with everything done for it: planning its tasks, each of
  them, retries, other models, the checks at the end, and the one task it becomes when the plan is no good (`Budget.request`);
- the daily cap (`limits.max_daily_usd`): everything Jester spends in a day, kept in
  <data dir>/spend.json so it holds across restarts.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import math
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .config import limit
from .paths import data_dir
from .providers.base import AllProvidersFailed, AuthError, BadRequest, RateLimited
from .usage import UsageTracker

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


def maybe_billed(e: BaseException) -> bool:
    """Could a failed call still cost money? Not when it was refused or never reached the provider; a reply that was lost on
    the way back, or that made no sense, may be on the bill."""
    import httpx

    if isinstance(e, (AuthError, BadRequest, RateLimited, AllProvidersFailed)) or getattr(e, "status", None) is not None:
        return False
    return not isinstance(e.__cause__ or e, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol,
                                             httpx.ProxyError, ImportError))


@contextmanager
def _alone(path: Path) -> Iterator[None]:
    """Only one program at a time changes the file. Refuse new spending if the lock is unavailable."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path.with_name(path.name + ".lock"), "a+b")
    except OSError as exc:
        raise BudgetExceeded("Cannot lock the spending log. Check folder permissions before using paid models.") from exc
    with f:
        until, held = time.monotonic() + 2, False
        while not held and time.monotonic() < until:
            try:
                try:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except ImportError:
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                held = True
            except OSError:
                time.sleep(0.005)
        if not held:
            raise BudgetExceeded("The spending log is busy. Try again before using a paid model.")
        try:
            yield
        finally:
            if held:
                try:
                    try:
                        import fcntl
                        fcntl.flock(f, fcntl.LOCK_UN)
                    except ImportError:
                        import msvcrt
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass


class Ledger:
    """What was spent per day, on disk. For all threads and programs; only a new file starts at zero."""

    def __init__(self, path: str | Path | None = None, today: Any = None) -> None:
        self.path = Path(path) if path else data_dir() / "spend.json"
        self._today = today or _dt.date.today
        self._lock = threading.Lock()
        self._unsaved: dict[str, float] = {}         # a full disk doesn't make it free

    def _read(self) -> dict[str, float]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data:
                raise ValueError
            out = {}
            for k, v in data.items():
                if (_dt.date.fromisoformat(k).isoformat() != k or type(v) not in (float, int)
                        or not math.isfinite(v) or v < 0):
                    raise ValueError
                out[k] = float(v)
        except FileNotFoundError:
            out = {}
        except (OSError, ValueError, OverflowError, TypeError) as exc:
            raise BudgetExceeded(f"Cannot verify spending in {self.path.name}. Restore a valid spending log "
                                 "before using paid models. Free models still work.") from exc
        for k, v in self._unsaved.items():
            out[k] = out.get(k, 0.0) + v
        return out

    def spent_today(self) -> float:
        with self._lock:
            return self._read().get(self._today().isoformat(), 0.0)

    def add(self, usd: float) -> None:
        if usd > 0:
            self.take(usd, None, incurred=True)

    def take(self, usd: float, cap: float | None, *, incurred: bool = False) -> tuple[str, float]:
        """Count `usd` for today unless that passes `cap`: looked at and written in one step. Returns the day it was counted
        for ("" if it was not) and what was spent before."""
        with self._lock, _alone(self.path):
            data, key = self._read(), self._today().isoformat()
            before = data.get(key, 0.0)
            if cap is not None and before + usd > cap:
                return "", before
            self._write(data, key, usd, incurred=incurred)
            return key, before

    def correct(self, day: str, usd: float) -> None:
        """The real cost is known: change what was counted for that day by this much."""
        if usd:
            with self._lock, _alone(self.path):
                self._write(self._read(), day, usd)

    def _write(self, data: dict[str, float], key: str, usd: float, *, incurred: bool = True) -> None:
        data[key] = max(0.0, round(data.get(key, 0.0) + usd, 8))
        oldest = (self._today() - _dt.timedelta(days=KEEP_DAYS)).isoformat()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: v for k, v in data.items() if k >= oldest}, indent=0, sort_keys=True), encoding="utf-8")
            tmp.replace(self.path)
            self._unsaved.clear()
        except OSError as exc:
            if not incurred:
                raise BudgetExceeded("Cannot save the spending log. Check free space and permissions before using paid models.") from exc
            self._unsaved[key] = self._unsaved.get(key, 0.0) + usd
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


class Hold:
    """Money set aside for one call. `settle` once with what it really cost (0 if it cost nothing)."""

    def __init__(self, budget: Budget | None = None, usd: float = 0.0, day: str = "") -> None:
        self._budget, self.usd, self._day = budget, usd, day

    def settle(self, cost: float) -> None:
        b = self._budget
        if b is None:
            return
        with b._lock:
            if self._budget is None:
                return
            self._budget = None
            b._held -= self.usd
            b._settled += cost
        try:
            b.ledger.correct(self._day, cost - self.usd)
        except BudgetExceeded:
            # Never retry an already billed request. The reservation stays counted.
            log.warning("Could not adjust the spending log. Kept the original estimate.")


class Budget:
    """The task cap and the daily cap for one Router (one task, or the long-lived conductor)."""

    def __init__(self, limits: dict[str, Any] | None = None, ledger_: Ledger | None = None,
                 task_limited: bool = True, *, shared: bool = False, usage: UsageTracker | None = None) -> None:
        lim = limits or {}
        self.task_cap = limit(lim, "max_cost_usd")          # None: no limit. 0: free models only
        self.daily_cap = limit(lim, "max_daily_usd")
        u = lim.get("unknown_price_per_m") or DEFAULT_UNKNOWN
        self.unknown = (float(u[0]), float(u[1]))
        self.ledger = ledger_ or ledger()
        self.task_limited = task_limited
        self.shared = shared
        self.usage = usage if usage is not None else UsageTracker() if shared else None    # all calls of one request, whoever made them
        self._settled = 0.0
        self._held = 0.0                         # set aside for calls of this task that are still running
        self._lock = threading.Lock()

    def reserve(self, estimate: float, task_spent: float, what: str = "this call") -> Hold:
        """check() and set the money aside, in one step. Raises BudgetExceeded and sets nothing aside if it could pass a cap."""
        if estimate <= 0:
            return Hold()
        with self._lock:
            # Independent worker routers report only their own usage. Include
            # the whole group's settled calls and outstanding holds atomically.
            spent = self._settled if self.shared else task_spent
            self.check(estimate, spent + self._held, what)
            day, today = self.ledger.take(estimate, self.daily_cap)
            if not day:                          # another program was quicker since check()
                self._too_much_today(estimate, today, what)
            self._held += estimate
        return Hold(self, estimate, day)

    @classmethod
    def request(cls, limits: dict[str, Any] | None = None, usage: UsageTracker | None = None) -> Budget:
        """The one budget of a request, made before anything is asked for it, and given to every router that works for it."""
        return cls(limits, shared=True, usage=usage)

    def spent(self, own: float) -> float:
        """What the request has cost, for whoever spent `own` of it."""
        if not self.shared or self.usage is None:
            return own
        with self._lock:
            return max(own, self._settled, self.usage.cost_usd)

    def _too_much_today(self, estimate: float, today: float, what: str) -> None:
        raise BudgetExceeded(f"stopped before {what}: up to ${estimate:.4f} more would pass today's "
                             f"${self.daily_cap:.2f} limit (spent ${today:.4f} today)")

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
                self._too_much_today(estimate, today, what)
