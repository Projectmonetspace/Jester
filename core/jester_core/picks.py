"""Model suggestions for the setup screens, from OpenRouter's live model list.

After you paste an OpenRouter key, the setup screen loads https://openrouter.ai/api/v1/models and shows:
recommended (the first live model of the default profile's planner chain), cheapest, smartest (hand-picked
in the catalogue: OpenRouter publishes no quality score), free, and fastest, which is measured with one
tiny request per suggestion on your key, never guessed. Rules live in `openrouter_picks` in
spec/models/catalog.json; the Kotlin port (Picks.kt) must give the same answers for
spec/fixtures/picks.json.
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import time
from typing import Any

import httpx

from . import reasoning, spec

LABELS = ("recommended", "fastest", "cheapest", "smartest", "free")
BASE_URL = "https://openrouter.ai/api/v1"


def rules(catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    return (catalog or spec.catalog())["openrouter_picks"]


def _price(m: dict[str, Any], k: str) -> float | None:
    try:
        return float((m.get("pricing") or {}).get(k))
    except (TypeError, ValueError):
        return None


def task_cost(m: dict[str, Any], r: dict[str, Any]) -> float | None:
    """Estimated USD for one task at OpenRouter's listed price, or None when a price is missing."""
    pin, pout = _price(m, "prompt"), _price(m, "completion")
    if pin is None or pout is None or pin < 0 or pout < 0:  # -1 marks a router whose price varies
        return None
    return r["task_steps"] * (r["step_tokens"]["in"] * pin + r["step_tokens"]["out"] * pout)


def is_free(m: dict[str, Any]) -> bool:
    return m["id"].endswith(":free") or (_price(m, "prompt") == 0 and _price(m, "completion") == 0)


def can_see(m: dict[str, Any]) -> bool:
    arch = m.get("architecture") or {}
    return "image" in (arch.get("input_modalities") or []) and (arch.get("output_modalities") or []) == ["text"]


def eligible(m: dict[str, Any], r: dict[str, Any], today: str) -> bool:
    """Good enough to drive Jester: sees images, answers in JSON, long context, no forced reasoning."""
    mid = m.get("id", "")
    base = mid.removesuffix(":free")
    if mid.startswith(("~", "openrouter/")) or ":" in base:
        return False
    params = set(m.get("supported_parameters") or [])
    exp = m.get("expiration_date")
    return (can_see(m) and bool(params & {"response_format", "structured_outputs"})
            and (m.get("context_length") or 0) >= r["min_context"]
            and not (m.get("reasoning") or {}).get("mandatory")
            and not (exp and str(exp)[:10] <= today))


def profile_chain(catalog: dict[str, Any] | None = None) -> list[str]:
    """The default profile's OpenRouter planner models, in order."""
    cat = catalog or spec.catalog()
    refs = cat["profiles"][rules(cat)["profile"]]["roles"]["planner"]
    return [ref.split(":", 1)[1] for ref in refs if ref.startswith("openrouter:")]


def suggest(models: list[dict[str, Any]], catalog: dict[str, Any] | None = None,
            latency: dict[str, float] | None = None, today: str | None = None) -> list[dict[str, Any]]:
    """Suggestions, one entry per model (a model can carry several labels), in LABELS order.

    `latency` maps model id -> seconds for the measured ones; without it there is no "fastest"."""
    cat = catalog or spec.catalog()
    r = rules(cat)
    today = today or dt.datetime.now(dt.UTC).date().isoformat()
    live = {m["id"]: m for m in models if m.get("id")}
    picks: dict[str, str] = {}

    for mid in profile_chain(cat):
        if mid in live:
            picks["recommended"] = mid
            break
    usable = sorted((m for m in live.values() if eligible(m, r, today)), key=lambda m: m["id"])
    paid = [(c, m["id"]) for m in usable if not is_free(m) and (c := task_cost(m, r)) is not None]
    if paid:
        picks["cheapest"] = min(paid)[1]
    for mid in r["smartest"]:
        if mid in live:
            picks["smartest"] = mid
            break
    for mid in r["free"]:
        if mid in live:
            picks["free"] = mid
            break
    else:
        free = [m["id"] for m in usable if is_free(m)]
        if free:
            picks["free"] = free[0]
    if latency:
        timed = [(s, mid) for mid, s in latency.items() if s is not None and mid in live]
        if timed:
            picks["fastest"] = min(timed)[1]

    out: dict[str, dict[str, Any]] = {}
    for label in LABELS:
        mid = picks.get(label)
        if not mid:
            continue
        if mid not in out:
            m = live[mid]
            out[mid] = {"id": mid, "name": m.get("name") or mid, "labels": [],
                        "cost_task": task_cost(m, r), "free": is_free(m),
                        "context": m.get("context_length"),
                        "latency_s": (latency or {}).get(mid)}
        out[mid]["labels"].append(label)
    return list(out.values())


def candidates(suggestions: list[dict[str, Any]], catalog: dict[str, Any] | None = None,
               models: list[dict[str, Any]] | None = None) -> list[str]:
    """Models worth timing: every suggestion plus the rest of the default chain that is live."""
    ids = [s["id"] for s in suggestions]
    live = {m["id"] for m in models} if models is not None else None
    for mid in profile_chain(catalog):
        if mid not in ids and (live is None or mid in live):
            ids.append(mid)
    return ids


def default_choice(suggestions: list[dict[str, Any]], has_credits: bool = True) -> str | None:
    """What setup selects on its own: the recommended model, or the free one when the account has no
    credits (paid models then fail with "402 payment required")."""
    by = {label: s["id"] for s in suggestions for label in s["labels"]}
    if not has_credits and "free" in by:
        return by["free"]
    return by.get("recommended") or by.get("cheapest") or by.get("free")


def roles_for(choice: str, catalog: dict[str, Any] | None = None, has_credits: bool = True) -> dict[str, list[str]]:
    """The planner chain (and, without credits, the grounder chain) to save for a chosen model: the choice
    first, then the default profile's chain as fallbacks."""
    cat = catalog or spec.catalog()
    ref = f"openrouter:{choice}"
    planner = [ref] + [x for x in cat["profiles"][rules(cat)["profile"]]["roles"]["planner"] if x != ref]
    roles = {"planner": planner}
    if not has_credits:
        roles["grounder"] = [ref]
    return roles


def describe(s: dict[str, Any]) -> str:
    """One line for a suggestion: labels, cost per task, measured speed."""
    cost = "free" if s["free"] else ("price unknown" if s["cost_task"] is None
                                     else f"from ${s['cost_task']:.4f} per 20-step task")
    speed = f", {s['latency_s']:.1f} s reply" if s.get("latency_s") is not None else ""
    return f"{' · '.join(x.capitalize() for x in s['labels'])}: {s['name']} ({cost}{speed})"


# --------------------------------------------------------------------------- network

def fetch_models(client: httpx.Client | None = None, timeout: float = 20.0) -> list[dict[str, Any]]:
    """OpenRouter's public model list (no key needed)."""
    c = client or httpx.Client(timeout=timeout)
    try:
        r = c.get(f"{BASE_URL}/models", timeout=timeout)
        r.raise_for_status()
        models = list(r.json().get("data") or [])
        reasoning.remember(models)
        return models
    finally:
        if client is None:
            c.close()


def key_info(key: str, client: httpx.Client | None = None, timeout: float = 15.0) -> dict[str, Any]:
    """Check a key. Returns {"ok", "error", "has_credits", "label", "limit_remaining"}."""
    c = client or httpx.Client(timeout=timeout)
    try:
        r = c.get(f"{BASE_URL}/key", headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
        if r.status_code in (401, 403):
            return {"ok": False, "error": "OpenRouter rejected this key. Copy it again from openrouter.ai/keys."}
        r.raise_for_status()
        d = r.json().get("data") or {}
        remaining = d.get("limit_remaining")
        has_credits = not d.get("is_free_tier", False) and (remaining is None or remaining > 0)
        return {"ok": True, "error": "", "has_credits": has_credits, "label": d.get("label") or "",
                "limit_remaining": remaining}
    except (httpx.HTTPError, ValueError) as e:
        return {"ok": False, "error": f"Couldn't reach OpenRouter ({type(e).__name__})."}
    finally:
        if client is None:
            c.close()


def _time_one(key: str, mid: str, routing: dict[str, Any] | None, timeout: float,
              client: httpx.Client) -> float | None:
    body: dict[str, Any] = {"model": mid, "max_tokens": 16, "temperature": 0,
                            "messages": [{"role": "user", "content": "Reply with the single word OK."}]}
    if routing:
        body["provider"] = routing
    want = reasoning.param(reasoning.model_meta(mid))  # time it the way Jester will call it
    if want:
        body["reasoning"] = want
    t0 = time.perf_counter()
    try:
        r = client.post(f"{BASE_URL}/chat/completions", json=body, timeout=timeout,
                        headers={"Authorization": f"Bearer {key}", "X-Title": "Jester setup"})
        if r.status_code != 200 or not r.json().get("choices"):
            return None
    except (httpx.HTTPError, ValueError):
        return None
    return time.perf_counter() - t0


def measure(key: str, ids: list[str], catalog: dict[str, Any] | None = None, timeout: float = 20.0,
            tries: int = 2, transport: httpx.BaseTransport | None = None) -> dict[str, float | None]:
    """Seconds for a tiny reply from each model (best of `tries`), None when it failed. Costs well under
    a hundredth of a cent per model."""
    cat = catalog or spec.catalog()
    routing = {m["id"]: m.get("routing") for m in cat["providers"]["openrouter"]["models"]}
    out: dict[str, float | None] = {}
    with httpx.Client(timeout=timeout, transport=transport) as client, concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for _ in range(tries):
            futs = {mid: pool.submit(_time_one, key, mid, routing.get(mid), timeout, client) for mid in ids}
            for mid, f in futs.items():
                s = f.result()
                if s is not None and (out.get(mid) is None or s < out[mid]):
                    out[mid] = s
                out.setdefault(mid, None)
    return out


SPEED_CACHE_S = 24 * 3600


def _speed_file() -> Any:
    from .paths import data_dir
    return data_dir() / "openrouter-speed.json"


def measure_cached(key: str, ids: list[str], *, force: bool = False, max_age_s: float = SPEED_CACHE_S,
                   **kw: Any) -> dict[str, float | None]:
    """measure(), but reuse today's numbers: opening setup again costs no requests.

    Only models missing from the saved numbers are timed; force=True (the "Measure speed again"
    button) times them all. The key is never written down, only model ids and seconds.
    """
    saved: dict[str, float | None] = {}
    if not force:
        try:
            data = json.loads(_speed_file().read_text(encoding="utf-8"))
            if time.time() - float(data["at"]) < max_age_s:
                saved = {k: (None if v is None else float(v)) for k, v in dict(data["latency"]).items()}
        except (OSError, ValueError, KeyError, TypeError):
            saved = {}
    todo = [m for m in ids if m not in saved or saved[m] is None]
    fresh = measure(key, todo, **kw) if todo else {}
    out = {m: fresh.get(m, saved.get(m)) for m in ids}
    if fresh:
        keep = {**saved, **fresh}
        try:
            f = _speed_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"at": time.time(), "latency": keep}), encoding="utf-8")
        except OSError:
            pass
    return out
