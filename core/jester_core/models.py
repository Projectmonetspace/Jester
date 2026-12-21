"""`jester models --refresh`: fetch live model lists and cache their metadata (vision, prices, free).

Free model line-ups change weekly, so the catalogue in /spec only lists providers and a few stable picks;
this cache fills in the rest. User config always wins over the cache.
"""

from __future__ import annotations

import json
from typing import Callable

from . import spec
from .config import Config, cache_path
from .providers.base import ProviderError
from .providers.router import Router
from .secrets import get_secret, redact


def refresh(cfg: Config, providers: list[str] | None = None,
            progress: Callable[[str, str], None] | None = None, router: Router | None = None) -> dict[str, dict]:
    router = router or Router(cfg)
    cache: dict[str, dict] = dict(cfg.model_cache)
    for pid, p in cfg.providers.items():
        if pid == "fake" or (providers and pid not in providers):
            continue
        if p.get("key_env") and not get_secret(p["key_env"]):
            continue
        try:
            items = router.provider(pid).list_models()
        except (ProviderError, OSError) as e:
            if progress:
                progress(pid, "failed: " + redact(str(e))[:120])
            continue
        for m in items:
            entry = {k: v for k, v in m.items() if k != "id"}
            if p.get("local"):
                entry.setdefault("free", True)
            cache[f"{pid}:{m['id']}"] = {**cache.get(f"{pid}:{m['id']}", {}), **entry}
        if progress:
            progress(pid, f"{len(items)} models")
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
    cfg.model_cache = cache
    return cache


def profile_check(cfg: Config) -> list[dict]:
    """For each OpenRouter model in the active profile: the catalogue's price and image support next to what
    the refreshed live list says, so a changed price or a model that stopped taking images shows up."""
    rows = []
    seen = set()
    for role, refs in cfg.roles.items():
        for ref in refs:
            pid, model = ref.split(":", 1)
            model = cfg.resolve_model(pid, model)
            key = f"{pid}:{model}"
            if pid != "openrouter" or key in seen:
                continue
            seen.add(key)
            seed = next((m for m in cfg.providers.get(pid, {}).get("models", []) if m.get("id") == model), {})
            live = cfg.model_cache.get(key)
            rows.append({"role": role, "ref": key, "listed": live is not None,
                         "seed_in": seed.get("price_in"), "seed_out": seed.get("price_out"),
                         "seed_vision": seed.get("vision"),
                         "live_in": (live or {}).get("price_in"), "live_out": (live or {}).get("price_out"),
                         "live_vision": (live or {}).get("vision"), "decisions": bool((live or seed).get("decisions"))})
    return rows


def watchlist_hits(cfg: Config) -> list[dict]:
    """Watch-list models (e.g. Qwen-UI-Agent) that a refreshed provider list now offers."""
    hits = []
    for w in spec.catalog().get("watchlist", []):
        terms = [t.lower() for t in w.get("match", [])]
        found = sorted(ref for ref in cfg.model_cache if any(t in ref.lower() for t in terms))
        if found:
            hits.append({"name": w["name"], "refs": found, "intended_role": w.get("intended_role", "")})
    return hits


def listing(cfg: Config, provider: str | None = None, vision_only: bool = False, free_only: bool = False) -> list[dict]:
    """Catalogue + cache, merged, as rows for display."""
    rows: dict[str, dict] = {}
    for pid, p in cfg.providers.items():
        for m in p.get("models", []):
            rows[f"{pid}:{m['id']}"] = {"provider": pid, "model": m["id"]}
    for ref in cfg.model_cache:
        pid, model = ref.split(":", 1)
        rows.setdefault(ref, {"provider": pid, "model": model})
    out = []
    for ref, row in sorted(rows.items()):
        if provider and row["provider"] != provider:
            continue
        info = cfg.model_info(row["provider"], row["model"])
        if vision_only and not info.vision:
            continue
        if free_only and not (info.free or info.price_in == 0):
            continue
        pin, pout = info.price_for()
        out.append({**row, "vision": info.vision, "coords": info.coords, "style": info.prompt_style,
                    "free": bool(info.free or (pin == 0 and pout == 0)),
                    "price_in": pin, "price_out": pout, "price": info.price_label(),
                    "hosts": [h.get("name", h["slug"]) for h in info.hosts],
                    "price_changes": info.price_changes})
    return out
