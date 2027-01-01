"""Fallback router: walks a role's provider chain, handles 429 cooldowns, missing keys and cancellation."""

from __future__ import annotations

import collections
import concurrent.futures as cf
import json
import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

from .. import budget as jbudget
from .. import reasoning
from ..config import Config, ModelInfo, expand_url
from ..secrets import get_secret, redact
from ..usage import UsageTracker
from .anthropic import AnthropicProvider
from .base import AllProvidersFailed  # noqa: F401  (re-exported: callers import it from here)
from .base import (AuthError, BadRequest, Decision, Image, Message, Provider, ProviderError, RateLimited, Request,
                   Response, warm)
from .fake import FakeProvider
from .gemini import GeminiProvider
from .ollama import OllamaProvider
from .openai_compat import OpenAICompatProvider
from .responses import ResponsesProvider

log = logging.getLogger("jester.router")

KINDS: dict[str, type[Provider]] = {
    "openai": OpenAICompatProvider,
    "anthropic": AnthropicProvider,
    "gemini": GeminiProvider,
    "responses": ResponsesProvider,
    "fake": FakeProvider,
}


TEMPERATURE = 0.2        # unless [slots.<slot>] temperature says otherwise

LOCAL_WAIT = 5              # a model on this computer may first have to be loaded, and reads slowly without a graphics card
THINKING_ROOM = 2000        # tokens a model may think, on top of its reply


class Cancelled(Exception):
    """The user stopped the task while a model call was in flight."""


@dataclass
class Attempt:
    ref: str
    outcome: str
    again: float | None = None       # asking again after this many seconds could help (busy, no connection)


@dataclass
class RoutedResponse:
    response: Response
    info: ModelInfo
    cost_usd: float | None
    attempts: list[Attempt] = field(default_factory=list)
    sent_images: bool = False


@dataclass
class RoutedDecision:
    decision: Decision
    info: ModelInfo
    cost_usd: float | None
    attempts: list[Attempt] = field(default_factory=list)
    sent_images: bool = False


def build_provider(cfg: Config, provider_id: str) -> Provider:
    p = cfg.providers.get(provider_id)
    if p is None:
        raise ProviderError(f"unknown provider {provider_id!r}", provider_id)
    if not cfg.allows(provider_id):                  # the last door: whatever a list, a profile or a request says
        raise AuthError(f"{provider_id}: you chose one provider for everything, and this isn't it", provider_id)
    kind = p.get("kind", "openai")
    cls = OllamaProvider if provider_id == "ollama" and kind == "openai" else KINDS.get(kind)
    if cls is None:
        raise ProviderError(f"unknown provider kind {p.get('kind')!r}", provider_id)
    key = get_secret(p.get("key_env"))
    if p.get("key_env") and not key:
        raise AuthError(f"{provider_id}: no key (set {p['key_env']})", provider_id)
    return cls(provider_id, base_url=expand_url(p.get("base_url", "")), api_key=key,
               headers=p.get("headers"), timeout_s=float(p.get("timeout_s") or cfg.limits.get("model_timeout_s") or 60) * (LOCAL_WAIT if p.get("local") else 1))


def warm_models(cfg: Config) -> None:
    """You opened the command bar or said the wake word: the connection to the models of your task is ready when you have finished
    the sentence. In the background; only to providers you chose and gave a key, never to a local one."""
    def go() -> None:
        for pid in {cfg.chain(role)[0][0] for role in ("chooser", "planner") if cfg.chain(role)}:
            p = cfg.providers.get(pid) or {}
            if p.get("base_url") and p.get("key_env") and not p.get("local") and get_secret(p["key_env"]):
                warm(expand_url(p["base_url"]))
    threading.Thread(target=go, name="jester-warm", daemon=True).start()


SILENCE_S = 8.0       # nothing at all for this long: ask the next model (a reply usually begins within one second)
SILENT_S = 120.0      # a model that left you waiting is asked last for this long
SECOND_S = 2.5        # nothing yet after this long: ask the next model as well, and take whichever begins first


class Router:
    def __init__(self, cfg: Config, usage: UsageTracker | None = None,
                 providers: dict[str, Provider] | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.cfg = cfg
        self.usage = usage or UsageTracker()
        self._providers: dict[str, Provider] = dict(providers or {})
        self._cooldown: dict[str, float] = {}   # ref -> monotonic time when usable again
        self._disabled: dict[str, str] = {}     # provider id -> reason (bad/missing key)
        self.silence_s = SILENCE_S
        self._began: collections.deque[float] = collections.deque(maxlen=8)      # how long the last replies took to begin, in s
        self.silences = 0                       # how often a model said nothing at all
        self._in_vain = 0                       # models in a row that said nothing: then it may well be the connection
        self._silent: dict[str, float] = {}     # ref -> until when it is asked last: it left you waiting
        self.second_s = SECOND_S if (cfg.planner or {}).get("second_model", True) else None
        self._no_gain = 0                       # second models in a row that were no quicker: it is the connection, so wait longer
        self._clock = clock
        self._pool = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="jester-model")
        self.think: str | None = None           # one task's thinking for the planner (jester run --think low)
        # Spending caps, checked before every call. The agent turns the task cap on for its router; a long-lived
        # router (the conductor) has only the daily cap.
        self.budget = jbudget.Budget(cfg.limits, task_limited=False)
        self._counting = threading.Lock()        # a stream that ends in the background counts too
        self.may_leave: Callable[[str, str], bool] | None = None      # asks you: may the work go from this company to that one?
        self._left: dict[tuple[str, str], bool] = {}                  # what you said, for this task and its helpers
        self._asking = threading.Lock()                               # one question at a time, also for its helpers

    def fork(self, cfg: Config) -> Router:
        """Independent usage and routing for a child, retaining injected providers. It spends the same request's money."""
        r = Router(cfg, providers=self._providers, clock=self._clock)
        if self.budget.shared:
            r.budget = self.budget
        r.may_leave, r._left, r._asking = self.may_leave, self._left, self._asking
        return r

    # ------------------------------------------------------------------ another company

    def _home(self, chain: list[tuple[str, str]]) -> str:
        """The company you gave this job: the first in the list that you can use at all."""
        for pid, _ in chain:
            try:
                self.provider(pid)
                return pid
            except ProviderError:
                continue
        return ""

    def _leaves(self, home: str, pid: str) -> bool:
        """Would this be sent to a company other than the one you chose first? A model on this computer is no company."""
        return bool(home) and pid != home and pid != "fake" and not self._mine(self.cfg.providers.get(pid) or {})

    @staticmethod
    def _mine(p: dict[str, Any]) -> bool:
        return bool(p.get("local")) or (urlsplit(str(p.get("base_url") or "")).hostname or "") in ("localhost", "127.0.0.1", "::1")

    def _open(self, home: str, pid: str) -> bool | None:
        """True or False: it is settled whether the work may go there. None: you haven't been asked."""
        if not self._leaves(home, pid):
            return True
        rule = (self.cfg.safety or {}).get("other_company", "ask")
        if rule in ("always", "never"):
            return rule == "always"
        return self._left.get((home, pid), None if self.may_leave is not None else False)

    def _may_send(self, home: str, ref: str, attempts: list[Attempt], cancel: threading.Event | None = None, ask: bool = True) -> bool:
        pid = ref.partition(":")[0]
        ok = self._open(home, pid)
        if ok is None and ask and self.may_leave is not None:
            while not self._asking.acquire(timeout=0.2):
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
            try:
                ok = self._open(home, pid)               # a helper may have asked you meanwhile
                if ok is None:
                    ok = self._left[(home, pid)] = bool(self.may_leave(home, pid))
            finally:
                self._asking.release()
            if cancel is not None and cancel.is_set():
                raise Cancelled()
        if not ok:
            attempts.append(Attempt(ref, "not asked: another company, and you didn't allow that"))
        return bool(ok)

    def allowed(self, chain: list[tuple[str, str]], ref: str, cancel: threading.Event | None = None) -> bool:
        """For whoever walks a list by themselves: may this one be asked, if need be after asking you?"""
        return self._may_send(self._home(chain), ref, [], cancel)

    def provider(self, provider_id: str) -> Provider:
        if provider_id not in self._providers:
            self._providers[provider_id] = build_provider(self.cfg, provider_id)
        return self._providers[provider_id]

    def first_available(self, role: str, chain: list[tuple[str, str]] | None = None) -> ModelInfo | None:
        for pid, model in self._in_order(chain if chain is not None else self.cfg.chain(role)):
            if pid in self._disabled or self._cooldown.get(f"{pid}:{model}", 0) > self._clock():
                continue
            return self.cfg.model_info(pid, model)
        return None

    def resting(self, role: str) -> bool:
        """Every model of the role left you waiting a moment ago."""
        return all(self._silent.get(f"{p}:{m}", 0) > self._clock() for p, m in self.cfg.chain(role))

    # ------------------------------------------------------------------ shared chain walking

    def _in_order(self, chain: list[tuple[str, str]]) -> list[tuple[str, str]]:
        now = self._clock()
        return sorted(chain, key=lambda c: self._silent.get(f"{c[0]}:{c[1]}", 0) > now)      # stable: else as you set it

    def _silence(self) -> float:
        """silence_s; longer where replies take that long to begin (a slow connection, a big picture to send), or none came."""
        with self._counting:
            return max(self.silence_s, min(30.0, 2 * max(self._began, default=0.0))) * 2 ** min(self._in_vain, 2)

    def _patience(self, provider: Provider, info: ModelInfo, role: str, chain: list[tuple[str, str]] | None) -> float | None:
        """How long a reply may show no sign of life. None: as long as the call may take, for a model on your own computer, one
        that thinks first, or a reply that comes all at once. The last one that can answer gets longer: it may just be slow."""
        extra = (self._extra(info, role) or {}).get("reasoning")
        if (self.cfg.providers.get(info.provider, {}).get("local") or type(provider).stream is Provider.stream
                or isinstance(extra, dict) and extra.get("effort") not in (None, "none")):
            return None
        if info.provider != "openrouter":
            return self._silence() * 3              # it may think first without saying so
        order = [f"{p}:{m}" for p, m in self._in_order(chain if chain is not None else self.cfg.chain(role))]
        rest = order[order.index(info.ref) + 1:] if info.ref in order else []
        return self._silence() * (1 if any(self._can_ask(ref) and self._silent.get(ref, 0) <= self._clock() for ref in rest) else 3)

    def _can_ask(self, ref: str) -> bool:
        pid = ref.partition(":")[0]
        if pid in self._disabled or self._cooldown.get(ref, 0) > self._clock():
            return False
        try:
            return self.provider(pid) is not None
        except ProviderError:
            return False

    def _candidates(self, role: str, chain: list[tuple[str, str]] | None, attempts: list[Attempt]
                    ) -> Iterator[tuple[str, ModelInfo, Provider]]:
        chain = chain if chain is not None else self.cfg.chain(role)
        if not chain:
            raise AllProvidersFailed(f"no models configured for role {role!r}")
        for pid, model in self._in_order(chain):
            ref = f"{pid}:{model}"
            if pid in self._disabled:
                attempts.append(Attempt(ref, f"skipped: {self._disabled[pid]}"))
                continue
            wait = self._cooldown.get(ref, 0) - self._clock()
            if wait > 0:
                attempts.append(Attempt(ref, f"cooling down {wait:.0f}s after rate limit", wait))
                continue
            info = self.cfg.model_info(pid, model)
            try:
                provider = self.provider(pid)
            except AuthError as e:
                self._disabled[pid] = str(e).split(": ", 1)[-1]
                attempts.append(Attempt(ref, f"skipped: {self._disabled[pid]}"))
                continue
            yield ref, info, provider

    def _request(self, info: ModelInfo, provider: Provider, messages: list[Message], max_tokens: int,
                 json_mode: bool, temperature: float, role: str = "planner") -> Request:
        msgs = messages if info.vision else _strip_images(messages)
        s = self.slot(role)
        temperature = float(s.get("temperature", temperature))
        extra = self._extra(info, role)
        max_tokens = self._room(role, max_tokens, extra)
        pcfg = self.cfg.providers.get(info.provider, {})
        cache_control = info.cache == "explicit" or (pcfg.get("kind") == "anthropic")
        if not pcfg.get("prompt_cache", pcfg.get("kind") == "anthropic"):
            cache_control = False
        return Request(messages=msgs, model=info.model, max_tokens=max_tokens, temperature=temperature,
                       json_mode=json_mode and info.json_mode, timeout_s=provider.timeout_s,
                       routing=self._routing(info, s), cache_control=cache_control, extra_body=extra)

    def slot(self, role: str) -> dict[str, Any]:
        """Your settings for the job a role does ([slots.planner] …)."""
        name = {"chooser": "clicker", "chooser_vision": "clicker", "actor": "planner"}.get(role, role)
        return dict((self.cfg.slots or {}).get(name) or {})

    def _room(self, role: str, max_tokens: int, extra: dict[str, Any] | None = None) -> int:
        """The longest reply: your setting for the slot, else what the caller needs (more when it may think)."""
        mine = self.slot(role).get("max_tokens")
        max_tokens = int(max_tokens if mine is None else mine)
        if role == "speed test":
            return max_tokens                  # you were told what it costs at most
        asked = (extra or {}).get("reasoning")
        # The thinking counts towards the reply's length, also where a model can't leave it out. Only what is used is paid.
        if mine is None and isinstance(asked, dict) and asked.get("enabled") is not False and asked.get("effort") != "none":
            return max_tokens + THINKING_ROOM
        if role not in ("planner", "actor") and self.thinking(role) != "off":
            return max(max_tokens, THINKING_ROOM)
        return max_tokens

    def request(self, info: ModelInfo, provider: Provider, messages: list[Message], role: str, max_tokens: int,
                json_mode: bool = False) -> Request:
        """What complete() would send for this job, for `jester doctor`: a check that asks in another way proves nothing."""
        return self._request(info, provider, messages, max_tokens, json_mode, 0.0, role)

    @staticmethod
    def _routing(info: ModelInfo, slot: dict[str, Any]) -> dict[str, Any] | None:
        """Which OpenRouter host: the catalogue's order, or your preference for this slot."""
        host = str(slot.get("host") or "auto").strip()
        if info.provider != "openrouter" or host == "auto":
            return info.routing
        if host in ("price", "latency", "throughput"):
            return {"sort": host}
        return {"order": [host], "allow_fallbacks": True}

    def thinking(self, role: str) -> str:
        """The reasoning setting for a role: off unless you set the slot's, or one task's --think for the planner."""
        mine = self.slot(role).get("thinking")
        if role not in ("planner", "actor"):
            return str(mine or "off")
        return self.think or str(mine or (self.cfg.planner or {}).get("reasoning_effort", "off"))

    def _extra(self, info: ModelInfo, role: str = "planner") -> dict[str, Any] | None:
        """Catalogue extras, plus OpenRouter's `reasoning` field so models don't think at length by default."""
        extra = dict(info.extra_body or {})
        # Models that can think do so by default in Ollama. The others ignore this.
        if (info.provider == "ollama" and self.thinking(role) != "default"
                and not {"think", "reasoning", "reasoning_effort"} & extra.keys()):
            extra["think"] = self.thinking(role) != "off"
        if info.provider == "openrouter" and "reasoning" not in extra:
            setting = self.thinking(role)
            want = reasoning.param(reasoning.model_meta(info.model), setting)
            if want:
                extra["reasoning"] = want
        if (self.cfg.providers.get(info.provider) or {}).get("kind") == "responses" and (setting := self.thinking(role)) != "default":
            extra.setdefault("reasoning", {"effort": {"off": "none"}.get(setting, setting)})
        return extra or None

    def _failed(self, ref: str, pid: str, e: ProviderError, attempts: list[Attempt]) -> None:
        """Record a failed attempt; rate limits cool the model down, auth errors disable the provider."""
        if isinstance(e, RateLimited):
            cool = e.retry_after if e.retry_after is not None else 30.0
            self._cooldown[ref] = self._clock() + min(cool, 3600)
            attempts.append(Attempt(ref, f"rate limited; cooling down {cool:.0f}s", cool))
            log.info("%s rate limited, falling back", ref)
        elif isinstance(e, AuthError):
            self._disabled[pid] = "authentication failed"
            attempts.append(Attempt(ref, redact(str(e))))
        else:
            if e.status is None and not isinstance(e, BadRequest):
                provider = self._providers.get(pid)
                if provider is not None:
                    provider.new_connection()       # it may be the connection that is dead, without anyone having said so
            passing = not isinstance(e, BadRequest) and (e.status is None or e.status in (408, 425) or e.status >= 500)
            attempts.append(Attempt(ref, redact(str(e)), 0.0 if passing else None))

    def _prices(self, info: ModelInfo) -> tuple[float | None, float | None]:
        """Known price per 1M tokens, (0, 0) for free and local models, None where nobody knows."""
        pcfg = self.cfg.providers.get(info.provider, {})
        if info.free or pcfg.get("local") or pcfg.get("billing") == "free" or info.provider == "fake":
            return 0.0, 0.0
        return info.price_for()

    def _estimate(self, info: ModelInfo, texts: list[str], images: int, max_out: int) -> float:
        pin, pout = self._prices(info)
        if not info.vision:
            images = 0
        return jbudget.worst_case(jbudget.estimate_tokens(texts, images), max_out, pin, pout, self.budget.unknown)

    def _reserve(self, role: str, ref: str, est: float) -> jbudget.Hold:
        return self.budget.reserve(est, self.usage.cost_usd, f"a {role} call to {ref}")

    def _lost(self, e: BaseException, info: ModelInfo, hold: jbudget.Hold) -> None:
        """The call failed. If it may be on the bill all the same, its estimate is counted."""
        if hold.usd > 0 and jbudget.maybe_billed(e):
            self._cost(Response("", info.provider, info.model), info, hold.usd, cut=True, hold=hold)
        else:
            hold.settle(0.0)

    def _late(self, fut: cf.Future[Any], info: ModelInfo, hold: jbudget.Hold, role: str) -> None:
        """You pressed Stop while it was running: its reply is thrown away, but not its cost."""
        if fut.cancelled():
            return hold.settle(0.0)
        e = fut.exception()
        if e is not None:
            return self._lost(e, info, hold)
        r = fut.result()
        self._cost(Response("", r.provider, r.model, r.usage), info, hold.usd, role=role, hold=hold)

    def _wait(self, fut: cf.Future[Any], cancel: threading.Event, info: ModelInfo, hold: jbudget.Hold, role: str) -> Any:
        while True:
            try:
                return fut.result(timeout=0.1)
            except cf.TimeoutError:
                if fut.done():
                    raise
                if cancel.is_set():
                    fut.cancel()
                    fut.add_done_callback(lambda f: self._late(f, info, hold, role))
                    raise Cancelled() from None

    def _cost(self, resp: Response, info: ModelInfo, est: float = 0.0, cut: bool = False, role: str = "",
              attempts: list[Attempt] | None = None, hold: jbudget.Hold | None = None) -> float | None:
        """Record a finished call. When nobody can say what it cost, the worst-case estimate is counted instead,
        so an unknown price can never slip past the caps. cut: the reply was cut off, so its size is unknown too."""
        pin, pout = (None, None) if cut else self._prices(info)
        if resp.usage.cost_usd is None and not resp.usage.tokens_in and pin != 0.0:
            pin = pout = None                    # the reply doesn't say how many tokens it used: that isn't none
        skipped = {a.ref: a.outcome for a in attempts or [] if a.outcome != "ok"}
        whole = self.budget.usage                # of the request this is a part of
        cost = None
        with self._counting:
            for usage in (self.usage, *([whole] if whole is not None and whole is not self.usage else [])):
                cost = usage.add(resp, pin, pout, role=role, asked=info.model, skipped=skipped)
                if cost is None and est > 0:
                    usage.assume(est)
                    cost = est
        if hold is not None:                     # after the task's own sum went up: never too little in between
            hold.settle(cost or 0.0)
        return cost

    def _all_failed(self, role: str, attempts: list[Attempt]) -> AllProvidersFailed:
        self.usage.failed.setdefault(role, {}).update({a.ref: a.outcome for a in attempts})
        detail = "; ".join(f"{a.ref}: {a.outcome}" for a in attempts)
        failed = AllProvidersFailed(f"all models for {role!r} failed ({detail})")
        failed.wait_s = min((a.again for a in attempts if a.again is not None), default=None)
        return failed

    # ------------------------------------------------------------------ one-shot

    def complete(self, role: str, messages: list[Message], *, max_tokens: int = 600, json_mode: bool = False,
                 cancel: threading.Event | None = None, temperature: float = TEMPERATURE,
                 chain: list[tuple[str, str]] | None = None) -> RoutedResponse:
        attempts: list[Attempt] = []
        texts, images = _sizes(messages)
        home = self._home(chain if chain is not None else self.cfg.chain(role))
        for ref, info, provider in self._candidates(role, chain, attempts):
            if not self._may_send(home, ref, attempts, cancel):
                continue
            req = self._request(info, provider, messages, max_tokens, json_mode, temperature, role)
            est = self._estimate(info, texts, images, req.max_tokens)
            hold = self._reserve(role, ref, est)
            try:
                resp = provider.complete(req) if cancel is None else \
                    self._wait(self._pool.submit(provider.complete, req), cancel, info, hold, role)
            except ProviderError as e:
                self._lost(e, info, hold)
                self._failed(ref, info.provider, e, attempts)
                continue
            cost = self._cost(resp, info, est, role=role, attempts=attempts, hold=hold)
            attempts.append(Attempt(ref, "ok"))
            return RoutedResponse(resp, info, cost, attempts, info.vision and any(m.images for m in messages))
        raise self._all_failed(role, attempts)

    # ------------------------------------------------------------------ streaming

    def stream(self, role: str, messages: list[Message], *, max_tokens: int = 600, json_mode: bool = False,
               cancel: threading.Event | None = None, temperature: float = TEMPERATURE,
               chain: list[tuple[str, str]] | None = None, quick: Callable[[], Any] | None = None) -> "RoutedStream":
        """Start a streamed call. Falls back to the next model on any error before the first token; after that,
        an error ends the stream (the caller re-plans on its next turn). quick: looked at until the first token; what it
        returns, if anything, is raised as Overtaken, and nobody reads this reply."""
        attempts: list[Attempt] = []
        texts, images = _sizes(messages)
        home = self._home(chain if chain is not None else self.cfg.chain(role))
        bell = threading.Event()

        def begin(ref: str, info: ModelInfo, provider: Provider) -> RoutedStream:
            req = self._request(info, provider, messages, max_tokens, json_mode, temperature, role)
            est = self._estimate(info, texts, images, req.max_tokens)
            hold = self._reserve(role, ref, est)
            st = RoutedStream(self, provider, req, info, attempts, cancel,
                              info.vision and any(m.images for m in messages))
            st.estimate, st.role, st.hold, st.patience, st.bell = est, role, hold, self._patience(provider, info, role, chain), bell
            st.begin()
            return st

        left, later = self._candidates(role, chain, attempts), []      # later: not fit to be asked alongside another one
        running: list[RoutedStream] = []
        try:
            while True:
                if quick is not None and running and (by := quick()) is not None:
                    for st in running:
                        st.let_go()
                    running = []
                    raise Overtaken(by)
                if not running:
                    one = later.pop(0) if later else next(left, None)
                    if one is None:
                        raise self._all_failed(role, attempts)
                    if not self._may_send(home, one[0], attempts, cancel):
                        continue
                    running.append(begin(*one))
                for st in list(running):
                    try:
                        if not st.began():
                            continue
                    except ProviderError as e:
                        running.remove(st)
                        self._failed(st.info.ref, st.info.provider, e, attempts)
                        continue
                    running.remove(st)
                    self._beaten(running, st, attempts)
                    attempts.append(Attempt(st.info.ref, "ok"))
                    return st
                if len(running) == 1 and self._too_slow(running[0]):
                    while (one := next(left, None)) is not None:
                        info = one[1]
                        if info.prompt_style == running[0].info.prompt_style and self._open(home, info.provider) and \
                                self._patience(one[2], info, role, chain) is not None:
                            break
                        later.append(one)
                    if one is not None:
                        try:
                            one[2].new_connection()          # it may be the connection that hangs
                            running.append(begin(*one))
                            running[-1].second = True
                            log.info("%s is slow to begin: asking %s as well", running[0].info.ref, one[0])
                        except jbudget.BudgetExceeded:
                            later.append(one)
                            running[0].alone = True
                    else:
                        running[0].alone = True
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                if running:
                    bell.wait(0.05 if quick is None else 0.01)
                    bell.clear()
        except BaseException:
            for st in running:
                st.close(abort=True)
            raise

    def costs(self, info: ModelInfo) -> bool:
        """Is it paid by use? Not on your own computer or in a free tier."""
        return self._prices(info) != (0.0, 0.0)

    def decide_beside(self, role: str, state: Any, questions: dict[str, Any], timeout_s: float) -> "Beside":
        """Ask in the background, while another model is asked too. It ends by itself; its cost is counted either way."""
        got = Beside()

        def ask() -> None:
            try:
                got.answer = self.decide(role, state, questions, timeout_s=timeout_s)
            except Exception as e:  # noqa: BLE001 - told to whoever takes the answer
                got.answer = e
        threading.Thread(target=ask, name="jester-beside", daemon=True).start()
        return got

    def _too_slow(self, st: "RoutedStream") -> bool:
        """Time to ask a second model as well? Not for one on your computer or one that thinks first, and later where that never helps."""
        if self.second_s is None or st.patience is None or st.alone:
            return False
        after = self.second_s * 2 ** min(self._no_gain, 2) * (1 if st.info.provider == "openrouter" else 3)
        return st.waited() > after

    def _beaten(self, others: list["RoutedStream"], winner: "RoutedStream", attempts: list[Attempt]) -> None:
        for st in others:
            st.close(abort=True)                 # what it may have cost is counted
            attempts.append(Attempt(st.info.ref, "slow to begin; another model was quicker"))
            if winner.second and not st.second:
                self._silent[st.info.ref] = self._clock() + SILENT_S
        with self._counting:
            self._no_gain = 0 if winner.second else self._no_gain + bool(others)

    # ------------------------------------------------------------------ decisions

    def decide(self, role: str, state: Any, questions: dict[str, Any], *, cancel: threading.Event | None = None,
               chain: list[tuple[str, str]] | None = None, timeout_s: float = 15.0) -> RoutedDecision:
        """Ask the role's decision models (OpenRouter Decisions API) in order. `state` is text, or a list of
        text and image parts; images are left out for a model that can't see. A chat model in the chain gets the
        same questions as a prompt and answers in JSON (its confidence is then its own estimate)."""
        attempts: list[Attempt] = []
        home = self._home(chain if chain is not None else self.cfg.chain(role))
        for ref, info, provider in self._candidates(role, chain, attempts):
            if not self._may_send(home, ref, attempts, ask=False):      # a pick isn't worth a question: the planner does it
                continue
            sent = state
            has_images = isinstance(state, list) and any(isinstance(p, dict) for p in state)
            if has_images and not info.vision:
                sent = "\n".join(p for p in state if isinstance(p, str))
            parts = sent if isinstance(sent, list) else [sent]
            est = self._estimate(info, [p for p in parts if isinstance(p, str)] + [json.dumps(questions)],
                                 sum(isinstance(p, dict) for p in parts), 64 if info.decisions else self._room(role, 200))
            hold = self._reserve(role, ref, est)
            ask = provider.decide if info.decisions or info.provider == "fake" else self._chat_decide(provider, info, role)
            try:
                if cancel is None:
                    d = ask(info.model, sent, questions, timeout_s)
                else:
                    d = self._wait(self._pool.submit(ask, info.model, sent, questions, timeout_s), cancel, info, hold, role)
            except ProviderError as e:
                self._lost(e, info, hold)
                self._failed(ref, info.provider, e, attempts)
                if e.status is None and not isinstance(e, BadRequest):      # no answer in time: not every step waits for it again
                    self._silent[ref] = self._clock() + SILENT_S
                continue
            resp = Response(text="", provider=d.provider, model=d.model, usage=d.usage, latency_ms=d.latency_ms,
                            served_by=d.served_by)
            cost = self._cost(resp, info, est, role=role, attempts=attempts, hold=hold)
            attempts.append(Attempt(ref, "ok"))
            return RoutedDecision(d, info, cost, attempts, has_images and info.vision)
        raise self._all_failed(role, attempts)

    def _chat_decide(self, provider: Provider, info: ModelInfo, role: str) -> Callable[..., Decision]:
        def ask(model: str, state: Any, questions: dict[str, Any], timeout_s: float) -> Decision:
            req = self._request(info, provider, decision_prompt(state, questions), 200, True, 0.0, role)
            req.timeout_s = timeout_s
            r = provider.complete(req)
            return Decision(read_decision(r.text, questions), r.provider, r.model, r.usage, r.latency_ms, r.served_by, r.raw)
        return ask

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class Overtaken(Exception):
    """Another answer was there before this reply began."""

    def __init__(self, by: Any) -> None:
        super().__init__("another answer was quicker")
        self.by = by


class Beside:
    """An answer that is on its way."""

    def __init__(self) -> None:
        self.answer: Any = None

    def take(self) -> Any:
        """The answer or what went wrong, once; None: not there yet, or taken."""
        if (got := self.answer) is not None:       # it is set once, by another thread
            self.answer = None
        return got


class RoutedStream:
    """Iterate to get text deltas. After the iteration ends, .response and .cost_usd are set.

    The provider generator runs on a worker thread so a stop request (cancel) interrupts at once."""

    def __init__(self, router: Router, provider: Provider, req: Request, info: ModelInfo,
                 attempts: list[Attempt], cancel: threading.Event | None, sent_images: bool) -> None:
        self.router, self.provider, self.req, self.info = router, provider, req, info
        self.attempts, self.cancel, self.sent_images = attempts, cancel, sent_images
        self.response: Response | None = None
        self.cost_usd: float | None = None
        self.role = "planner"
        self.hold = jbudget.Hold()
        self.patience: float | None = None
        self.estimate = 0.0                # worst-case cost, counted if the provider never says what it cost
        self.ttft_ms: float | None = None
        self._q: queue.Queue[tuple[str, object]] = queue.Queue()
        self._closed = threading.Event()   # stop reading now (Stop pressed)
        self._detached = False             # the caller is done, but let the reply finish for accounting
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._first: str | None = None
        self._t0 = 0.0
        self.bell = threading.Event()      # rings when something arrived
        self.second = self.alone = False   # asked because another was slow; there is no other to ask

    def _produce(self) -> None:
        gen = self.provider.stream(self.req)
        try:
            while not self._closed.is_set():
                try:
                    delta = next(gen)
                except StopIteration as stop:
                    with self._lock:
                        if self._detached and self.response is None:
                            self._finish(stop.value)  # nobody is reading any more: account for it here
                        else:
                            self._q.put(("done", stop.value))
                    return
                if not self._detached:
                    self._q.put(("delta", delta))
                    self.bell.set()
            gen.close()
            with self._lock:
                if self.response is None:
                    # Cut off mid-reply (the user pressed Stop): tokens may still be billed, so count the call
                    # as one with an unknown price instead of silently dropping it.
                    cut = Response("", self.provider.id, self.req.model)
                    self.cost_usd = self.router._cost(cut, self.info, self.estimate, cut=True, role=self.role,
                                                      attempts=self.attempts, hold=self.hold)
                    self.response = cut
        except BaseException as e:  # noqa: BLE001 - handed to the consumer thread
            self.router._lost(e, self.info, self.hold)
            self._q.put(("error", e))
        finally:
            self.bell.set()

    def _give_up(self) -> None:
        self.close(abort=True)
        self.provider.new_connection()
        self.router._silent[self.info.ref] = self.router._clock() + SILENT_S
        with self.router._counting:
            self.router._in_vain += 1
            self.router.silences += 1
        raise ProviderError(f"{self.provider.id}: no answer for {self.patience:.0f} s", self.provider.id)

    def _get(self) -> tuple[str, object]:
        began = time.monotonic()
        while True:
            if self.patience is not None and time.monotonic() - began > self.patience and self._q.empty():
                self._give_up()
            if self.cancel is not None and self.cancel.is_set():
                self.close(abort=True)
                raise Cancelled()
            try:
                return self._q.get(timeout=0.1)
            except queue.Empty:
                continue

    def begin(self) -> None:
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._produce, name="jester-stream", daemon=True)
        self._thread.start()

    def waited(self) -> float:
        return time.monotonic() - self._t0

    def began(self) -> bool:
        """Has the reply begun? Raises what went wrong, also when it has said nothing for too long. Doesn't wait."""
        try:
            kind, val = self._q.get_nowait()
        except queue.Empty:
            if self.patience is not None and self.waited() > self.patience:
                self._give_up()
            return False
        if kind == "error":
            if isinstance(val, ProviderError):
                raise val
            raise ProviderError(f"{self.provider.id}: {type(val).__name__}: {val}", self.provider.id)
        self.ttft_ms = self.waited() * 1000
        with self.router._counting:
            self.router._began.append(self.ttft_ms / 1000)
            self.router._in_vain = 0
        if kind == "done":
            with self._lock:
                self._finish(val)  # empty reply
        else:
            self._first = str(val)
        return True

    def __iter__(self) -> Iterator[str]:
        if self._first is not None:
            first, self._first = self._first, None
            yield first
        while self.response is None and not self._closed.is_set():
            kind, val = self._get()
            if kind == "delta":
                yield str(val)
            elif kind == "done":
                with self._lock:
                    if self.response is None:
                        self._finish(val)
            else:
                if isinstance(val, ProviderError):
                    raise val
                raise ProviderError(f"{self.provider.id}: {type(val).__name__}: {val}", self.provider.id)

    def _finish(self, resp: object) -> None:
        if not isinstance(resp, Response):
            resp = Response(text="", provider=self.provider.id, model=self.req.model)
        resp.latency_ms = resp.latency_ms or (time.monotonic() - self._t0) * 1000
        if resp.ttft_ms is None:
            resp.ttft_ms = self.ttft_ms
        self.response = resp
        self.cost_usd = self.router._cost(resp, self.info, self.estimate, role=self.role, attempts=self.attempts, hold=self.hold)

    def let_go(self) -> None:
        """Nobody reads this reply, but it may finish by itself: only then is it known what it cost."""
        with self._lock:
            if self.response is not None:
                return
            self._detached = True
            while not self._q.empty():
                kind, val = self._q.get_nowait()
                if kind == "done":
                    self._finish(val)

    def close(self, abort: bool = False, wait_s: float = 1.0) -> None:
        """The caller has what it needs (e.g. the batch ended early).

        abort=False: let the rest of the reply arrive in the background, up to wait_s, so its tokens and cost
        are counted. abort=True (Stop pressed): stop reading at once."""
        if abort:
            self._closed.set()
            return
        with self._lock:
            if self.response is not None:
                return
            self._detached = True
            while True:  # a reply that already finished is sitting in the queue
                try:
                    kind, val = self._q.get_nowait()
                except queue.Empty:
                    break
                if kind == "done":
                    self._finish(val)
                    return
        if self._thread is not None:
            self._thread.join(wait_s)
        if self.response is None:
            self._closed.set()


def decision_prompt(state: Any, questions: dict[str, Any]) -> list[Message]:
    """The typed questions of a decision request, as a chat prompt that asks for JSON."""
    parts = state if isinstance(state, list) else [state]
    images = []
    for p in parts:
        url = p.get("image_url", {}).get("url", "") if isinstance(p, dict) else ""
        if url.startswith("data:") and ";base64," in url:
            mime, _, data = url[5:].partition(";base64,")
            images.append(Image(data, mime, 0, 0))
    asked = []
    for key, q in questions.items():
        if q["type"] == "choice":
            options = "\n".join(f"  {k}: {v}" for k, v in q["criteria"].items())
            asked.append(f'"{key}": {q["instructions"]}\n{options}\n  Answer: {{"choice": one of the keys above, '
                         '"confidence": 0 to 1}')
        else:
            asked.append(f'"{key}": {q["instructions"]}\n  Answer: {{"probability": 0 to 1 that it is true}}')
    system = ("You answer questions about a screen. Reply with one JSON object and nothing else, with these keys:\n\n"
              + "\n\n".join(asked) + "\n\nBe honest about confidence: below 0.6 when you are not sure.")
    return [Message("system", system), Message("user", "\n\n".join(p for p in parts if isinstance(p, str)), images)]


def read_decision(text: str, questions: dict[str, Any]) -> dict[str, Any]:
    """A chat model's JSON as typed answers. Anything malformed is left out, which reads as "not answered"."""
    try:
        doc = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return {}
    out: dict[str, Any] = {}
    for key, q in questions.items():
        a = doc.get(key) if isinstance(doc, dict) else None
        if not isinstance(a, dict):
            continue
        n = a.get("confidence" if q["type"] == "choice" else "probability")
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not 0 <= n <= 1:
            continue
        if q["type"] == "choice":
            if a.get("choice") in q["criteria"]:
                out[key] = {"type": "choice", "choice": a["choice"], "confidence": float(n)}
        else:
            out[key] = {"type": "noul", "noul": float(n)}
    return out


def _sizes(messages: list[Message]) -> tuple[list[str], int]:
    """The texts and the number of images in a prompt, for the cost estimate."""
    return [m.text for m in messages], sum(len(m.images) for m in messages)


def _strip_images(messages: list[Message]) -> list[Message]:
    out = []
    for m in messages:
        if m.images:
            out.append(Message(m.role, m.text + "\n(Screenshot omitted: this model cannot see images. Use the element list.)"))
        else:
            out.append(m)
    return out
