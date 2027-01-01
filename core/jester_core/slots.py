"""The jobs a model can do for Jester, and which model does each one now.

| Slot        | Config                                 | What it does                                             |
|-------------|----------------------------------------|----------------------------------------------------------|
| clicker     | roles.chooser, roles.chooser_vision    | picks the next element to click                          |
| planner     | roles.planner                          | reads the task, plans, types, takes unsure steps         |
| grounder    | roles.grounder                         | finds a pixel position when the element list has no target |
| stt         | roles.stt (else [voice] engine)        | your speech to text                                      |
| tts         | roles.tts, [voice] speak = "never"     | reads replies aloud                                      |
| translation | -                                      | off: no provider that offers it is connected yet         |

Each chain is tried in order. Everything the screens say about models comes from here, from the live config, so
what you read is what is sent. Presets (the catalogue's profiles and the mixes you save) only fill the slots.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from . import catalogue, onboard
from . import config as jconfig
from .config import Config, split_ref
from .secrets import get_secret
from .usage import UsageTracker

log = logging.getLogger(__name__)

SLOTS = ("clicker", "planner", "grounder", "stt", "tts", "translation")
TITLES = {"clicker": "Clicker", "planner": "Planner", "grounder": "Pixel finder", "stt": "Voice",
          "tts": "Spoken replies", "translation": "Translation"}
WHAT = {"clicker": "picks what to click next", "planner": "plans, types and takes the steps the clicker isn't sure of",
        "grounder": "finds a spot on the screenshot when the app doesn't list its buttons",
        "stt": "turns your speech into text", "tts": "reads Jester's replies aloud",
        "translation": "translates speech or replies"}
KINDS = {"clicker": ("decision", "chat"), "planner": ("chat",), "grounder": ("chat",), "stt": ("stt",), "tts": ("tts",)}
ROLE = {"clicker": "chooser", "planner": "planner", "grounder": "grounder", "stt": "stt", "tts": "tts"}
OF_ROLE = {"chooser": "clicker", "chooser_vision": "clicker", "planner": "planner", "actor": "planner",
           "grounder": "grounder", "stt": "stt", "tts": "tts"}
SYSTEM_VOICE = "system:default"
LOCAL_STT_MB = {"tiny": 75, "base": 145, "small": 480}
MAX_CHAIN = 5
POINT_FIRST = ("Not every model writes a position the same way, and this one's way isn't known yet: its clicks could land in the "
               "wrong place. Press “Test where it points” first.")
PRESET_NAMES = {"instant": "Instant", "jester-0.5": "Jester 0.5.0 (fast)", "fast-cheap": "Fast-cheap", "instant-free": "Instant free",
                "max-quality": "Max quality", "local-free": "Local free"}
PRESET_WHAT = {"instant": "one model does every step: the fewest waits",
               "jester-0.5": "the models version 0.5.0 used, with a clicker, voice included",
               "fast-cheap": "one model does every step, with one more fallback", "instant-free": "free models only, with daily limits",
               "max-quality": "a stronger, dearer planner", "local-free": "Ollama for screen tasks, voice settings unchanged"}
PRESET_ROLES = ("chooser", "chooser_vision", "planner", "grounder")   # voice is yours: a preset leaves it alone
CLEAN_SLOTS = ("clicker", "planner", "grounder", "stt")   # a preset marked "clean" sets the speech model and clears these


@dataclass
class Slot:
    slot: str
    chain: list[str] = field(default_factory=list)   # provider:model, in order
    ref: str = ""            # the one that is used now: the first whose provider can be called
    off: str = ""            # why nothing runs here ("" when something does)

    @property
    def title(self) -> str:
        return TITLES[self.slot]

    @property
    def name(self) -> str:
        return display(self.ref) if self.ref else self.off

    @property
    def model(self) -> str:
        return self.ref.split(":", 1)[1] if self.ref else ""


def display(ref: str) -> str:
    pid, mid = split_ref(ref)
    if pid == "system":
        return "System voice"
    if ref == "local:vosk-en":
        return "English on this computer"
    if pid == "local":
        return f"Whisper {mid} on this computer"
    return catalogue.name_of(pid, mid)


def reachable(cfg: Config, ref: str) -> bool:
    """Its provider needs no key, or the key is saved."""
    pid, _ = split_ref(ref)
    if not cfg.allows(pid):
        return False
    if pid == "local":
        from . import voice
        return voice.local_ready(ref)
    if pid in ("system", "fake"):
        return True
    p = cfg.providers.get(pid)
    return p is not None and (not p.get("key_env") or bool(get_secret(p["key_env"])))


def chain(cfg: Config, slot: str) -> list[str]:
    """The slot's models as they will be sent (aliases resolved)."""
    if slot == "stt":
        from . import voice
        return voice.chain(cfg)
    if slot == "tts":
        if str((cfg.voice or {}).get("speak", "auto")).lower() == "never":
            return []
        refs = cfg.roles.get("tts")
        return [SYSTEM_VOICE] if refs is None else list(refs)
    if slot == "translation":
        return []
    return [f"{pid}:{mid}" for pid, mid in cfg.chain(ROLE[slot])]


def now(cfg: Config, slot: str) -> Slot:
    refs = chain(cfg, slot)
    use = next((r for r in refs if reachable(cfg, r)), "")
    off = ""
    if not use:
        if slot == "clicker":
            p = now(cfg, "planner")
            off = f"the planner ({p.name})" if p.ref else "no key yet"
        elif slot in ("translation", "tts") and not refs:
            off = "Off"
        elif not refs:
            off = "not set"
        else:
            off = "no key yet"
    return Slot(slot, refs, use, off)


def line(cfg: Config, which: tuple[str, ...] = ("clicker", "planner", "stt")) -> str:
    """"Clicker: X · Planner: Y · Voice: Z", from the config in force."""
    return " · ".join(f"{TITLES[s]}: {now(cfg, s).name}" for s in which)


# ---------------------------------------------------------------- what a slot takes

def accepts(cfg: Config, slot: str, m: catalogue.Model) -> str:
    """'' when the model can do this job, else why not."""
    if m.kind not in KINDS.get(slot, ()):
        if m.kind == "decision":
            return "A decision model only picks from a list: it can be the clicker, not the planner."
        return "This model does another kind of job."
    if slot == "grounder":
        if not m.vision:
            return "It can't see screenshots."
        if cfg.model_info(m.provider, m.id).coords == "none":
            return POINT_FIRST
    if m.kind == "decision" and m.provider != "openrouter":
        return "Decision models work through OpenRouter only."
    return ""


def offers(cfg: Config, slot: str, cat: catalogue.Catalogue) -> list[catalogue.Model]:
    """Every model that can be chosen for a slot, with the ones no list has: Whisper on this computer, the system's
    voices, and the chat models Jester already uses to hear you."""
    kinds = KINDS.get(slot, ())
    out = [m for m in cat.models if m.kind in kinds]
    if slot == "stt":
        from . import voice
        for mid in voice.OPENROUTER_VOICE:
            if (m := cat.get(f"openrouter:{mid}")) is not None:
                out.append(replace(m, kind="stt"))
        out.append(catalogue.Model("local", "vosk-en", "English on this computer", "Vosk", "stt", local=True, free=True, open=True,
                                   description="Runs on this computer; your audio never leaves it. English only, and it makes more mistakes "
                                               "than an online model. Downloads about 40 MB the first time."))
        for size, mb in LOCAL_STT_MB.items():
            out.append(catalogue.Model("local", size, f"Whisper {size}", "OpenAI", "stt", local=True, free=True, open=True,
                                       description=f"Runs on this computer; your audio never leaves it. Downloads about "
                                                   f"{mb} MB the first time."))
    if slot == "tts":
        out.append(catalogue.Model(*SYSTEM_VOICE.split(":"), "System voice", "This computer", "tts",
                                   local=True, free=True, description="Free and instant; nothing is sent anywhere."))
    return [m for m in out if cfg.allows(m.provider)]


def replacements(cfg: Config, slot: str, without: str, cat: catalogue.Catalogue) -> list[tuple[str, str]]:
    """What could take over a slot when a provider's key goes: (ref, text), the best first. '' = needs no change."""
    left = [r for r in chain(cfg, slot) if split_ref(r)[0] != without and reachable(cfg, r)]
    out = [("", f"{display(left[0])} (your next fallback)")] if left else []
    if slot == "clicker" and not left:
        out.append(("", "No clicker: the planner picks"))
    if slot == "tts":
        out += [(SYSTEM_VOICE, "System voice")] if SYSTEM_VOICE not in left[:1] else []
    more = [m for m in offers(cfg, slot, cat) if m.provider != without and m.ref not in left and m.ref != SYSTEM_VOICE
            and not accepts(cfg, slot, m) and reachable(cfg, m.ref)]
    out += [(m.ref, f"{m.name or m.id} ({catalogue.provider_name(m.provider, cfg.providers.get(m.provider))})")
            for m in catalogue.sort(more, "value")[:40]]
    return out


# ---------------------------------------------------------------- choosing

def _default_chain(cfg: Config, role: str) -> list[str]:
    return list(jconfig.profiles()[cfg.profile].get("roles", {}).get(role) or [])


def _with(ref: str, old: list[str], preset: list[str]) -> list[str]:
    """The choice first, then the fallbacks: your own if you edited them, else the preset's."""
    untouched = bool(old) and old == list(dict.fromkeys([old[0], *preset]))
    rest = preset if untouched or not old else old[1:]
    return list(dict.fromkeys([ref, *rest]))[:MAX_CHAIN]


def choose(cfg: Config, slot: str, ref: str, path: str | Path | None = None) -> Path:
    """Put a model at the front of a slot and save it. Raises ValueError when it can't do the job."""
    if not cfg.allows(split_ref(ref)[0]):
        raise ValueError("You chose one provider for everything. Choose models one by one first, in Settings → Providers.")
    cat = catalogue.cached()
    m = next((x for x in offers(cfg, slot, cat) if x.ref == ref), None) or cat.get(ref)
    if m is not None and (why := accepts(cfg, slot, m)):
        raise ValueError(why)
    catalogue.teach_config(cfg, [ref])
    role = ROLE[slot]
    old = list(cfg.roles.get(role) or [])
    if slot == "tts":
        old = [r for r in old if r != SYSTEM_VOICE]
    new = _with(ref, old, _default_chain(cfg, role))
    if slot == "tts" and ref != SYSTEM_VOICE:
        new = [r for r in new if r != SYSTEM_VOICE][:MAX_CHAIN - 1] + [SYSTEM_VOICE]
    return set_chain(cfg, slot, new, path)


def choose_everything(cfg: Config, ref: str, path: str | Path | None = None) -> tuple[Path, list[str]]:
    """One model for clicking, planning and finding positions. Returns (config file, the jobs it can't do)."""
    m = catalogue.cached().get(ref)
    p = choose(cfg, "planner", ref, path)
    skipped = []
    for slot in ("clicker", "grounder"):
        if m is not None and accepts(cfg, slot, m):
            skipped.append(slot)
            continue
        p = choose(jconfig.load(p), slot, ref, p)
    return p, skipped


def set_chain(cfg: Config, slot: str, refs: list[str], path: str | Path | None = None) -> Path:
    """Save a slot's whole ordered list. Empty: off (the clicker's work then goes to the planner)."""
    path = path or cfg.source or None
    if slot == "planner" and not refs:
        raise ValueError("The planner can't be off: Jester needs one model that plans.")
    if slot == "tts" and not refs:
        return onboard.save_values("voice", {"speak": "never"}, path)
    values: dict[str, list[str] | None] = {ROLE[slot]: refs}
    if slot == "clicker":
        # with a screenshot in the request only models that can see it are used; without any, the plain list is sent
        values["chooser_vision"] = [r for r in refs if cfg.model_info(*split_ref(r)).vision]
    if slot in ("clicker", "planner", "grounder"):
        for role, v in list(values.items()):
            if v == _default_chain(cfg, role):
                values[role] = None               # the preset's own list needs no line in config.toml
    p = onboard.save_roles(values, path)
    if slot == "tts" and str((cfg.voice or {}).get("speak", "auto")).lower() == "never":
        p = onboard.save_values("voice", {"speak": "auto"}, p)
    return p


def uses_of(cfg: Config, pid: str) -> dict[str, list[str]]:
    """The slots that use a provider, with its models there (asked before its key is removed)."""
    out: dict[str, list[str]] = {}
    for s in SLOTS:
        mine = [r for r in chain(cfg, s) if r.split(":", 1)[0] == pid]
        if mine:
            out[s] = mine
    return out


# ---------------------------------------------------------------- presets

def _presets_file() -> Path:
    return jconfig.config_dir() / "presets.json"


def saved_presets() -> dict[str, dict[str, Any]]:
    try:
        doc = json.loads(_presets_file().read_text(encoding="utf-8"))
        return {str(k): v for k, v in doc.items() if isinstance(v, dict) and isinstance(v.get("roles"), dict)}
    except (OSError, ValueError):
        return {}


def _mine(cfg: Config) -> dict[str, list[str]]:
    return {r: list(cfg.roles.get(r) or []) for r in PRESET_ROLES}


def _clean(cfg: Config) -> bool:
    """A "clean" preset is the whole set-up: changing its speech model or a slot's settings makes it your own mix."""
    prof = jconfig.profiles()[cfg.profile]
    return not prof.get("clean") or (list(cfg.roles.get("stt") or []) == list(prof["speech"])
                                     and not any(cfg.slots.get(s) for s in CLEAN_SLOTS)
                                     and cfg.planner.get("reasoning_effort", "off") == "off")


def current_preset(cfg: Config) -> str:
    """"instant", the name of a mix you saved, or "Custom" when the slots match neither."""
    mine = _mine(cfg)
    if mine == {r: _default_chain(cfg, r) for r in PRESET_ROLES}:
        return cfg.profile if _clean(cfg) else "Custom"
    for name, p in saved_presets().items():
        if {r: list(p["roles"].get(r) or []) for r in PRESET_ROLES} == mine:
            return name
    return "Custom"


def preset_label(name: str) -> str:
    what = PRESET_WHAT.get(name)
    return f"{PRESET_NAMES.get(name, name)}: {what}" if what else PRESET_NAMES.get(name, name)


def save_preset(cfg: Config, name: str) -> None:
    """Keep the clicker, planner and pixel finder of now under a name."""
    name = " ".join(name.split())[:40]
    if not name or name == "Custom" or name in jconfig.profiles() or name in PRESET_NAMES.values():
        raise ValueError("Choose another name.")
    doc = saved_presets()
    doc[name] = {"profile": cfg.profile, "roles": _mine(cfg)}
    _write_presets(doc)


def delete_preset(name: str) -> None:
    doc = saved_presets()
    if doc.pop(name, None) is not None:
        _write_presets(doc)


def _write_presets(doc: dict[str, Any]) -> None:
    f = _presets_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")


def use_preset(cfg: Config, name: str, path: str | Path | None = None) -> Path:
    """Fill the slots from a preset. The voice slots stay as they are, unless the preset is a "clean" one."""
    path = path or cfg.source or None
    if name in jconfig.profiles():
        prof = jconfig.profiles()[name]
        p = onboard.save_profile(name, path)
        if not prof.get("clean"):
            return onboard.save_roles({r: None for r in PRESET_ROLES}, p)
        for s in CLEAN_SLOTS:
            if cfg.slots.get(s):
                onboard.save_values(f"slots.{s}", {k: None for k in cfg.slots[s]}, p)
        if cfg.planner.get("reasoning_effort", "off") != "off":
            onboard.save_values("planner", {"reasoning_effort": None}, p)
        return onboard.save_roles({**{r: None for r in PRESET_ROLES}, "stt": list(prof["speech"])}, p)
    mix = saved_presets().get(name)
    if mix is None:
        raise ValueError(f"unknown preset {name!r}")
    base = mix.get("profile") if mix.get("profile") in jconfig.profiles() else jconfig.DEFAULT_PROFILE
    p = onboard.save_profile(base, path)
    own = jconfig.profiles()[base].get("roles", {})
    roles = {r: list(mix["roles"].get(r) or []) for r in PRESET_ROLES}
    return onboard.save_roles({r: (None if v == list(own.get(r) or []) else v) for r, v in roles.items()}, p)


# ---------------------------------------------------------------- what really ran

def ran(usage: UsageTracker, voice_uses: list[Any] | None = None) -> list[dict[str, Any]]:
    """What each model did in a task, from the replies: one dict per job and model, in the order of the slots."""
    rows = []
    for r in [*usage.ran.values(), *(voice_uses or [])]:
        rows.append({"slot": OF_ROLE.get(r.role, r.role), "model": f"{r.provider}:{r.model}",
                     "asked": f"{r.provider}:{r.asked}", "calls": r.calls, "tokens_in": r.tokens_in,
                     "tokens_out": r.tokens_out, "thinking": r.reasoning_tokens, "cost_usd": r.cost_usd,
                     "unknown_cost": r.unknown_cost, "hosts": list(r.hosts), "instead_of": dict(r.instead_of)})
    did = {row["model"] for row in rows}
    for row in rows:
        if row["slot"] == "grounder":   # each of its models is asked on its own, so the misses are kept here
            row["instead_of"] |= {k: v for k, v in usage.failed.get("grounder", {}).items() if k not in did}
    answered = {r.role for r in usage.ran.values()}
    for role, why in usage.failed.items():
        if role not in answered and role in OF_ROLE:
            rows.append({"slot": OF_ROLE[role], "model": "", "asked": "", "calls": 0, "tokens_in": 0, "tokens_out": 0,
                         "thinking": 0, "cost_usd": 0.0, "unknown_cost": False, "hosts": [], "instead_of": dict(why)})
    order = {s: i for i, s in enumerate(SLOTS)}
    return sorted(rows, key=lambda x: (order.get(x["slot"], 99), -x["calls"]))


def _why(outcome: str) -> str:
    low = outcome.lower()
    for words, text in ((("no key", "skipped: no key"), "no key"), (("rate limit", "cooling"), "busy (rate limit)"),
                        (("timed out",), "timed out"), (("authentication", "401", "403"), "key refused"),
                        (("402", "credit"), "no credits"), (("connection failed",), "not reachable")):
        if any(w in low for w in words):
            return text
    return " ".join(outcome.split())[:60]


def ran_lines(rows: list[dict[str, Any]]) -> list[str]:
    """One line per model: "Planner: Qwen4 35B A3B · 3 calls · 9.1k tokens · $0.0004"."""
    out = []
    for r in rows:
        title = TITLES.get(r["slot"], r["slot"].capitalize())
        missed = ", ".join(f"{display(ref)}: {_why(why)}" for ref, why in r["instead_of"].items())
        if not r["calls"]:
            then = ", so the planner picked" if r["slot"] == "clicker" else ""
            out.append(f"{title}: didn't answer ({missed}){then}")
            continue
        n = r["tokens_in"] + r["tokens_out"]
        tokens = f" · {n / 1000:.1f}k tokens" if n >= 1000 else f" · {n} tokens" if n else ""
        cost = "cost unknown" if r["unknown_cost"] and not r["cost_usd"] else f"${r['cost_usd']:.4f}"
        text = f"{title}: {display(r['model'])} · {r['calls']} call{'s' if r['calls'] != 1 else ''}{tokens} · {cost}"
        if r["thinking"]:
            text += f" · {r['thinking']} thinking tokens"
        if missed:
            text += f" · fallback, because {missed}"
        out.append(text)
    return out


# ---------------------------------------------------------------- the last task, for the Models page

def _last_file() -> Path:
    from .paths import data_dir
    return data_dir() / "last-models.json"


def keep_last(rows: list[dict[str, Any]]) -> None:
    try:
        f = _last_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rows), encoding="utf-8")
    except OSError:
        log.debug("couldn't save the models of the last task", exc_info=True)


def last() -> list[dict[str, Any]] | None:
    """The models of the last task (None: no task yet; []: it needed no model)."""
    try:
        rows = json.loads(_last_file().read_text(encoding="utf-8"))
        return [r for r in rows if isinstance(r, dict) and "slot" in r]
    except (OSError, ValueError, TypeError):
        return None


def data_routes(cfg: Config) -> str:
    """Display configured destinations, including fallbacks. Never show endpoint URLs or credentials."""
    import ipaddress
    from urllib.parse import urlsplit

    def endpoint(ref: str) -> str:
        if ":" not in ref:
            return "invalid model reference"
        pid, _ = split_ref(ref)
        if pid == "system":
            return "system voice"
        if pid == "local":
            return "local decoder"
        provider = cfg.providers.get(pid, {})
        try:
            host = urlsplit(provider.get("base_url") or "").hostname
            if host and (host == "localhost" or ipaddress.ip_address(host).is_loopback):
                return "local server"
        except ValueError:
            pass
        return "external or unverified"

    def routes(refs: list[str]) -> str:
        return " → ".join(dict.fromkeys(endpoint(r) for r in refs if r)) or "off"

    screen = [ref for role in ("planner", "chooser", "chooser_vision", "grounder") for ref in cfg.roles.get(role, [])]
    extra = [cfg.browser.get(key, "") for key in ("coordinator_model", "research_model")]
    cap = jconfig.limit(cfg.limits, "max_cost_usd")
    budget = "No task spending limit" if cap is None else (f"Task limit ${cap:g}" if cap else "Free models only")
    parts = [f"Screen and instructions · {routes(screen)}", f"Speech · {routes(chain(cfg, 'stt'))}",
             f"Replies · {routes(chain(cfg, 'tts'))}"]
    if any(extra):
        parts.append(f"Research overrides · {routes(extra)}")
    return "   |   ".join([*parts, budget])
