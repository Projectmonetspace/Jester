"""How hard an OpenRouter model may "think" before it answers.

Many models (DeepSeek V4.1 Flash, Qwen4) reason at high effort unless the request says otherwise, which
turns a one-second step into ten and bills the hidden thinking as output. Jester asks for no reasoning
where a model allows it, and the lowest effort where reasoning can't be turned off.

The setting is ``[planner] reasoning_effort``:
- ``off`` (default): no reasoning where the model allows it, else its lowest effort.
- ``low`` or ``high``: that effort, or the nearest one the model offers.
- ``default``: send nothing; the model decides.

What each model allows comes from OpenRouter's public model list (no key needed), cached for three days.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

EFFORT_ORDER = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
SETTINGS = ("off", "low", "high", "default")
CACHE_S = 3 * 24 * 3600
LIST_URL = "https://openrouter.ai/api/v1/models"


def param(meta: dict[str, Any] | None, setting: str = "off") -> dict[str, Any] | None:
    """The `reasoning` field to send, or None to send nothing.

    `meta` is the model's `reasoning` block from OpenRouter's list ({mandatory, default_enabled,
    supported_efforts}); None or {} means unknown."""
    if setting == "default":
        return None
    meta = meta or {}
    efforts = [e for e in EFFORT_ORDER if e in (meta.get("supported_efforts") or [])]
    if meta.get("mandatory"):
        lowest = next((e for e in efforts if e != "none"), None)
        return {"effort": lowest, "exclude": True} if lowest else None
    if meta and not meta.get("default_enabled") and setting == "off":
        return None  # it doesn't think unless asked
    want = {"off": "none", "high": "high"}.get(setting, "low")
    if efforts and want not in efforts:
        want = next((e for e in efforts if EFFORT_ORDER.index(e) >= EFFORT_ORDER.index(want)), efforts[-1])
    return {"effort": want, "exclude": True}


# ---------------------------------------------------------------- what each model allows

_lock = threading.Lock()
_meta: dict[str, dict[str, Any]] | None = None
_fetched_at = 0.0
_retry_at = 0.0


def _cache_file() -> Any:
    from .paths import data_dir
    return data_dir() / "openrouter-models.json"


def _fetch() -> list[dict[str, Any]]:
    import httpx
    r = httpx.get(LIST_URL, timeout=6.0)
    r.raise_for_status()
    return list(r.json().get("data") or [])


fetcher: Callable[[], list[dict[str, Any]]] = _fetch  # tests replace this


def remember(models: list[dict[str, Any]]) -> None:
    """Keep the reasoning block of every model from a fresh list (setup calls this after fetching it)."""
    global _meta, _fetched_at, _retry_at
    meta = {m["id"]: dict(m.get("reasoning") or {}) for m in models if m.get("id")}
    with _lock:
        _meta, _fetched_at, _retry_at = meta, time.time(), 0.0
    try:
        f = _cache_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"fetched_at": _fetched_at, "reasoning": meta}), encoding="utf-8")
    except OSError:
        log.debug("couldn't cache the model list", exc_info=True)


def model_meta(model_id: str) -> dict[str, Any] | None:
    """The model's reasoning block, or None when it can't be found out right now."""
    global _meta, _fetched_at, _retry_at
    with _lock:
        if _meta is None:
            try:
                data = json.loads(_cache_file().read_text(encoding="utf-8"))
                _meta, _fetched_at = dict(data["reasoning"]), float(data["fetched_at"])
            except (OSError, ValueError, KeyError, TypeError):
                _meta = {}
        now = time.time()
        if now - _fetched_at < CACHE_S or now < _retry_at:
            return _meta.get(model_id)
        known = _meta.get(model_id)
        _retry_at = now + 600  # one refresh at a time, and not on every step if it fails
        stale = bool(_meta)
    if stale:
        # We know the models already: answer now, refresh in the background (never make you wait).
        threading.Thread(target=_refresh, name="jester-model-list", daemon=True).start()
        return known
    _refresh()
    with _lock:
        return (_meta or {}).get(model_id)


def _refresh() -> None:
    try:
        remember(fetcher())
    except Exception as e:  # noqa: BLE001 - offline or blocked: use what we had; the request retries without the field
        log.info("couldn't read OpenRouter's model list: %s", type(e).__name__)


def reset() -> None:
    global _meta, _fetched_at, _retry_at
    with _lock:
        _meta, _fetched_at, _retry_at = None, 0.0, 0.0
