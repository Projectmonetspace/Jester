"""One provider for everything: what it can do for Jester, which of its models do it, and who then gets what.

"Use ChatGPT for all supported features" puts that provider's models in every job it can do, sets `safety.only_company`, and keeps what
you had, so that you can go back. From then on nothing is sent to another provider: the lists are cut to it when the settings are read,
and the router refuses any other (router.build_provider). What it can't do is said, with what could do it here instead.

What a provider can do is what its own documents say and what Jester has an adapter for; a plan isn't taken for more than that.
"""
from __future__ import annotations

import contextlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import catalogue, onboard, slots, voice
from .config import RESEARCH_KEYS, Config, config_dir, default_path, profiles, split_ref

DICTATION = voice.DICTATION
ROLES = ("chooser", "chooser_vision", "planner", "grounder", "stt", "tts")
# One model plans, looks, researches, coordinates and runs the helpers: these jobs all ask the planner's list.
JOBS = (("plan", "Planning"), ("see", "Understanding the screen"), ("point", "Finding a spot in a picture"), ("research", "Research"),
        ("coordinate", "Coordinating several tasks"), ("helpers", "Helpers"), ("hear", "Hearing you"), ("speak", "Reading replies aloud"),
        ("realtime", "Realtime voice"))
_ODD = re.compile(r"audio|realtime|search|instruct|codex|computer|live|embed|tts|transcri|robotics|-pro\b|deep-research", re.I)
LIMITS = "https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations"
# What a provider's own documents leave out, in its own row. Read on 2027-01-01.
SPEECH_WHY = {"chatgpt": "OpenAI doesn't include speech recognition, speech or realtime voice when another app uses your ChatGPT plan.",
              "anthropic": "Claude has no speech models."}
_HERE = "This provider has no speech model that Jester can use."


@dataclass
class Part:
    job: str
    title: str
    ref: str = ""                # what does it: one of the provider's models, or something on this computer
    why: str = ""                # why the provider doesn't
    others: list[tuple[str, str]] = field(default_factory=list)      # (model, in words) to choose from

    @property
    def here(self) -> bool:
        return split_ref(self.ref)[0] in ("local", "system") if self.ref else False

    def said(self, cfg: Config) -> str:
        if self.job == "realtime":
            return self.why
        name = f"{slots.display(self.ref)}{', on this computer' if self.ref == slots.SYSTEM_VOICE else ''}" if self.ref else "Off"
        return f"{name}. {self.why}" if self.why else name


def active(cfg: Config) -> str:
    return str((cfg.safety or {}).get("only_company") or "")


def able(cfg: Config, pid: str) -> bool:
    """Can this provider do at least the planning, now? Its key or sign-in is here."""
    p = cfg.providers.get(pid)
    return p is not None and pid not in ("sarvam", "fake") and slots.reachable(_free(cfg), f"{pid}:x")


def _free(cfg: Config) -> Config:
    from dataclasses import replace
    return replace(cfg, safety={**cfg.safety, "only_company": ""}) if active(cfg) else cfg


def planners(cfg: Config, pid: str, cat: catalogue.Catalogue) -> list[catalogue.Model]:
    """Its models that can plan and see the screen, the suggested one first."""
    mine = [m for m in cat.models if m.provider == pid and m.kind == "chat" and not _ODD.search(m.id)]
    seeing = [m for m in mine if m.vision] or mine
    if pid == "chatgpt":
        return seeing                                    # OpenAI sends them in its order for this account
    known = [r for p in ("instant", "fast-cheap", "max-quality", "local-free") for r in profiles().get(p, {}).get("roles", {}).get("planner") or []]
    first = [f"{pid}:{cfg.resolve_model(pid, m)}" for q, m in map(split_ref, known) if q == pid]
    return sorted(seeing, key=lambda m: (first.index(m.ref) if m.ref in first else len(first), -(m.created or 0), m.name.lower()))


def parts(cfg: Config, pid: str, cat: catalogue.Catalogue | None = None, planner: str = "", hear: str | None = None) -> list[Part]:
    """What each job would use. planner, hear: what you picked instead of the suggestion ("" for hear: off)."""
    cat, cfg = cat or catalogue.cached(), _free(cfg)
    name = catalogue.provider_name(pid, cfg.providers.get(pid))
    able = planners(cfg, pid, cat)
    ref = planner or (able[0].ref if able else "")
    m = cat.get(ref)
    info = cfg.model_info(*split_ref(ref)) if ref else None
    sees = bool(m.vision if m is not None else info and info.vision)
    choose = [(x.ref, x.name or x.id) for x in able[:60]]
    none = "" if ref else f"{name}'s models couldn't be listed yet. Press Test beside it."
    words = "" if sees or not ref else "It gets the words on the screen, not a picture: it can't see one."
    point, why = ref, ""
    if info is None or not sees or info.coords == "none":
        point = next((x.ref for x in able if cfg.model_info(x.provider, x.id).coords != "none"), "")
        if not point:
            why = ("Jester uses what apps list: buttons, fields and links. How this provider's models name a spot isn't known yet; "
                   "“Test where it points” in Models finds out." if ref else none)
    heard, hears, no = _hearing(cfg, pid, cat, name)
    chosen = hear if hear is not None else heard
    spoken = [r for r in cfg.roles.get("tts") or [] if split_ref(r)[0] == pid]
    return [Part("plan", "Planning", ref, none, choose), Part("see", "Understanding the screen", ref, none or words), Part("point", "Finding a spot in a picture", point, why),
            *(Part(j, t, ref, none) for j, t in JOBS[3:6]),
            Part("hear", "Hearing you", chosen, no, hears),
            Part("speak", "Reading replies aloud", spoken[0] if spoken else slots.SYSTEM_VOICE, "" if spoken or pid == "openrouter" else SPEECH_WHY.get(pid, "")),
            Part("realtime", "Realtime voice", "", (SPEECH_WHY["chatgpt"] + " " if pid == "chatgpt" else "") + "Jester itself has none with any provider: you speak, it acts, and it can answer aloud.")]


def _hearing(cfg: Config, pid: str, cat: catalogue.Catalogue, name: str) -> tuple[str, list[tuple[str, str]], str]:
    """(the suggestion, what there is, why it isn't the provider itself)."""
    from .wake import lib_path
    own = [m.ref for m in cat.models if m.provider == pid and m.kind == "stt"]
    if pid in voice.DEFAULT_MODELS:
        own = [f"{pid}:{cfg.resolve_model(pid, x)}" for x in voice.DEFAULT_MODELS[pid]] + own
    out = [(r, slots.display(r)) for r in dict.fromkeys(own)]
    mine = [f"local:{(cfg.voice or {}).get('local_model', 'base')}"] if voice.local_available() else []
    if lib_path() is not None:
        mine.append(DICTATION)
    out += [(r, slots.display(r) + ("" if voice.local_ready(r) else " (40 MB, once)")) for r in mine]
    out.append(("", "Off: type instead"))
    why = "" if own else SPEECH_WHY.get(pid, _HERE) if pid != "ollama" else ""
    return (own or mine or [""])[0], out, why


def use(cfg: Config, pid: str, cat: catalogue.Catalogue | None = None, planner: str = "", hear: str | None = None) -> Path:
    """Give every job to this provider, and nothing to any other. What you had is kept for back()."""
    cat = cat or catalogue.cached()
    cfg = _free(cfg)
    got = {p.job: p for p in parts(cfg, pid, cat, planner, hear)}
    ref = got["plan"].ref
    if not ref:
        raise ValueError(got["plan"].why)
    catalogue.teach_config(cfg, [ref, got["point"].ref] if got["point"].ref else [ref], cat)
    chain = [ref, *(m.ref for m in planners(cfg, pid, cat) if m.ref != ref)][:3 if pid in ("openrouter", "gemini") else 2]
    path = Path(cfg.source) if cfg.source else default_path()
    if not active(cfg) and _raw(path).get("safety", {}).get("only_company", "") == "":
        _keep(path)
    stt = got["hear"].ref
    hears = [] if not stt else [r for r, _ in got["hear"].others if r and split_ref(r)[0] == split_ref(stt)[0]] if split_ref(stt)[0] == pid and hear is None else [stt]
    tts = got["speak"].ref
    return onboard.save_tables({
        "roles": {"planner": chain, "grounder": [got["point"].ref] if got["point"].ref else [], "chooser": [], "chooser_vision": [], "stt": hears,
                  "tts": [tts] if tts != slots.SYSTEM_VOICE else None},
        "browser": {k: None for k in RESEARCH_KEYS},
        "safety": {"only_company": pid}}, path)


# ---------------------------------------------------------------- what you had before

def _file() -> Path:
    return config_dir() / "before-one-provider.json"


def _raw(path: Path) -> dict[str, Any]:
    with contextlib.suppress(OSError, tomllib.TOMLDecodeError):
        return tomllib.loads(path.read_text(encoding="utf-8"))
    return {}


def _keep(path: Path) -> None:
    doc = _raw(path)
    roles, browser = doc.get("roles") or {}, doc.get("browser") or {}
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"roles": {r: roles.get(r) for r in ROLES}, "browser": {k: browser.get(k) for k in RESEARCH_KEYS}}, indent=1), encoding="utf-8")


def back(cfg: Config, keep: bool = False) -> Path:
    """Choose models one by one again: your lists as they were before, or (keep) as they are now, without the lock."""
    had: dict[str, Any] = {}
    if not keep:
        with contextlib.suppress(OSError, ValueError):
            had = json.loads(_file().read_text(encoding="utf-8"))
    tables: dict[str, dict[str, Any]] = {"safety": {"only_company": None}}
    if isinstance(had.get("roles"), dict):
        tables["roles"] = {r: had["roles"].get(r) for r in ROLES}
        tables["browser"] = {k: (had.get("browser") or {}).get(k) for k in RESEARCH_KEYS}
    p = onboard.save_tables(tables, cfg.source or None)
    if not keep:
        _file().unlink(missing_ok=True)
    return p


def charges(cfg: Config, pid: str) -> str:
    """Whether using it may cost something, in one sentence."""
    p = cfg.providers.get(pid) or {}
    name = catalogue.provider_name(pid, p)
    if pid == "chatgpt":
        return "Counts towards your ChatGPT plan's limits. If you have bought credits there, OpenAI may use them after that."
    if pid in ("local", "system") or p.get("local"):
        return "Costs nothing."
    if p.get("free_tier"):
        return f"{name} may charge your account for it, beyond what it gives for free."
    return f"{name} charges your account for what is used."
