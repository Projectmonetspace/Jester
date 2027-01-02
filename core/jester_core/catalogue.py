"""Every model you could use, for the picker: loaded with free list calls only, kept on disk for a day.

Nothing here ever asks a model to answer, so opening, refreshing, searching and sorting cost nothing. Sources:
- OpenRouter's public list (GET /models; decision, speech-to-text and text-to-speech models by output_modalities).
- The same list in OpenRouter's own orders (speed, latency, intelligence, popularity): a model's place in it is
  its rank. Models OpenRouter has no figures for come last there in plain id order; they get no rank.
- Ollama's installed models (GET /api/tags) and the list of any other provider with a saved key.

A missing score stays missing ("not rated"), and a router with no price of its own is "price varies": neither is
ever guessed, called cheapest or called free. The view functions at the end (tabs, chips, sorting) are pure.
"""

from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, fields
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import httpx

from . import picks, reasoning, spec
from .config import Config, cache_path, expand_url
from .secrets import get_secret, redact, secret_source

log = logging.getLogger(__name__)

OPENROUTER = picks.BASE_URL
CACHE_S = 24 * 3600
CACHE_VERSION = 1
SORTS = {"speed": "throughput-high-to-low", "latency": "latency-low-to-high",
         "intelligence": "intelligence-high-to-low", "popularity": "most-popular"}
KINDS = {"chat": "", "decision": "decisions", "stt": "transcription", "tts": "speech"}  # kind -> output_modalities
FRONTIER_TOP = 30


@dataclass
class Model:
    """One row of the picker."""

    provider: str
    id: str
    name: str = ""
    maker: str = ""
    kind: str = "chat"                 # chat | decision | stt | tts
    description: str = ""
    created: int = 0
    context: int | None = None
    expires: str = ""                  # the day it is retired, if one is set
    price_in: float | None = None      # USD per token (stt: per second, tts: per character, when the unit is clear)
    price_out: float | None = None
    price_request: float = 0.0         # USD added to every call
    varies: bool = False               # a router: its price depends on the model it picks
    free: bool = False
    open: bool = False                 # open weights
    hf_id: str = ""
    vision: bool = False
    json: bool = False
    reasoning: dict[str, Any] = field(default_factory=dict)
    intelligence: float | None = None  # Artificial Analysis index; None: not rated
    ranks: dict[str, int] = field(default_factory=dict)  # speed, latency, intelligence, popularity: 1 = best
    voices: list[str] = field(default_factory=list)
    local: bool = False

    @property
    def ref(self) -> str:
        return f"{self.provider}:{self.id}"

    @property
    def thinks(self) -> bool:
        return bool(self.reasoning) and (bool(self.reasoning.get("mandatory"))
                                         or bool(self.reasoning.get("default_enabled")))

    @property
    def can_be_quiet(self) -> bool:
        """It doesn't think, or thinking can be turned off."""
        return not self.reasoning.get("mandatory")


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def split_name(name: str, mid: str) -> tuple[str, str]:
    """("Qwen: Qwen4 35B A3B", "qwen/qwen4-35b-a3b") -> ("Qwen", "Qwen4 35B A3B")."""
    maker, sep, rest = name.partition(": ")
    if sep and rest.strip():
        return maker.strip(), rest.strip()
    return (mid.lstrip("~").split("/", 1)[0] if "/" in mid else ""), name or mid


def from_openrouter(m: dict[str, Any], kind: str = "chat") -> Model | None:
    mid = str(m.get("id") or "")
    if not mid:
        return None
    served = m.get("endpoints")
    if isinstance(served, list) and served and all("batch" in str(e) for e in served):
        return None                     # answers hours later: can't drive a screen
    price = {k: _num(v) for k, v in (m.get("pricing") or {}).items() if k != "overrides"}
    pin, pout = price.get("prompt"), price.get("completion")
    varies = any(v is not None and v < 0 for v in price.values())
    arch = m.get("architecture") or {}
    maker, name = split_name(str(m.get("name") or mid), mid)
    rating = ((m.get("benchmarks") or {}).get("artificial_analysis") or {}).get("intelligence_index")
    params = set(m.get("supported_parameters") or [])
    known = pin is not None and pout is not None
    return Model(
        provider="openrouter", id=mid, name=name, maker=maker, kind=kind,
        description=str(m.get("description") or ""), created=int(m.get("created") or 0),
        context=int(m["context_length"]) if m.get("context_length") else None,
        expires=str(m.get("expiration_date") or "")[:10],
        price_in=None if varies else pin, price_out=None if varies else pout,
        price_request=max(0.0, price.get("request") or 0.0), varies=varies,
        free=not varies and (mid.endswith(":free") or (known and not any(price.values()))),
        open=bool(m.get("is_open_weight")), hf_id=str(m.get("hugging_face_id") or ""),
        vision="image" in (arch.get("input_modalities") or []),
        json=bool(params & {"response_format", "structured_outputs"}),
        reasoning=dict(m.get("reasoning") or {}), intelligence=_num(rating),
        voices=[str(v) for v in m.get("supported_voices") or []])


def ranks(order: list[str]) -> dict[str, int]:
    """Place in one of OpenRouter's sorted lists. Models it has no figures for are put last in id order, so the
    longest run in id order at the end is left without a rank."""
    keys = [tuple(i.partition(":")) for i in order]
    end = len(keys) - 1
    while end > 0 and keys[end - 1] <= keys[end]:
        end -= 1
    return {mid: n + 1 for n, mid in enumerate(order[:max(0, end)])}


# ---------------------------------------------------------------- loading (GET requests only)

def _get(client: httpx.Client, url: str, params: dict[str, str] | None = None,
         headers: dict[str, str] | None = None) -> Any:
    r = client.get(url, params=params, headers=headers or {}, timeout=30)
    r.raise_for_status()
    return r.json()


def _items(data: Any) -> list[dict[str, Any]]:
    rows = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
    return [m for m in rows or [] if isinstance(m, dict)]


def load_openrouter(client: httpx.Client) -> list[Model]:
    """All of OpenRouter's lists, side by side. Only the main list must arrive; the others add to it."""
    import httpx
    url = f"{OPENROUTER}/models"
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        lists = {k: pool.submit(_get, client, url, {"output_modalities": v} if v else None) for k, v in KINDS.items()}
        orders = {k: pool.submit(_get, client, url, {"sort": v}) for k, v in SORTS.items()}
        chat = _items(lists["chat"].result())
        out: dict[str, Model] = {}
        for kind, job in lists.items():
            try:
                rows = chat if kind == "chat" else _items(job.result())
            except (httpx.HTTPError, ValueError) as e:
                log.info("couldn't load the %s list: %s", kind, type(e).__name__)
                continue
            for m in rows:
                made = from_openrouter(m, kind)
                if made is not None:
                    out.setdefault(made.id, made)
        for name, job in orders.items():
            try:
                places = ranks([str(m.get("id")) for m in _items(job.result())])
            except (httpx.HTTPError, ValueError) as e:
                log.info("couldn't load the %s order: %s", name, type(e).__name__)
                continue
            for mid, n in places.items():
                if mid in out and (name != "intelligence" or out[mid].intelligence is not None):
                    out[mid].ranks[name] = n
    reasoning.remember(chat)
    return list(out.values())


def load_ollama(cfg: Config, client: httpx.Client) -> list[Model]:
    base = expand_url(str((cfg.providers.get("ollama") or {}).get("base_url") or "")).rstrip("/").removesuffix("/v1")
    if not base:
        return []
    out = []
    for m in _items(_get(client, f"{base}/api/tags")):
        mid = str(m.get("model") or m.get("name") or "")
        if not mid:
            continue
        info = cfg.model_info("ollama", mid)
        d = m.get("details") or {}
        size = _num(m.get("size")) or 0
        words = [str(d.get("parameter_size") or ""), str(d.get("quantization_level") or ""),
                 f"{size / 1e9:.1f} GB on disk" if size else ""]
        caps = m.get("capabilities") or []
        out.append(Model("ollama", mid, name=mid, maker="On this computer", price_in=0.0, price_out=0.0, free=True,
                         open=True, local=True, json=True, vision=("vision" in caps) if caps else info.vision,
                         description="Installed in Ollama. " + ", ".join(w for w in words if w)))
    return out


def load_provider(cfg: Config, pid: str, client: httpx.Client, key: str = "") -> list[Model]:
    """The models of another provider you saved a key for. Most lists carry only ids: what is unknown stays so."""
    p = cfg.providers[pid]
    key = "" if p.get("kind") == "responses" else key or get_secret(p.get("key_env")) or ""
    base, kind = expand_url(str(p.get("base_url") or "")).rstrip("/"), p.get("kind", "openai")
    headers: dict[str, str] = {str(k): str(v) for k, v in (p.get("headers") or {}).items()}
    if kind == "gemini":
        headers["x-goog-api-key"] = key or ""
        rows = _items(_get(client, f"{base}/models", {"pageSize": "200"}, headers))
        rows = [{**m, "id": str(m.get("name", "")).removeprefix("models/"), "name": m.get("displayName")}
                for m in rows if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    elif kind == "responses":
        from . import sign_in
        from .providers.responses import models
        try:
            rows = models(client, base, sign_in.token(client))
        except sign_in.SignInError as e:
            raise ValueError(str(e)) from None
    elif kind == "anthropic":
        headers |= {"x-api-key": key or "", "anthropic-version": "2023-06-01"}
        rows = [{**m, "name": m.get("display_name")} for m in
                _items(_get(client, f"{base}/v1/models", {"limit": "200"}, headers))]
    else:
        if key:
            headers["Authorization"] = f"Bearer {key}"
        rows = _items(_get(client, f"{base}/models", None, headers))
    label = provider_name(pid, p)
    out = []
    for m in rows:
        mid = str(m.get("id") or "")
        if not mid or re.search(r"embed|rerank|moderation|guard|image|dall-e|veo|imagen|sora", mid.lower()):
            continue
        low = mid.lower()
        what = ("stt" if re.search(r"whisper|transcri|\basr\b|-stt", low) else
                "tts" if re.search(r"\btts\b|-tts|playai|orpheus", low) else "chat")
        info = cfg.model_info(pid, mid)
        pin, pout = info.price_for()
        free = bool(info.free or p.get("local")) and kind != "responses"
        out.append(Model(pid, mid, name=str(m.get("name") or mid), maker=label, kind=what,
                         description=str(m.get("description") or ""),
                         created=int(_num(m.get("created")) or 0),
                         context=int(_num(m.get("inputTokenLimit") or m.get("context_window")
                                          or m.get("context_length")) or 0) or None,
                         price_in=None if pin is None or what != "chat" else pin / 1e6,
                         price_out=None if pout is None or what != "chat" else pout / 1e6, free=free,
                         vision=info.vision, json=info.json_mode or kind == "gemini", local=bool(p.get("local"))))
    return out


def provider_name(pid: str, p: dict[str, Any] | None = None) -> str:
    names = {"openrouter": "OpenRouter", "chatgpt": "ChatGPT", "openai": "OpenAI", "xai": "xAI", "deepseek": "DeepSeek", "nvidia": "NVIDIA",
             "github": "GitHub Models", "sarvam": "Sarvam", "huggingface": "Hugging Face", "sambanova": "SambaNova", "lmstudio": "LM Studio"}
    return str((p or {}).get("label") or names.get(pid) or pid.replace("-", " ").replace("_", " ").title())


@dataclass
class Catalogue:
    models: list[Model] = field(default_factory=list)
    fetched_at: float = 0.0
    problems: dict[str, str] = field(default_factory=dict)   # source -> why it couldn't be loaded

    def get(self, ref: str) -> Model | None:
        return self._index().get(ref)

    def _index(self) -> dict[str, Model]:
        idx = self.__dict__.get("_idx")
        if idx is None or len(idx) != len(self.models):
            idx = self.__dict__["_idx"] = {m.ref: m for m in self.models}
        return idx

    def stale(self, now: float | None = None) -> bool:
        return (now or time.time()) - self.fetched_at >= CACHE_S


def _file() -> Any:
    from .paths import data_dir
    return data_dir() / "model-catalogue.json"


_mem_lock = threading.Lock()
_mem: tuple[str, float, Catalogue] | None = None


def _stamp(f: Any) -> float:
    try:
        return float(f.stat().st_mtime)
    except OSError:
        return 0.0


def cached() -> Catalogue:
    """What is on disk (empty when nothing is). Never touches the network."""
    global _mem
    f = _file()
    stamp = _stamp(f)
    with _mem_lock:
        if _mem is not None and _mem[:2] == (str(f), stamp):
            return _mem[2]
    if not stamp:
        return Catalogue()
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
        if doc.get("version") != CACHE_VERSION:
            return Catalogue()
        names = {x.name for x in fields(Model)}
        cat = Catalogue([Model(**{k: v for k, v in m.items() if k in names}) for m in doc["models"]],
                        float(doc["fetched_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return Catalogue()
    with _mem_lock:
        _mem = (str(f), stamp, cat)
    return cat


def refresh(cfg: Config, client: httpx.Client | None = None) -> Catalogue:
    """Load every list again and save it. A source that fails keeps its rows from last time."""
    import httpx
    own = client is None
    from .providers.base import DIRECT_LOCAL
    c = client or httpx.Client(mounts=DIRECT_LOCAL, timeout=30, headers={"User-Agent": "Jester"})
    old = cached()
    jobs: dict[str, Callable[[], list[Model]]] = {"openrouter": lambda: load_openrouter(c),
                                                  "ollama": lambda: load_ollama(cfg, c)}
    used = {r.split(":", 1)[0] for chain in cfg.roles.values() for r in chain or []}
    for pid, p in cfg.providers.items():
        if pid in jobs or pid in ("fake", "sarvam"):     # Sarvam's own list comes with its adapter
            continue
        if pid in ("github", "huggingface") and pid not in used and secret_source(p["key_env"]) == "environment":
            continue                                     # a token set for git or other tools, not given to Jester
        if pid.startswith("custom-") or (p.get("key_env") and get_secret(p["key_env"])):
            jobs[pid] = lambda pid=pid: load_provider(cfg, pid, c)  # type: ignore[misc]
    rows: list[Model] = []
    began = time.monotonic()
    for pid in [pid for pid in jobs if not cfg.allows(pid)]:      # one provider for everything: the others aren't even asked for a list
        del jobs[pid]
        rows += [m for m in old.models if m.provider == pid]
    problems: dict[str, str] = {}
    try:
        with cf.ThreadPoolExecutor(max_workers=4) as pool:
            futs = {pid: pool.submit(job) for pid, job in jobs.items()}
            for pid, f in futs.items():
                try:
                    rows += f.result()
                except Exception as e:  # noqa: BLE001 - whatever one list does, the others must arrive
                    if pid != "ollama":   # Ollama not running is normal
                        problems[pid] = _why(cfg, pid, e)
                        log.info("couldn't list %s: %s", pid, redact(str(e))[:120])
                        rows += [m for m in old.models if m.provider == pid]
    finally:
        if own:
            c.close()
    with _change:
        late = {pid for pid, at in _kept.items() if at > began}        # loaded by itself meanwhile (keep): newer than what is here
        if late:
            rows = [m for m in rows if m.provider not in late] + [m for m in cached().models if m.provider in late]
            problems = {p: why for p, why in problems.items() if p not in late}
        _problems.clear()
        _problems.update(problems)
        at = old.fetched_at if "openrouter" in problems else time.time()  # still old: try again next time
        cat = Catalogue(rows, at, problems)
        if rows:
            _save(cat)
    return cat if rows else Catalogue(old.models, at, problems)


def _why(cfg: Config, pid: str, e: Exception) -> str:
    if (cfg.providers.get(pid) or {}).get("kind") == "responses" and isinstance(e, ValueError):
        return redact(str(e))[:300]                      # NoList and SignInError are words for you already
    code = getattr(getattr(e, "response", None), "status_code", None)
    return "the key was refused" if code in (401, 403) else f"error {code}" if code else "not reachable"


_change = threading.RLock()
_kept: dict[str, float] = {}
_problems: dict[str, str] = {}


def problem(pid: str) -> str:
    """Why this provider's list couldn't be loaded the last time, in words. "": it was, or nobody asked yet."""
    return _problems.get(pid, "")


def keep(pid: str, models: list[Model]) -> Catalogue:
    """One provider's list that was just loaded by itself (Test), put into the catalogue in place of what it had."""
    with _change:
        old = cached()
        cat = Catalogue([m for m in old.models if m.provider != pid] + models, old.fetched_at)
        _kept[pid] = time.monotonic()
        _problems.pop(pid, None)
        _save(cat)
    return cat


def load_again(cfg: Config, pid: str, client: httpx.Client | None = None) -> str:
    """Ask this provider alone for its list, now. "" when it is here, else why not."""
    import httpx

    from .providers.base import DIRECT_LOCAL
    c = client or httpx.Client(mounts=DIRECT_LOCAL, timeout=30, headers={"User-Agent": "Jester"})
    try:
        keep(pid, load_provider(cfg, pid, c))
    except Exception as e:  # noqa: BLE001 - told, never a crash
        _problems[pid] = _why(cfg, pid, e)
        log.info("couldn't list %s: %s", pid, redact(str(e))[:120])
    finally:
        if client is None:
            c.close()
    return problem(pid)


def missing(cfg: Config, cat: Catalogue) -> bool:
    """You are signed in somewhere whose models aren't here. They may have come since, so it is worth asking before a day is over."""
    here = {m.provider for m in cat.models}
    return any(p.get("kind") == "responses" and pid not in here and cfg.allows(pid) and bool(get_secret(p.get("key_env")))
               for pid, p in cfg.providers.items())


def _save(cat: Catalogue) -> None:
    global _mem
    f = _file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": CACHE_VERSION, "fetched_at": cat.fetched_at,
                                   "models": [asdict(m) for m in cat.models]}), encoding="utf-8")
        for wait in (0.05, 0.2, 0.5, None):
            try:
                tmp.replace(f)
                break
            except PermissionError:                      # Windows: another program is reading it just now
                if wait is None:
                    raise
                time.sleep(wait)
    except OSError:
        log.info("couldn't save the model list", exc_info=True)
        with _mem_lock:                                  # what was loaded still counts until Jester closes
            _mem = (str(f), _stamp(f), cat)


def teach_config(cfg: Config, refs: Iterable[str], cat: Catalogue | None = None) -> None:
    """Note what the lists say about the models you chose (images, prices, JSON), so the agent uses them rightly."""
    cat = cat or cached()
    path = cache_path()
    cache = dict(cfg.model_cache)
    for ref in refs:
        m = cat.get(ref)
        if m is None:
            continue
        entry: dict[str, Any] = {"vision": m.vision, "free": m.free, "json_mode": m.json,
                                 "decisions": m.kind == "decision"}
        if m.kind in ("chat", "decision") and m.price_in is not None and m.price_out is not None:
            entry |= {"price_in": m.price_in * 1e6, "price_out": m.price_out * 1e6}
        cache[ref] = {**cache.get(ref, {}), **entry}
    if cache != cfg.model_cache:
        cfg.model_cache = cache
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")


def name_of(provider: str, model: str) -> str:
    """A readable name for a model id: from the saved list, else the id tidied up. Never a fixed text."""
    m = cached().get(f"{provider}:{model}")
    if m is not None and m.name:
        return m.name
    return model.split("/")[-1]


# ---------------------------------------------------------------- figures

def task_cost(m: Model) -> float | None:
    """Estimated USD for a 20-step task, or None when the price is unknown or varies."""
    if m.varies or m.price_in is None or m.price_out is None or m.kind not in ("chat", "decision") or m.provider == "chatgpt":
        return None
    r = picks.rules()
    t = r["decision_tokens"] if m.kind == "decision" else r["step_tokens"]
    return r["task_steps"] * (t["in"] * m.price_in + t["out"] * m.price_out + m.price_request)


def speech_price(m: Model) -> tuple[float, str] | None:
    """(USD, unit) with the unit "per minute of speech" or "per 1,000 characters"; None when it isn't clear.

    OpenRouter gives a bare number: per second of audio, per character or per token depending on the model. A second
    number means tokens, and a figure outside any plausible per-second or per-character price could be per hour."""
    if m.free:
        return 0.0, "per minute of speech" if m.kind == "stt" else "per 1,000 characters"
    if m.varies or m.price_in is None or m.price_out is None:
        return None
    if m.kind == "stt" and m.price_out == 0 and 1e-6 <= m.price_in <= 1e-3:
        return m.price_in * 60, "per minute of speech"
    if m.kind == "tts":
        if m.price_out == 0 and 1e-7 <= m.price_in <= 1e-3:
            return m.price_in * 1000, "per 1,000 characters"
        if m.price_in == 0 and 1e-5 <= m.price_out <= 1e-2:
            return m.price_out * 60, "per minute of speech"
    return None


def money(x: float) -> str:
    return f"${x:.4f}" if x < 0.1 else f"${x:.2f}"


def cost_text(m: Model) -> str:
    if m.varies:
        return "price varies"
    if m.kind in ("stt", "tts"):
        if m.free:
            return "free"
        p = speech_price(m)
        return f"{money(p[0])} {p[1]}" if p else "price unknown"
    if m.local:
        return "free, on this computer"
    if m.free:
        return "free (daily limit)"
    if m.provider == "chatgpt":
        return "in your ChatGPT plan"
    c = task_cost(m)
    return "price unknown" if c is None else f"{money(c)} per 20-step task"


def intelligence_text(m: Model) -> str:
    return "not rated" if m.intelligence is None else f"{m.intelligence:g}"


def speed_text(m: Model, measured: dict[str, Any] | None = None) -> str:
    """One source at a time: your own measurement when there is one, else OpenRouter's rank. Never mixed."""
    got = (measured or {}).get(m.ref)
    if got:
        if got.get("s") is None:
            return f"no answer when tested ({day(got['at'])})"
        return f"{got['s']:.2f} s measured on your connection ({day(got['at'])})"
    n = m.ranks.get("speed")
    return f"Speed rank #{n} on OpenRouter" if n else "speed unknown"


def day(at: float) -> str:
    d = dt.datetime.fromtimestamp(at)
    return f"{d.day} {d:%b}"


def value(m: Model) -> float | None:
    """Best value: intelligence per dollar of a 20-step task. Rated, paid models only."""
    c = task_cost(m)
    return m.intelligence / c if m.intelligence is not None and c and not m.free else None


def badges(m: Model, uncensored: str = "") -> list[str]:
    """What a row says beside the name."""
    out = []
    if m.kind == "decision":
        out.append("Decision")
    if m.kind in ("chat", "decision"):
        out.append("Sees screen" if m.vision else "Can't see screen: text mode, no screenshots sent")
    if m.local:
        out.append("Local")
    elif m.open:
        out.append("Open")
    if m.free:
        out.append("Free")
    if uncensored:
        out.append("Uncensored" if uncensored == "uncensored" else f"Uncensored: {uncensored}")
    if m.thinks:
        out.append("Thinks" if m.can_be_quiet else "Always thinks")
    return out


# ---------------------------------------------------------------- uncensored

_uncensored: dict[str, Any] | None = None


def uncensored_list() -> dict[str, Any]:
    global _uncensored
    if _uncensored is None:
        _uncensored = json.loads((spec.spec_dir() / "models" / "uncensored.json").read_text(encoding="utf-8"))
    return _uncensored


def uncensored(m: Model, extra: Iterable[str] = ()) -> str:
    """'' or why it is on the Uncensored tab: the list's label, "added by you" or "auto-detected"."""
    doc = uncensored_list()
    for e in doc["models"]:
        if e["ref"] == m.ref:
            return str(e.get("label") or "uncensored")
    if m.ref in set(extra):
        return "added by you"
    text = f"{m.id} {m.name} {m.description}".lower()
    return "auto-detected" if any(w in text for w in doc["auto_words"]) else ""


_GGUF = re.compile(r"^[\w.\-]+(?:/[\w.\-]+){0,3}(?::[\w.\-]+)?$")


def local_ref(text: str) -> str:
    """A pasted Ollama or Hugging Face name as a model ref: "dolphin3", "ollama run hf.co/a/b-GGUF:Q4_K_M" or a
    huggingface.co link. Raises ValueError when it is none of these."""
    t = re.sub(r"^ollama\s+(?:run|pull)\s+", "", text.strip())
    link = re.sub(r"^https?://", "", t)
    t = re.sub(r"^(?:www\.)?huggingface\.co/", "hf.co/", link).split("?")[0].rstrip("/")
    t = re.sub(r"/(?:tree|blob|resolve)/.*$", "", t)
    if link != text.strip() and "://" in text and not t.startswith("hf.co/"):
        raise ValueError("That link isn't a Hugging Face model.")
    if re.fullmatch(r"[\w.\-]+/[\w.\-]*gguf[\w.\-]*(?::[\w.\-]+)?", t, re.IGNORECASE) and not t.startswith("hf.co/"):
        t = "hf.co/" + t                    # "someone/Model-GGUF" is how Hugging Face writes it
    if not _GGUF.match(t) or (t.startswith("hf.co/") and t.count("/") != 2):
        raise ValueError("Paste a name such as dolphin3 or hf.co/maker/Model-GGUF.")
    return f"ollama:{t}"


# ---------------------------------------------------------------- what the picker remembers

def _picker_file() -> Any:
    from .paths import data_dir
    return data_dir() / "picker.json"


def load_picker() -> dict[str, Any]:
    """Favourites, and the last tab, filters and sort: {"favourites": [...], "view": View}. No defaults missing."""
    try:
        doc = json.loads(_picker_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    doc = doc if isinstance(doc, dict) else {}
    v = doc.get("view") if isinstance(doc.get("view"), dict) else {}
    tab = v.get("tab") if v.get("tab") in TABS else "all"
    chips = v.get("chips") if isinstance(v.get("chips"), list) else ["sees"]
    by = v.get("sort") if v.get("sort") in SORT_NAMES else "value"
    favs = doc.get("favourites") if isinstance(doc.get("favourites"), list) else []
    return {"favourites": [str(x) for x in favs],
            "view": View(tab, frozenset(c for c in chips if c in CHIPS), "", by, bool(v.get("reverse")))}


def save_picker(favourites: Iterable[str], view: View) -> None:
    doc = {"favourites": sorted(set(favourites)),
           "view": {"tab": view.tab, "chips": sorted(view.chips), "sort": view.sort, "reverse": view.reverse}}
    try:
        f = _picker_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    except OSError:
        log.info("couldn't save the picker's view", exc_info=True)


# ---------------------------------------------------------------- the view: tabs, chips, sorting

TABS = ("all", "favourites", "frontier", "open", "uncensored", "decision", "local")
TAB_NAMES = {"all": "All", "favourites": "Favourites", "frontier": "Frontier", "open": "Open",
             "uncensored": "Uncensored", "decision": "Decision", "local": "Local (Ollama)"}
CHIPS = ("smartest", "fastest", "cheapest", "free", "recommended", "sees", "quiet", "new")
CHIP_NAMES = {"smartest": "Smartest", "fastest": "Fastest", "cheapest": "Cheapest", "free": "Free",
              "recommended": "Recommended", "sees": "Sees screen", "quiet": "No thinking", "new": "New (30 days)"}
SORT_NAMES = {"value": "Best value", "intelligence": "Intelligence", "speed": "Speed", "latency": "Latency",
              "cost": "Cost per task", "popularity": "Popularity", "newest": "Newest", "name": "Name"}
NEW_S = 30 * 86400
BEST_SHARE = 0.25

_SORT_KEYS: dict[str, tuple[Callable[[Model], Any], bool]] = {   # key, best first is descending?
    "value": (value, True),
    "intelligence": (lambda m: m.intelligence, True),
    "speed": (lambda m: m.ranks.get("speed"), False),
    "latency": (lambda m: m.ranks.get("latency"), False),
    "cost": (lambda m: _cost_key(m), False),
    "popularity": (lambda m: m.ranks.get("popularity"), False),
    "newest": (lambda m: m.created or None, True),
    "name": (lambda m: m.name.lower(), False),
}


def _cost_key(m: Model) -> float | None:
    if m.kind in ("stt", "tts"):
        p = speech_price(m)
        return p[0] if p else None
    return 0.0 if m.free else task_cost(m)


def sort(models: list[Model], by: str = "value", reverse: bool = False) -> list[Model]:
    """Best first, or worst first with `reverse`. Models without the figure always come last."""
    key, desc = _SORT_KEYS[by]
    known = [(key(m), m) for m in models]
    some = sorted((x for x in known if x[0] is not None), key=lambda x: x[1].name.lower())
    some.sort(key=lambda x: x[0], reverse=desc != reverse)
    none = sorted((m for v, m in known if v is None), key=lambda m: m.name.lower())
    return [m for _, m in some] + none


def recommended_refs(cfg: Config | None = None) -> set[str]:
    """The models Jester's own modes use: the ones it is tested with."""
    from .config import profiles
    refs = {r for p in profiles().values() for chain in p.get("roles", {}).values() for r in chain}
    if cfg is not None:
        out = set()
        for r in refs:
            pid, mid = r.split(":", 1)
            out.add(f"{pid}:{cfg.resolve_model(pid, mid)}")
        return out
    return refs


@dataclass
class View:
    """What the picker shows. chips are combined with AND."""

    tab: str = "all"
    chips: frozenset[str] = frozenset({"sees"})
    query: str = ""
    sort: str = "value"
    reverse: bool = False


@dataclass
class Shown:
    models: list[Model]
    counts: dict[str, int]            # models in each tab, before chips and search
    hidden_blind: int = 0             # rows only "Sees screen" is hiding
    drop: str = ""                    # when nothing is left: the chip whose removal brings most back
    drop_gives: int = 0
    note: str = ""                    # what was shown instead, when a combination can't match anything


def in_tab(m: Model, tab: str, *, favourites: set[str], frontier_top: int, extra: set[str]) -> bool:
    if tab == "all":
        return True
    if tab == "favourites":
        return m.ref in favourites
    if tab == "frontier":
        return not m.open and m.intelligence is not None and m.ranks.get("intelligence", 10**9) <= frontier_top
    if tab == "open":
        return m.open
    if tab == "uncensored":
        return bool(uncensored(m, extra))
    if tab == "decision":
        return m.kind == "decision"
    if tab == "local":
        return m.local
    raise ValueError(f"unknown tab {tab!r}")


def _best(models: list[Model], by: str) -> set[str]:
    """The best quarter of the models that have the figure."""
    key, _ = _SORT_KEYS[by]
    have = [m for m in models if key(m) is not None]
    return {m.ref for m in sort(have, by)[:math.ceil(len(have) * BEST_SHARE)]}


def _matches(m: Model, query: str) -> bool:
    text = f"{m.name} {m.maker} {m.ref}".lower()
    return all(w in text for w in query.lower().split())


def show(models: list[Model], view: View, *, kinds: tuple[str, ...] = ("chat", "decision"),
         favourites: Iterable[str] = (), extra_uncensored: Iterable[str] = (), recommended: Iterable[str] = (),
         frontier_top: int = FRONTIER_TOP, now: float | None = None) -> Shown:
    favs, extra, rec = set(favourites), set(extra_uncensored), set(recommended)
    now = now or time.time()
    pool = [m for m in models if m.kind in kinds]
    tabs = {t: [m for m in pool if in_tab(m, t, favourites=favs, frontier_top=frontier_top, extra=extra)] for t in TABS}
    mine = tabs[view.tab]
    tests: dict[str, Callable[[Model], bool]] = {
        "free": lambda m: m.free, "recommended": lambda m: m.ref in rec, "sees": lambda m: m.vision,
        "quiet": lambda m: m.can_be_quiet, "new": lambda m: bool(m.created) and now - m.created <= NEW_S}
    for chip, by in (("smartest", "intelligence"), ("fastest", "speed"), ("cheapest", "cost")):
        if chip in view.chips:
            best = _best(mine, by)
            tests[chip] = lambda m, best=best: m.ref in best  # type: ignore[misc]
    note = ""
    if {"smartest", "cheapest"} <= view.chips and mine and not any(tests["smartest"](m) and tests["cheapest"](m) for m in mine):
        best = _best(mine, "value")      # the smartest quarter is often the dearest: fall back on value for money
        if best:
            tests["smartest"] = tests["cheapest"] = lambda m: m.ref in best
            note = ("No model here is in both the smartest 25% and the cheapest 25%, so these are the 25% with the most "
                    "intelligence for their price.")
    found = [m for m in mine if _matches(m, view.query)]

    def left(chips: Iterable[str]) -> list[Model]:
        return [m for m in found if all(tests[c](m) for c in chips)]

    out = left(view.chips)
    hidden = len(left(view.chips - {"sees"})) - len(out) if "sees" in view.chips else 0
    drop, gives = "", 0
    if not out:
        for c in CHIPS:
            if c in view.chips and (n := len(left(view.chips - {c}))) > gives:
                drop, gives = c, n
    return Shown(sort(out, view.sort, view.reverse), {t: len(v) for t, v in tabs.items()}, hidden, drop, gives, note if out else "")


def top_picks(models: list[Model], measured: dict[str, Any] | None = None, has_credits: bool = True,
              ) -> list[tuple[list[str], Model]]:
    """At most five pinned models: (labels, model). Fastest is your own measurement when there is one, else the
    best-ranked eligible model on OpenRouter."""
    by_id = {m.id: m for m in models if m.provider == "openrouter" and m.kind == "chat"}
    r = picks.rules()
    today = dt.datetime.now(dt.UTC).date().isoformat()
    ok = [m for m in by_id.values() if _eligible(m, r, today)]
    out: dict[str, str] = {}
    for mid in picks.profile_chain():
        if mid in by_id:
            out["recommended"] = mid
            break
    paid = [m for m in ok if not m.free and task_cost(m)]
    if paid:
        out["cheapest"] = min(paid, key=lambda m: (task_cost(m), m.id)).id
    for label in ("smartest", "free"):
        for mid in r[label]:
            if mid in by_id:
                out[label] = mid
                break
    if "free" not in out and (free := sorted(m.id for m in ok if m.free)):
        out["free"] = free[0]
    times = {ref.split(":", 1)[1]: v["s"] for ref, v in (measured or {}).items()
             if ref.startswith("openrouter:") and v.get("s") is not None and ref.split(":", 1)[1] in by_id}
    ranked = [m for m in ok if "speed" in m.ranks and not m.free]
    if times:
        out["fastest"] = min(times, key=lambda i: (times[i], i))
    elif ranked:
        out["fastest"] = min(ranked, key=lambda m: m.ranks["speed"]).id
    rows: dict[str, list[str]] = {}
    for label in picks.LABELS:
        if label in out:
            rows.setdefault(out[label], []).append(label)
    return [(labels, by_id[mid]) for mid, labels in rows.items()][:5]


def _eligible(m: Model, r: dict[str, Any], today: str) -> bool:
    base = m.id.removesuffix(":free")
    return (m.vision and m.json and (m.context or 0) >= r["min_context"] and m.can_be_quiet and not m.varies
            and ":" not in base and not m.id.startswith(("~", "openrouter/")) and not (m.expires and m.expires <= today))
