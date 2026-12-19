"""Configuration: spec catalogue + user config.toml + per-model metadata lookup."""

from __future__ import annotations

import copy
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import spec
from .paths import config_dir

DEFAULTS: dict[str, Any] = {
    "roles": {
        # Free/local first. Providers without a key are skipped instantly, so this works out of the box
        # for whoever has any one of these set up.
        "actor": ["gemini:gemini-flash-latest", "groq:qwen/qwen3.8-27b", "ollama:qwen3-vl:8b"],
        "planner": [],
    },
    "limits": {"max_steps": 40, "max_cost_usd": 0.50, "max_minutes": 15, "max_consecutive_failures": 4},
    "observation": {"max_edge": 1280, "format": "jpeg", "quality": 70, "change_threshold": 6,
                    "max_elements": 150, "send_image": "auto"},
    "safety": {"approval_timeout_s": 5, "approval_default": "cancel", "dual_check_coordinates": False,
               "extra_risk_words": {}},
    "log": {"enabled": True, "dir": "", "screenshots": True},
    "mode": "act",
}


@dataclass
class ModelInfo:
    provider: str
    model: str
    vision: bool = False
    coords: str = "none"
    prompt_style: str = "json"
    price_in: float | None = None
    price_out: float | None = None
    free: bool = False
    json_mode: bool = False
    max_image_edge: int | None = None

    @property
    def ref(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass
class Config:
    providers: dict[str, dict[str, Any]]
    roles: dict[str, list[str]]
    limits: dict[str, Any]
    observation: dict[str, Any]
    safety: dict[str, Any]
    log: dict[str, Any]
    mode: str = "act"
    source: str = ""
    model_cache: dict[str, dict[str, Any]] = field(default_factory=dict)

    def chain(self, role: str) -> list[tuple[str, str]]:
        return [split_ref(r) for r in self.roles.get(role) or []]

    def model_info(self, provider: str, model: str) -> ModelInfo:
        """Metadata for a model: user config > catalogue > refreshed cache > heuristics by name."""
        p = self.providers.get(provider, {})
        entry: dict[str, Any] = {}
        for m in p.get("models", []):
            if m.get("id") == model:
                entry = dict(m)
                break
        if not entry:
            entry = dict(self.model_cache.get(f"{provider}:{model}", {}))
        info = ModelInfo(provider, model, **_heuristics(provider, model, p.get("kind", "openai")))
        for k in ("vision", "coords", "prompt_style", "price_in", "price_out", "free", "json_mode", "max_image_edge"):
            if k in entry and entry[k] is not None:
                setattr(info, k, entry[k])
        if p.get("local"):
            info.price_in = info.price_in if info.price_in is not None else 0.0
            info.price_out = info.price_out if info.price_out is not None else 0.0
        if info.free or model.endswith(":free"):
            info.price_in, info.price_out, info.free = 0.0, 0.0, True
        return info


def split_ref(ref: str) -> tuple[str, str]:
    if ":" not in ref:
        raise ValueError(f"model reference {ref!r} must look like provider:model")
    provider, model = ref.split(":", 1)
    return provider.strip(), model.strip()


def _heuristics(provider: str, model: str, kind: str) -> dict[str, Any]:
    """Best guesses for models not in the catalogue. Users override in config.toml."""
    m = model.lower()
    out: dict[str, Any] = {}
    if "ui-tars" in m or "uitars" in m:
        return {"vision": True, "coords": "pixels_qwen_resized" if "1.5" in m or "1_5" in m else "norm1000",
                "prompt_style": "uitars"}
    if "autoglm" in m:
        return {"vision": True, "coords": "norm1000", "prompt_style": "autoglm"}
    if kind == "anthropic":
        return {"vision": True, "coords": "pixels_sent"}
    if kind == "gemini" or m.startswith("gemini"):
        return {"vision": True, "coords": "norm1000_yx"}
    if kind == "fake":
        return {"vision": True, "coords": "none"}
    if re.search(r"qwen2\.?5[-_]?vl", m):
        return {"vision": True, "coords": "pixels_qwen_resized"}
    if re.search(r"qwen3[-_.]?vl|gui-owl", m):
        return {"vision": True, "coords": "norm1000"}
    if re.search(r"vision|[-_.]vl\b|vl[-_:]|llava|pixtral|gemma-?3|gpt-4o|gpt-4\.1|gpt-5|gpt-6|\bo[34]\b|grok-.*vision|llama-4|scout|maverick|qwen3\.\d", m):
        out["vision"] = True
    return out


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def default_path() -> Path:
    env = os.environ.get("JESTER_CONFIG")
    return Path(env) if env else config_dir() / "config.toml"


def cache_path() -> Path:
    return config_dir() / "models-cache.json"


def load(path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    """Load config.toml (if present), validate it against the spec and merge with defaults and the catalogue."""
    p = Path(path) if path else default_path()
    user: dict[str, Any] = {}
    if p.is_file():
        with open(p, "rb") as f:
            user = tomllib.load(f)
        spec.validate("model-config", user)
    if overrides:
        user = _merge(user, overrides)
    merged = _merge(DEFAULTS, {k: v for k, v in user.items() if k != "providers"})
    providers = copy.deepcopy(spec.catalog()["providers"])
    for pid, pover in (user.get("providers") or {}).items():
        base = providers.get(pid, {"kind": "openai", "base_url": "", "key_env": None, "models": []})
        models = {m["id"]: m for m in base.get("models", [])}
        for m in pover.get("models", []):
            models[m["id"]] = {**models.get(m["id"], {}), **m}
        base = {**base, **{k: v for k, v in pover.items() if k != "models"}, "models": list(models.values())}
        providers[pid] = base
    cache: dict[str, dict[str, Any]] = {}
    cp = cache_path()
    if cp.is_file():
        try:
            cache = json.loads(cp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
    return Config(providers=providers, roles=merged["roles"], limits=merged["limits"],
                  observation=merged["observation"], safety=merged["safety"], log=merged["log"],
                  mode=merged.get("mode", "act"), source=str(p) if p.is_file() else "", model_cache=cache)


def expand_url(url: str) -> str:
    """Fill ${VAR} placeholders (e.g. the Cloudflare account id) from the environment."""
    return re.sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m.group(1), m.group(0)), url)


EXAMPLE_TOML = """\
# Jester configuration. Keys are never stored here: put them in the environment, the OS keychain
# (`jester keys set GROQ_API_KEY`) or a .env file. Run `jester doctor` after editing.

[roles]
# Tried in order; on a rate limit (429), error or missing key the next one is used.
actor = ["gemini:gemini-flash-latest", "groq:qwen/qwen3.8-27b", "ollama:qwen3-vl:8b"]
# Optional stronger model that writes and repairs the plan.
planner = []

[limits]
max_steps = 40
max_cost_usd = 0.50
max_minutes = 15

[observation]
max_edge = 1280        # long edge of frames sent to the model
send_image = "auto"    # auto: only to vision models, only when the screen changed

# Add or override a provider (any OpenAI-compatible server works):
# [providers.myserver]
# kind = "openai"
# base_url = "http://192.168.1.20:8000/v1"
# key_env = "MYSERVER_KEY"
# models = [{ id = "ui-tars-1.5-7b", vision = true, coords = "pixels_qwen_resized", prompt_style = "uitars" }]
"""
