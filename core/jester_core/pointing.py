"""Can a model be the pixel finder? Ask it to point at three things in drawn pictures, and learn how it writes a position.

Models write positions differently: out of 1000, in pixels, y before x. Read the wrong way, a click lands somewhere else, so
a model whose way isn't known isn't used for it. This small test finds out. It costs up to six short requests, runs only
when you press the button, and sends the pictures in spec/pointing.json, nothing of your screen.
"""
from __future__ import annotations

import dataclasses
import json
import math
import re
from typing import Any

from . import budget as jbudget
from . import spec
from .catalogue import Model
from .config import Config, cache_path, split_ref
from .grounding.grounder import grounder_prompt, parse_point
from .grounding.parse import ParseError
from .providers.base import Image, Message, ProviderError
from .providers.router import Router
from .secrets import redact


@dataclasses.dataclass
class Result:
    ref: str
    coords: str = ""             # how it writes positions, "" = it can't do this job
    hits: int = 0                # of the three, the last time they were asked
    why: str = ""
    cost_usd: float = 0.0


def rules() -> dict[str, Any]:
    return spec.load_json("pointing.json")


def hits(replies: list[str], coords: str) -> int:
    """How many of the three replies land on the spot when read this way."""
    n = 0
    for text, p in zip(replies, rules()["pictures"], strict=False):
        if coords == "norm1" and any(float(x) > 1 for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text)):
            continue                                      # read as fractions, bigger numbers are taken for something else
        try:
            at = parse_point(text, coords, (p["w"], p["h"]))
        except (ParseError, ValueError):
            continue
        n += at is not None and math.hypot(at[0] - p["x"], at[1] - p["y"]) <= rules()["tolerance"]
    return n


def learn(replies: list[str]) -> str:
    """The one way of reading that puts every reply on its spot, "" if none does."""
    return next((c for c in rules()["order"] if hits(replies, c) == len(rules()["pictures"])), "")


def estimate(m: Model) -> float | None:
    """The most the test can cost, None when the price isn't known."""
    if m.free:
        return 0.0
    if m.varies or m.price_in is None or m.price_out is None:
        return None
    r = rules()
    return 2 * len(r["pictures"]) * (r["tokens_in"] * m.price_in + r["tokens_out"] * m.price_out + m.price_request)


def run(cfg: Config, ref: str, router: Router | None = None) -> Result:
    """Ask, and keep what was learnt. Its spending counts towards the daily limit."""
    own = router is None
    r = router or Router(cfg)
    r.budget = jbudget.Budget(cfg.limits, task_limited=False)
    out = Result(ref)
    pid, mid = split_ref(ref)
    info = cfg.model_info(pid, mid)

    def ask(coords: str) -> list[str]:
        replies = []
        for p in rules()["pictures"]:
            prompt = grounder_prompt(p["what"], dataclasses.replace(info, coords=coords), "desktop", (p["w"], p["h"]))
            got = r.complete("pointing test", [Message("user", prompt, [Image(p["png"], "image/png", p["w"], p["h"])])],
                             max_tokens=200, json_mode=info.prompt_style == "json", chain=[(pid, mid)])
            out.cost_usd += got.cost_usd or 0.0
            replies.append(got.response.text)
        return replies

    try:
        want = rules()["order"][0]
        replies = ask(want)
        out.hits = hits(replies, want)
        if out.hits < len(replies) and (other := learn(replies)):    # it has a way of its own: ask in that way, to be sure
            want = other
            replies = ask(want)
            out.hits = hits(replies, want)
        if out.hits == len(replies):
            out.coords = want
            remember(cfg, ref, want)
        else:
            out.why = f"It hit {out.hits} of {len(replies)} spots, so its clicks would land in the wrong place."
    except (ProviderError, jbudget.BudgetExceeded) as e:
        out.why = "It didn't answer: " + redact(str(e))[:200]
    finally:
        if own:
            r.close()
    return out


def remember(cfg: Config, ref: str, coords: str) -> None:
    pid, mid = split_ref(ref)
    key = f"{pid}:{cfg.resolve_model(pid, mid)}"
    cfg.model_cache = {**cfg.model_cache, key: {**cfg.model_cache.get(key, {}), "points": coords}}
    p = cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg.model_cache, indent=1, sort_keys=True), encoding="utf-8")
