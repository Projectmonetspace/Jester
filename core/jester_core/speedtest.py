"""Speed tests: the only place in Jester that asks a model to answer just to time it.

They cost money (a hundredth of a cent or less), so they run only when you press a button: "Measure speed" for the
pinned Top picks (at most five models, one request each) or "Test this model" for one. Opening, refreshing,
searching, filtering, sorting and choosing never come here. Results are kept for seven days with their date.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from . import budget as jbudget
from .catalogue import Model
from .config import Config, split_ref
from .providers.base import Message, ProviderError
from .providers.router import Router
from .secrets import redact

MAX_MODELS = 5
KEEP_S = 7 * 24 * 3600
MAX_TOKENS = 16
PROMPT = "Reply with the single word OK."
QUESTION = {"pick": {"type": "choice", "instructions": "Which button sends the message?",
                     "criteria": {"a": "button 'Cancel'", "b": "button 'Send'"}}}
TOKENS_IN = 60       # generous: the prompt is about 15 tokens, the decision question about 60


@dataclass
class Result:
    ref: str
    seconds: float | None        # None: no answer
    at: float
    host: str = ""               # who served it (OpenRouter)
    reasoning_tokens: int = 0    # should be 0: tests run with thinking off
    cost_usd: float | None = None
    error: str = ""


def _file() -> Any:
    from .paths import data_dir
    return data_dir() / "speed-tests.json"


def saved(now: float | None = None) -> dict[str, dict[str, Any]]:
    """Measurements younger than a week: {ref: {"s": seconds or None, "at": when, "host": …}}."""
    now = now or time.time()
    try:
        doc = json.loads(_file().read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            return {}
        return {str(k): v for k, v in doc.items()
                if isinstance(v, dict) and type(v.get("at")) in (float, int) and now - KEEP_S < v["at"] <= now}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _keep(results: Iterable[Result]) -> None:
    doc = saved()
    for r in results:
        doc[r.ref] = {"s": r.seconds, "at": r.at, "host": r.host}
    try:
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc), encoding="utf-8")
    except OSError:
        pass


def estimate(models: Iterable[Model]) -> float | None:
    """Most the test can cost in USD, or None when a price isn't known."""
    total = 0.0
    for m in models:
        if m.free:
            continue
        if m.varies or m.price_in is None or m.price_out is None:
            return None
        out = 0 if m.kind == "decision" else MAX_TOKENS
        total += TOKENS_IN * m.price_in + out * m.price_out + m.price_request
    return total


def estimate_text(models: list[Model]) -> str:
    return cost_text(estimate(models))


def cost_text(e: float | None) -> str:
    if e is None:
        return "cost unknown"
    if e == 0:
        return "free"
    return "under $0.0001" if e < 0.0001 else f"up to ${e:.4f}"


def _one(router: Router, ref: str) -> Result:
    pid, mid = split_ref(ref)
    info = router.cfg.model_info(pid, mid)
    chain = [(pid, mid)]
    t0 = time.perf_counter()
    try:
        if info.decisions:
            d = router.decide("speed test", "Task: send the message.", QUESTION, chain=chain, timeout_s=20)
            took, u, host, cost = time.perf_counter() - t0, d.decision.usage, d.decision.served_by, d.cost_usd
        else:
            r = router.complete("speed test", [Message("user", PROMPT)], max_tokens=MAX_TOKENS, temperature=0, chain=chain)
            took, u, host, cost = time.perf_counter() - t0, r.response.usage, r.response.served_by, r.cost_usd
    except ProviderError as e:
        return Result(ref, None, time.time(), error=redact(str(e))[:200])
    return Result(ref, took, time.time(), host or "", u.reasoning, cost)


def run(cfg: Config, refs: Iterable[str], router: Router | None = None) -> list[Result]:
    """One tiny request, thinking off, to each model (at most five). Spending counts towards the daily limit."""
    todo = list(dict.fromkeys(refs))
    if len(todo) > MAX_MODELS:
        raise ValueError(f"a speed test covers at most {MAX_MODELS} models")
    own = router is None
    r = router or Router(cfg)
    r.budget = jbudget.Budget(cfg.limits, task_limited=False)
    try:
        with cf.ThreadPoolExecutor(max_workers=MAX_MODELS) as pool:
            out = list(pool.map(lambda ref: _one(r, ref), todo))
    finally:
        if own:
            r.close()
    _keep(out)
    return out
