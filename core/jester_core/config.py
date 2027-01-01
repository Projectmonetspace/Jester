"""Configuration: spec catalogue + user config.toml + per-model metadata lookup."""

from __future__ import annotations

import copy
import datetime as _dt
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import spec
from .grounding.coords import CONVENTIONS
from .paths import config_dir

DEFAULT_PROFILE = "instant"
ROLES = ("planner", "grounder")
OFF_OK = ("chooser", "chooser_vision", "grounder", "stt", "tts")   # an empty list turns these jobs off

DEFAULTS: dict[str, Any] = {
    "limits": {"max_steps": 40, "max_cost_usd": 0.05, "cost_warn_usd": 0.03, "max_minutes": 15,
               "max_daily_usd": 1.0, "unknown_price_per_m": [5.0, 15.0],
               "max_consecutive_failures": 4, "model_timeout_s": 60},
    "observation": {"max_edge": 1280, "format": "jpeg", "quality": 70, "change_threshold": 6,
                    "max_elements": 150, "send_image": "auto", "zoom": "auto", "hide_sensitive": True, "never_share": []},
    "planner": {"max_batch": 5, "stream": True, "second_model": True, "side_by_side": True, "settle_s": 0.35},
    "safety": {"approval_timeout_s": 10, "background_approval_timeout_s": 600, "approval_default": "cancel", "dual_check_coordinates": False,
               "extra_risk_words": {}, "other_company": "ask", "only_company": ""},
    "voice": {"engine": "auto", "local_model": "base", "compute_type": "int8", "device": "cpu", "vad": "silero",
              "language": "", "hotkey": "", "cloud_model": "", "auto_send": True,
              "hands_free": False, "hindi": None, "early": True, "live_words": True, "mine": False, "wake_word": "jester", "follow_s": 20, "pause_s": 0.7, "ready_listen_s": 30,
              # Replies read aloud with the system's own voices: auto (while hands-free is on), always, never.
              "speak": "auto", "speak_rate": 0, "speak_voice": "", "speak_chars": 300,
              "wake_spellings": [], "stop_words": [], "microphone": "", "speaker": "", "sensitivity": "normal",
              "max_talk_s": 30, "max_sentence_s": 15},
    # Screenshots stay in memory unless you turn them on; task logs older than keep_days are deleted (0 = keep).
    "log": {"enabled": True, "dir": "", "screenshots": False, "keep_days": 7, "history": 50, "conversation_days": 0, "history_readable": False, "encrypt": True},
    # Things you ask Jester to remember ("remember that …"), on this device only. Off: nothing is read or saved.
    "memory": {"enabled": True, "context_reminders": False},
    # What Jester can use besides the screen (desktop). Files: only inside the folders you list. MCP servers are in
    # mcp.json next to config.toml. Browser: the Jester extension, once you have paired it.
    "tools": {"enabled": True, "timeout_s": 90},
    "files": {"folders": [], "keep_deleted_days": 30},
    "skills": {"enabled": True},
    "browser": {"enabled": True, "port": 47831, "keep_tabs": 3, "swarm": False, "split": False,
                "capacity": "auto", "parallel_windows": False, "orchestrator": False, "coordinator_model": "", "research_model": "",
                "coordinator_alternate": "", "research_alternate": ""},
    # Tasks and reminders for later. countdown_s: how long the pill warns you before a scheduled task takes the screen.
    "schedules": {"enabled": True, "countdown_s": 10, "morning": "09:00", "afternoon": "14:00", "evening": "18:00",
                  "night": "21:00"},
    # Your phone, once you have paired it (Tools → Phone). Nothing listens before that. It is a direct, encrypted link.
    "devices": {"enabled": True, "port": 47832, "share_memory": True, "share_history": False, "approve_from_phone": True, "notify_phone": True,
                "away": False, "away_address": ""},
    # The model picker. frontier_top: closed models this high in the intelligence ranking are on the Frontier tab.
    # uncensored: models you added to the Uncensored tab yourself.
    "picker": {"frontier_top": 30, "uncensored": []},
    # Per slot (clicker, planner, grounder, stt, tts): thinking, temperature, max_tokens, host, voice.
    "slots": {},
    # Other screens a task can run on: [workers.box] command = "ssh me@box jester worker --virtual"
    "workers": {},
    "desktop": {"monitor": "active", "accessibility": True, "theme": "auto", "reduce_motion": "auto",
                "takeover_deadband_px": 8, "verify_typing": True, "pointer": "share", "stay_open": True,
                "update_check": False, "update_ready": False, "notifications": True,
                "hotkeys": {"command_bar": "<ctrl>+<alt>+j", "talk": "<ctrl>+<alt>+v", "stop": "<ctrl>+<alt>+x",
                            "panel": "<ctrl>+<alt>+h"}},
    # How the pill and the windows look.
    "appearance": {"position": "top", "size": 100, "opacity": 100, "orb": "orb", "done_s": 1.6, "note_s": 2.6,
                   "cursor": True, "speed": 100, "text": 100},
    # What you want Jester to keep in mind for every task (text) and in one app ("Gmail: never archive"). It is sent to the
    # planner as your wishes; approvals and the other safety rules don't read it.
    "instructions": {"text": "", "apps": []},
    # Your own planner and show-me prompts. The safety rules and the reply format are always added.
    "prompts": {"planner": "", "show_me": ""},
    "mode": "act",
}

MIN_APPROVAL_S = 3.0   # an approval card is never gone faster than this, whatever an old file says


def limit(limits: dict[str, Any], key: str) -> float | None:
    """A spending limit in dollars; None is no limit. 0 is "free models only" when the switch beside it says so. In a
    file from before the switch existed, 0 still means no limit, as it did then."""
    switch = (limits or {}).get({"max_cost_usd": "no_task_limit", "max_daily_usd": "no_daily_limit"}[key])
    value = float((limits or {}).get(key) or 0)
    if switch is True or (switch is None and value == 0):
        return None
    return value

FREE_FLASH = "@free-flash"
_FLASH_RE = re.compile(r"^gemini-(\d+(?:\.\d+)*)-flash$")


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
    price_changes: list[dict[str, Any]] = field(default_factory=list)
    hosts: list[dict[str, Any]] = field(default_factory=list)
    routing: dict[str, Any] | None = None
    cache: str = "none"
    extra_body: dict[str, Any] | None = None
    alias: str | None = None  # e.g. "@free-flash" when this model was picked by an alias
    decisions: bool = False   # a decision model: answers typed questions (Decisions API), never chats

    @property
    def ref(self) -> str:
        return f"{self.provider}:{self.model}"

    def price_for(self, served_by: str | None = None, today: _dt.date | None = None) -> tuple[float | None, float | None]:
        """USD per 1M tokens (in, out) for a call: the host that served it, else the first routed host,
        else the base price with any dated price change that is in effect."""
        if self.free:
            return 0.0, 0.0
        if self.hosts:
            host = _match_host(self.hosts, served_by)
            if host is None and self.routing and self.routing.get("order"):
                host = _match_host(self.hosts, self.routing["order"][0])
            if host is not None and host.get("price_in") is not None and host.get("price_out") is not None:
                return float(host["price_in"]), float(host["price_out"])
        pin, pout = self.price_in, self.price_out
        day = (today or _dt.date.today()).isoformat()
        for ch in sorted(self.price_changes, key=lambda c: c["effective_from"]):
            if ch["effective_from"] <= day:
                pin = ch.get("price_in", pin)
                pout = ch.get("price_out", pout)
        return pin, pout

    def price_label(self, today: _dt.date | None = None) -> str:
        pin, pout = self.price_for(today=today)
        if pin is None or pout is None:
            return "price unknown"
        if pin == 0 and pout == 0:
            return "free"
        return f"${pin:g} / ${pout:g} per 1M"


def _norm_host(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower().split("/")[0])


def _match_host(hosts: list[dict[str, Any]], name: str | None) -> dict[str, Any] | None:
    if not name:
        return None
    n = _norm_host(name)
    for h in hosts:
        if n in (_norm_host(h.get("slug", "")), _norm_host(h.get("name", ""))):
            return h
    return None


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
    profile: str = DEFAULT_PROFILE
    planner: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["planner"]))
    voice: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["voice"]))
    desktop: dict[str, Any] = field(default_factory=lambda: json.loads(json.dumps(DEFAULTS["desktop"])))
    memory: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["memory"]))
    tools: dict[str, Any] = field(default_factory=lambda: json.loads(json.dumps(DEFAULTS["tools"])))
    files: dict[str, Any] = field(default_factory=lambda: json.loads(json.dumps(DEFAULTS["files"])))
    skills: dict[str, Any] = field(default_factory=lambda: json.loads(json.dumps(DEFAULTS["skills"])))
    browser: dict[str, Any] = field(default_factory=lambda: json.loads(json.dumps(DEFAULTS["browser"])))
    workers: dict[str, Any] = field(default_factory=dict)
    schedules: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["schedules"]))
    devices: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["devices"]))
    slots: dict[str, dict[str, Any]] = field(default_factory=dict)   # [slots.planner] thinking, temperature, host …
    picker: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["picker"]))
    appearance: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["appearance"]))
    instructions: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS["instructions"]))
    prompts: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["prompts"]))

    def allows(self, pid: str) -> bool:
        """May anything be sent there at all? With one provider chosen for everything, only it and what runs on this computer."""
        return allows(str((self.safety or {}).get("only_company") or ""), pid, self.providers)

    def chain(self, role: str) -> list[tuple[str, str]]:
        if role == "actor":
            role = "planner"
        out = []
        for r in self.roles.get(role) or []:
            pid, model = split_ref(r)
            out.append((pid, self.resolve_model(pid, model)))
        return out

    def resolve_model(self, provider: str, model: str) -> str:
        """Expand aliases such as gemini:@free-flash (newest free-tier Flash the catalogue or refresh knows)."""
        if model != FREE_FLASH:
            return model
        best: tuple[tuple[int, ...], str] | None = None
        candidates = [m for m in self.providers.get(provider, {}).get("models", []) if m.get("free_tier")]
        candidates += [{"id": k.split(":", 1)[1], **v} for k, v in self.model_cache.items()
                       if k.startswith(provider + ":") and v.get("free_tier", True)]
        for m in candidates:
            mm = _FLASH_RE.match(m.get("id", ""))
            if mm:
                ver = tuple(int(x) for x in mm.group(1).split("."))
                if best is None or ver > best[0]:
                    best = (ver, m["id"])
        return best[1] if best else "gemini-flash-latest"

    def model_info(self, provider: str, model: str) -> ModelInfo:
        """Metadata for a model: user config > catalogue > refreshed cache > heuristics by name."""
        alias = model if model.startswith("@") else None
        model = self.resolve_model(provider, model)
        p = self.providers.get(provider, {})
        entry: dict[str, Any] = {}
        for m in p.get("models", []):
            if m.get("id") == model:
                entry = dict(m)
                break
        cached = self.model_cache.get(f"{provider}:{model}", {})
        if not entry:
            entry = dict(cached)
        elif cached:
            # A refresh overwrites seed prices (but not hand-written metadata like coords).
            for k in ("price_in", "price_out", "free"):
                if cached.get(k) is not None:
                    entry[k] = cached[k]
            if cached.get("price_in") is not None:
                entry.pop("price_changes", None)
        info = ModelInfo(provider, model, **_heuristics(provider, model, p.get("kind", "openai")))
        for k in ("vision", "coords", "prompt_style", "price_in", "price_out", "free", "json_mode", "max_image_edge",
                  "price_changes", "hosts", "routing", "cache", "extra_body", "decisions"):
            if k in entry and entry[k] is not None:
                setattr(info, k, copy.deepcopy(entry[k]))
        if info.coords == "none" and cached.get("points") in CONVENTIONS:
            info.coords = cached["points"]              # what its own test showed (pointing.py)
        info.alias = alias
        if p.get("local"):
            info.price_in = info.price_in if info.price_in is not None else 0.0
            info.price_out = info.price_out if info.price_out is not None else 0.0
        keyless = bool(p.get("base_url")) and not p.get("key_env") and info.price_in is None   # your own server: nobody to bill
        if info.free or model.endswith(":free") or p.get("billing") == "free" or keyless:
            info.price_in, info.price_out, info.free = 0.0, 0.0, True
        return info

    def all_profile_refs(self) -> list[tuple[str, str, str]]:
        """(profile, role, ref) for every model in every catalogue profile plus the active roles."""
        out: list[tuple[str, str, str]] = []
        seen: set[tuple[str, str]] = set()
        for name, prof in profiles().items():
            for role, refs in prof.get("roles", {}).items():
                for r in refs:
                    seen.add((role, r))
                    out.append((name, role, r))
        for role, refs in self.roles.items():
            for r in refs:
                if (role, r) not in seen:
                    seen.add((role, r))
                    out.append(("config", role, r))
        return out


def profiles() -> dict[str, dict[str, Any]]:
    return spec.catalog().get("profiles", {})


def split_ref(ref: str) -> tuple[str, str]:
    if ":" not in ref:
        raise ValueError(f"model reference {ref!r} must look like provider:model")
    provider, model = ref.split(":", 1)
    return provider.strip(), model.strip()


def own_planner(pid: str, providers: dict[str, dict[str, Any]]) -> list[str]:
    """What plans when your list has nothing from the one provider you chose: what Jester's own profiles use there, else its first model."""
    for prof in profiles().values():
        if mine := [r for r in (prof.get("roles") or {}).get("planner") or [] if split_ref(r)[0] == pid]:
            return mine
    models = (providers.get(pid) or {}).get("models") or []
    return [f"{pid}:{m['id']}" for m in sorted(models, key=lambda m: not m.get("vision"))[:1]]


RESEARCH_KEYS = ("coordinator_model", "research_model", "coordinator_alternate", "research_alternate")


def here(p: dict[str, Any] | None) -> bool:
    """A server on this computer. A "local" one whose address points elsewhere isn't."""
    return (urlsplit(expand_url(str((p or {}).get("base_url") or ""))).hostname or "") in ("localhost", "127.0.0.1", "::1")


def allows(only: str, pid: str, providers: dict[str, dict[str, Any]]) -> bool:
    return not only or pid in (only, "local", "system", "phone") or (providers.get(pid) or {}).get("kind") == "fake" or here(providers.get(pid))


def _heuristics(provider: str, model: str, kind: str) -> dict[str, Any]:
    """Best guesses for models not in the catalogue. Users override in config.toml."""
    m = model.lower()
    out: dict[str, Any] = {}
    if provider == "openrouter" and re.search(r"liquid/d1|/jev-\d|decider|decision", m):
        return {"decisions": True, "vision": "ultra" in m}
    if "ui-tars" in m or "uitars" in m:
        return {"vision": True, "coords": "pixels_qwen_resized" if "1.5" in m or "1_5" in m else "norm1000",
                "prompt_style": "uitars"}
    if "autoglm" in m:
        return {"vision": True, "coords": "norm1000", "prompt_style": "autoglm"}
    if kind == "anthropic":
        return {"vision": True, "coords": "pixels_sent"}
    if kind == "responses":
        return {"vision": True}
    if kind == "gemini" or m.startswith("gemini") or m.startswith("google/gemini"):
        return {"vision": True, "coords": "norm1000_yx"}
    if kind == "fake":
        return {"vision": True, "coords": "none"}
    if re.search(r"qwen2\.?5[-_]?vl", m):
        return {"vision": True, "coords": "pixels_qwen_resized"}
    if re.search(r"qwen3[-_.]?vl|gui-owl|qwen4|mai-ui|ui-agent", m):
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


def load(path: str | Path | None = None, overrides: dict[str, Any] | None = None,
         profile: str | None = None) -> Config:
    """Load config.toml (if present), validate it against the spec and merge with defaults, the chosen
    profile and the catalogue. Precedence: overrides > config.toml roles > profile > defaults."""
    p = Path(path) if path else default_path()
    user: dict[str, Any] = {}
    if p.is_file():
        with open(p, "rb") as f:
            user = tomllib.load(f)
        spec.validate("model-config", user)
    if overrides:
        user = _merge(user, overrides)
    merged = _merge(DEFAULTS, {k: v for k, v in user.items() if k not in ("providers", "roles", "profile")})
    merged["safety"]["approval_timeout_s"] = max(MIN_APPROVAL_S, float(merged["safety"]["approval_timeout_s"]))
    profs = profiles()
    name = profile or os.environ.get("JESTER_PROFILE") or user.get("profile") or DEFAULT_PROFILE
    if name not in profs:
        raise ValueError(f"unknown profile {name!r}; choose one of: {', '.join(profs)}")
    roles: dict[str, list[str]] = {r: list(v) for r, v in profs[name].get("roles", {}).items()}
    user_roles = dict(user.get("roles") or {})
    if user_roles.get("actor") and not user_roles.get("planner"):
        user_roles["planner"] = user_roles["actor"]  # old name
    user_roles.pop("actor", None)
    for r, refs in user_roles.items():
        if refs or r in OFF_OK:
            roles[r] = list(refs)
    providers = copy.deepcopy(spec.catalog()["providers"])
    for pid, pover in (user.get("providers") or {}).items():
        base = providers.get(pid, {"kind": "openai", "base_url": "", "key_env": None, "models": []})
        models = {m["id"]: m for m in base.get("models", [])}
        for m in pover.get("models", []):
            models[m["id"]] = {**models.get(m["id"], {}), **m}
        base = {**base, **{k: v for k, v in pover.items() if k != "models"}, "models": list(models.values())}
        providers[pid] = base
    cache: dict[str, dict[str, Any]] = {}
    only = str(merged["safety"].get("only_company") or "")
    if only:
        roles = {r: [x for x in refs if allows(only, split_ref(x)[0], providers)] for r, refs in roles.items()}
        roles["planner"] = roles["planner"] or own_planner(only, providers)
        for k in RESEARCH_KEYS:
            if merged["browser"].get(k) and not allows(only, split_ref(merged["browser"][k])[0], providers):
                merged["browser"][k] = ""
    cp = cache_path()
    if cp.is_file():
        try:
            cache = json.loads(cp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
    return Config(providers=providers, roles=roles, limits=merged["limits"],
                  observation=merged["observation"], safety=merged["safety"], log=merged["log"],
                  mode=merged.get("mode", "act"), source=str(p) if p.is_file() else "", model_cache=cache,
                  profile=name, planner=merged["planner"], voice=merged["voice"], desktop=merged["desktop"],
                  memory=merged["memory"], tools=merged["tools"], files=merged["files"],
                  skills=merged["skills"], browser=merged["browser"], workers=merged["workers"],
                  schedules=merged["schedules"], devices=merged["devices"], slots=merged["slots"],
                  picker=merged["picker"], appearance=merged["appearance"], instructions=merged["instructions"],
                  prompts=merged["prompts"])


def expand_url(url: str) -> str:
    """Fill ${VAR} placeholders (e.g. the Cloudflare account id) from the environment."""
    return re.sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m.group(1), m.group(0)), url)


EXAMPLE_TOML = """\
# Jester configuration. Every setting is in the settings window too, and in `jester config list`. Keys are never stored here: put them in the environment, the OS keychain
# (`jester keys set OPENROUTER_API_KEY`) or a .env file. Run `jester doctor` after editing.

# instant (default): one chat model does every step.  jester-0.5: a small decision model picks clicks beside it.
# instant-free: free models, rate-limited, for testing.
# local-free: Ollama only, $0.  max-quality: a stronger planner, ~10x the cost.
# `jester models --slots` shows which model does each job now.
profile = "instant"

# Uncomment to replace a profile's chain. Tried in order; on 429, 5xx, timeout or a missing key the next is used.
# [roles]
# chooser = ["openrouter:liquid/d1.3", "openrouter:typesafe/jev-1.14"]
# planner = ["openrouter:deepseek/deepseek-v4.1-flash-1214", "openrouter:qwen/qwen4-35b-a3b", "gemini:@free-flash"]
# grounder = ["openrouter:qwen/qwen4-35b-a3b", "ollama:qwen4:35b-a3b"]
# stt = ["openrouter:openai/whisper-large-v3-turbo", "local:base"]   # speech to text (default: [voice] engine)
# tts = ["openrouter:hexgrad/kokoro-82m", "system:default"]           # spoken replies (default: system voices)

[limits]
max_steps = 40
max_cost_usd = 0.05    # per task; a 20-step task costs about $0.006-0.009
cost_warn_usd = 0.03   # HUD warning
max_daily_usd = 1.00   # all spending in a day (tasks, speech, routing), checked before every call
# no_daily_limit = true  # and no_task_limit: no cap at all. With false, a limit of 0 means free models only
max_minutes = 15

[planner]
max_batch = 5          # actions per model turn (e.g. click field, type, Enter)
stream = true          # run each action as soon as it is parsed
second_model = true    # a model that is slow to begin gets company from the next one; the quicker one goes on
side_by_side = true    # with a clicker set: ask the clicker and the planner at the same moment; false: the planner only when the clicker passes
# chooser_confidence = 0.6   # below this, the decision model's pick goes to the planner instead

[observation]
max_edge = 1280        # long edge of frames sent to the model
send_image = "auto"    # auto: only when the element list is not enough

[voice]
engine = "auto"        # auto: local if installed, else a key you saved (OpenRouter, Gemini, Groq)
                       # local (faster-whisper + Silero VAD, audio stays here), openrouter, gemini, groq
local_model = "base"   # base or small; int8 on CPU
auto_send = true       # run what you said as soon as you let go (false: leave it in the box to edit)
hands_free = false     # true: `jester app` keeps the microphone open and you just talk. Nothing is sent before "Jester"
# hindi = true         # also listen for Hindi stop words (ruko, band karo) on this computer. Not set: Setup asks
# early = false        # "Jester, open Chrome and …" opens Chrome at the "and", once its files are here (Settings, Voice)
# live_words = false   # your words on the pill while you speak, as this computer hears them (needs the same files)
# mine = true          # hands-free leaves out sentences that are clearly not your voice, once it has learned it (Setup, Voice)
wake_word = "jester"   # heard on this computer; a follow-up needs none. "" (every sentence counts): local engine only
pause_s = 0.7          # a pause this long ends a sentence
speak = "auto"         # read replies aloud with your system's voices: auto (while hands-free is on), always, never
speak_rate = 0         # -10 (slow) to 10 (fast)

# Settings of one job (clicker, planner, grounder, stt, tts):
# [slots.planner]
# thinking = "off"       # off, low, high or default (the model decides)
# temperature = 0.2
# max_tokens = 900
# host = "auto"          # OpenRouter host: auto, price, latency, throughput, or a host's name

[desktop]
monitor = "active"     # the monitor under the pointer when a task starts, or 1, 2, …
pointer = "share"      # share: use your mouse while Jester thinks; it waits for you, then puts the pointer back
                       # stay: same, pointer stays where Jester clicked; strict: any input of yours pauses it
stay_open = true       # after a task the pill waits for the next one (Hide or Esc Esc puts it away)
# update_check = true   # ask GitHub once a day for the newest version
# update_ready = true   # also download it, check who built it and try it; you choose when Jester restarts
# [desktop.hotkeys]
# command_bar = "<ctrl>+<alt>+j"
# talk = "<ctrl>+<alt>+v"   # hold to talk
# stop = "<ctrl>+<alt>+x"   # Esc twice also stops
# panel = "<ctrl>+<alt>+h"

# What Jester may do, checked by fixed rules before any approval card (see spec/risk-rules.json):
# [safety]
# never = ["purchase"]                     # refused outright, even if you'd approve
# blocked_apps = ["netbanking", "1password"]  # no action while one of these is in front (app or window title)
# out_of_scope = { send = "block", submit = "ask" }  # an action your request never asked for

# only_company = ""                         # e.g. "chatgpt": nothing goes to any other provider, whatever the lists say
# other_company = "ask"                     # your model's company can't answer: "ask" before the next one in the list gets the task, "always", "never"
# approval_timeout_s = 10                   # seconds an approval waits (3 or more); no answer means no

# [instructions]
# text = "Use Firefox. Answer me in Hindi."   # how you like things done; it can't change the safety rules
# apps = ["Gmail: never archive"]

[log]
screenshots = false    # true saves each step's screenshot next to its log (password fields blacked out)
keep_days = 7          # task logs older than this are deleted; 0 keeps them
# conversation_days = 30  # keep what you asked and the answers this long (Tools, History): 1, 7, 30, 90 or 365; 0 keeps nothing

[memory]
enabled = true         # "remember that …" saves a fact on this device; `jester memory` lists and forgets

[files]
folders = []           # e.g. ["~/Documents", "~/Downloads"]: Jester may read and tidy files here, nowhere else

# [tools]
# enabled = false      # no files, MCP connections (mcp.json) or browser extension: the screen only

# [browser]
# orchestrator = true  # also needs swarm and supported hardware
# split = true        # a request with several tasks in it: do them at once where that works. Also needs swarm
# coordinator_model = ""  # provider:model for splitting and comparing, empty uses the planner
# research_model = ""     # provider:model for web workers, empty uses the planner
# research_alternate = ""  # optional faster same-provider model for a pinned reader
# coordinator_alternate = ""  # optional faster same-provider model for a pinned coordinator
# swarm = true        # allow pairs on supported hardware, including requests from a phone
# enabled = false      # don't use the browser extension
# port = 47831         # where it finds Jester on this computer (set the same port in its popup)

# Another screen for tasks ("on box, download the report"): keys, approvals and limits stay on this computer.
# [workers.box]
# command = "ssh me@box jester worker --virtual"

# Add or override a provider (any OpenAI-compatible server works):
# [providers.myserver]
# kind = "openai"
# base_url = "http://192.168.1.20:8000/v1"
# key_env = "MYSERVER_KEY"
# models = [{ id = "ui-tars-1.5-7b", vision = true, coords = "pixels_qwen_resized", prompt_style = "uitars" }]
#
# A Gemini key on the free tier: count its calls as $0.
# [providers.gemini]
# billing = "free"
"""
