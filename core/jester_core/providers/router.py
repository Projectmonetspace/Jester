"""Fallback router: walks a role's provider chain, handles 429 cooldowns, missing keys and cancellation."""

from __future__ import annotations

import concurrent.futures as cf
import json
import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from .. import budget as jbudget
from .. import reasoning
from ..config import Config, ModelInfo, expand_url
from ..secrets import get_secret, redact
from ..usage import UsageTracker
from .anthropic import AnthropicProvider
from .base import AllProvidersFailed  # noqa: F401  (re-exported: callers import it from here)
from .base import (AuthError, BadRequest, Decision, Message, Provider, ProviderError, RateLimited, Request,
                   Response)
from .fake import FakeProvider
from .gemini import GeminiProvider
from .openai_compat import OpenAICompatProvider

log = logging.getLogger("jester.router")

KINDS: dict[str, type[Provider]] = {
    "openai": OpenAICompatProvider,
    "anthropic": AnthropicProvider,
    "gemini": GeminiProvider,
    "fake": FakeProvider,
}


class Cancelled(Exception):
    """The user stopped the task while a model call was in flight."""


@dataclass
class Attempt:
    ref: str
    outcome: str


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
    cls = KINDS.get(p.get("kind", "openai"))
    if cls is None:
        raise ProviderError(f"unknown provider kind {p.get('kind')!r}", provider_id)
    key = get_secret(p.get("key_env"))
    if p.get("key_env") and not key:
        raise AuthError(f"{provider_id}: no key (set {p['key_env']})", provider_id)
    return cls(provider_id, base_url=expand_url(p.get("base_url", "")), api_key=key,
               headers=p.get("headers"), timeout_s=float(p.get("timeout_s", 60)))


class Router:
    def __init__(self, cfg: Config, usage: UsageTracker | None = None,
                 providers: dict[str, Provider] | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.cfg = cfg
        self.usage = usage or UsageTracker()
        self._providers: dict[str, Provider] = dict(providers or {})
        self._cooldown: dict[str, float] = {}   # ref -> monotonic time when usable again
        self._disabled: dict[str, str] = {}     # provider id -> reason (bad/missing key)
        self._clock = clock
        self._pool = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="jester-model")
        self.think: str | None = None           # one task's thinking for the planner (jester run --think low)
        # Spending caps, checked before every call. The agent turns the task cap on for its router; a long-lived
        # router (the conductor) has only the daily cap.
        self.budget = jbudget.Budget(cfg.limits, task_limited=False)

    def provider(self, provider_id: str) -> Provider:
        if provider_id not in self._providers:
            self._providers[provider_id] = build_provider(self.cfg, provider_id)
        return self._providers[provider_id]

    def first_available(self, role: str, chain: list[tuple[str, str]] | None = None) -> ModelInfo | None:
        for pid, model in (chain if chain is not None else self.cfg.chain(role)):
            if pid in self._disabled or self._cooldown.get(f"{pid}:{model}", 0) > self._clock():
                continue
            return self.cfg.model_info(pid, model)
        return None

    # ------------------------------------------------------------------ shared chain walking

    def _candidates(self, role: str, chain: list[tuple[str, str]] | None, attempts: list[Attempt]
                    ) -> Iterator[tuple[str, ModelInfo, Provider]]:
        chain = chain if chain is not None else self.cfg.chain(role)
        if not chain:
            raise AllProvidersFailed(f"no models configured for role {role!r}")
        for pid, model in chain:
            ref = f"{pid}:{model}"
            if pid in self._disabled:
                attempts.append(Attempt(ref, f"skipped: {self._disabled[pid]}"))
                continue
            wait = self._cooldown.get(ref, 0) - self._clock()
            if wait > 0:
                attempts.append(Attempt(ref, f"cooling down {wait:.0f}s after rate limit"))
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
        pcfg = self.cfg.providers.get(info.provider, {})
        cache_control = info.cache == "explicit" or (pcfg.get("kind") == "anthropic")
        if not pcfg.get("prompt_cache", pcfg.get("kind") == "anthropic"):
            cache_control = False
        return Request(messages=msgs, model=info.model, max_tokens=max_tokens, temperature=temperature,
                       json_mode=json_mode and info.json_mode, timeout_s=provider.timeout_s,
                       routing=info.routing, cache_control=cache_control, extra_body=self._extra(info, role))

    def thinking(self, role: str) -> str:
        """The reasoning setting for a role: only the planner may think (config, or one task's --think)."""
        if role not in ("planner", "actor"):
            return "off"
        return self.think or str((self.cfg.planner or {}).get("reasoning_effort", "off"))

    def _extra(self, info: ModelInfo, role: str = "planner") -> dict[str, Any] | None:
        """Catalogue extras, plus OpenRouter's `reasoning` field so models don't think at length by default."""
        extra = dict(info.extra_body or {})
        if info.provider == "openrouter" and "reasoning" not in extra:
            setting = self.thinking(role)
            want = reasoning.param(reasoning.model_meta(info.model), setting)
            if want:
                extra["reasoning"] = want
        return extra or None

    def _failed(self, ref: str, pid: str, e: ProviderError, attempts: list[Attempt]) -> None:
        """Record a failed attempt; rate limits cool the model down, auth errors disable the provider."""
        if isinstance(e, RateLimited):
            cool = e.retry_after if e.retry_after is not None else 30.0
            self._cooldown[ref] = self._clock() + min(cool, 3600)
            attempts.append(Attempt(ref, f"rate limited; cooling down {cool:.0f}s"))
            log.info("%s rate limited, falling back", ref)
        elif isinstance(e, AuthError):
            self._disabled[pid] = "authentication failed"
            attempts.append(Attempt(ref, redact(str(e))))
        else:
            attempts.append(Attempt(ref, redact(str(e))))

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

    def _precheck(self, role: str, ref: str, est: float) -> None:
        self.budget.check(est, self.usage.cost_usd, f"a {role} call to {ref}")

    def _cost(self, resp: Response, info: ModelInfo, est: float = 0.0, cut: bool = False) -> float | None:
        """Record a finished call. When nobody can say what it cost, the worst-case estimate is counted instead,
        so an unknown price can never slip past the caps. cut: the reply was cut off, so its size is unknown too."""
        pin, pout = (None, None) if cut else self._prices(info)
        cost = self.usage.add(resp, pin, pout)
        if cost is None and est > 0:
            self.usage.cost_usd += est
            self.usage.estimated_usd += est
            cost = est
        if cost:
            self.budget.record(cost)
        return cost

    @staticmethod
    def _all_failed(role: str, attempts: list[Attempt]) -> AllProvidersFailed:
        detail = "; ".join(f"{a.ref}: {a.outcome}" for a in attempts)
        return AllProvidersFailed(f"all models for {role!r} failed ({detail})")

    # ------------------------------------------------------------------ one-shot

    def complete(self, role: str, messages: list[Message], *, max_tokens: int = 600, json_mode: bool = False,
                 cancel: threading.Event | None = None, temperature: float = 0.2,
                 chain: list[tuple[str, str]] | None = None) -> RoutedResponse:
        attempts: list[Attempt] = []
        texts, images = _sizes(messages)
        for ref, info, provider in self._candidates(role, chain, attempts):
            est = self._estimate(info, texts, images, max_tokens)
            self._precheck(role, ref, est)
            req = self._request(info, provider, messages, max_tokens, json_mode, temperature, role)
            try:
                resp = self._call(provider, req, cancel)
            except ProviderError as e:
                self._failed(ref, info.provider, e, attempts)
                continue
            cost = self._cost(resp, info, est)
            attempts.append(Attempt(ref, "ok"))
            return RoutedResponse(resp, info, cost, attempts, info.vision and any(m.images for m in messages))
        raise self._all_failed(role, attempts)

    # ------------------------------------------------------------------ streaming

    def stream(self, role: str, messages: list[Message], *, max_tokens: int = 600, json_mode: bool = False,
               cancel: threading.Event | None = None, temperature: float = 0.2,
               chain: list[tuple[str, str]] | None = None) -> "RoutedStream":
        """Start a streamed call. Falls back to the next model on any error before the first token; after that,
        an error ends the stream (the caller re-plans on its next turn)."""
        attempts: list[Attempt] = []
        texts, images = _sizes(messages)
        for ref, info, provider in self._candidates(role, chain, attempts):
            est = self._estimate(info, texts, images, max_tokens)
            self._precheck(role, ref, est)
            req = self._request(info, provider, messages, max_tokens, json_mode, temperature, role)
            st = RoutedStream(self, provider, req, info, attempts, cancel,
                              info.vision and any(m.images for m in messages))
            st.estimate = est
            try:
                st.start()
            except ProviderError as e:
                self._failed(ref, info.provider, e, attempts)
                continue
            attempts.append(Attempt(ref, "ok"))
            return st
        raise self._all_failed(role, attempts)

    # ------------------------------------------------------------------ decisions

    def decide(self, role: str, state: Any, questions: dict[str, Any], *, cancel: threading.Event | None = None,
               chain: list[tuple[str, str]] | None = None, timeout_s: float = 15.0) -> RoutedDecision:
        """Ask the role's decision models (OpenRouter Decisions API) in order. `state` is text, or a list of
        text and image parts; images are left out for a model that can't see."""
        attempts: list[Attempt] = []
        for ref, info, provider in self._candidates(role, chain, attempts):
            sent = state
            has_images = isinstance(state, list) and any(isinstance(p, dict) for p in state)
            if has_images and not info.vision:
                sent = "\n".join(p for p in state if isinstance(p, str))
            parts = sent if isinstance(sent, list) else [sent]
            est = self._estimate(info, [p for p in parts if isinstance(p, str)] + [json.dumps(questions)],
                                 sum(isinstance(p, dict) for p in parts), 64)
            self._precheck(role, ref, est)
            try:
                if cancel is None:
                    d = provider.decide(info.model, sent, questions, timeout_s)
                else:
                    fut = self._pool.submit(provider.decide, info.model, sent, questions, timeout_s)
                    while True:
                        try:
                            d = fut.result(timeout=0.1)
                            break
                        except cf.TimeoutError:
                            if cancel.is_set():
                                fut.cancel()
                                raise Cancelled() from None
            except ProviderError as e:
                self._failed(ref, info.provider, e, attempts)
                continue
            resp = Response(text="", provider=d.provider, model=d.model, usage=d.usage, latency_ms=d.latency_ms,
                            served_by=d.served_by)
            cost = self._cost(resp, info, est)
            attempts.append(Attempt(ref, "ok"))
            return RoutedDecision(d, info, cost, attempts, has_images and info.vision)
        raise self._all_failed(role, attempts)

    def _call(self, provider: Provider, req: Request, cancel: threading.Event | None) -> Response:
        if cancel is None:
            return provider.complete(req)
        fut = self._pool.submit(provider.complete, req)
        while True:
            try:
                return fut.result(timeout=0.1)
            except cf.TimeoutError:
                if cancel.is_set():
                    fut.cancel()  # if already running, the result is simply discarded
                    raise Cancelled() from None

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class RoutedStream:
    """Iterate to get text deltas. After the iteration ends, .response and .cost_usd are set.

    The provider generator runs on a worker thread so a stop request (cancel) interrupts at once."""

    def __init__(self, router: Router, provider: Provider, req: Request, info: ModelInfo,
                 attempts: list[Attempt], cancel: threading.Event | None, sent_images: bool) -> None:
        self.router, self.provider, self.req, self.info = router, provider, req, info
        self.attempts, self.cancel, self.sent_images = attempts, cancel, sent_images
        self.response: Response | None = None
        self.cost_usd: float | None = None
        self.estimate = 0.0                # worst-case cost, counted if the provider never says what it cost
        self.ttft_ms: float | None = None
        self._q: queue.Queue[tuple[str, object]] = queue.Queue()
        self._closed = threading.Event()   # stop reading now (Stop pressed)
        self._detached = False             # the caller is done, but let the reply finish for accounting
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._first: str | None = None
        self._t0 = 0.0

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
            gen.close()
            with self._lock:
                if self.response is None:
                    # Cut off mid-reply (the user pressed Stop): tokens may still be billed, so count the call
                    # as one with an unknown price instead of silently dropping it.
                    cut = Response("", self.provider.id, self.req.model)
                    self.cost_usd = self.router._cost(cut, self.info, self.estimate, cut=True)
                    self.response = cut
        except BaseException as e:  # noqa: BLE001 - handed to the consumer thread
            self._q.put(("error", e))

    def _get(self) -> tuple[str, object]:
        while True:
            if self.cancel is not None and self.cancel.is_set():
                self.close(abort=True)
                raise Cancelled()
            try:
                return self._q.get(timeout=0.1)
            except queue.Empty:
                continue

    def start(self) -> None:
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._produce, name="jester-stream", daemon=True)
        self._thread.start()
        kind, val = self._get()
        if kind == "error":
            if isinstance(val, ProviderError):
                raise val
            raise ProviderError(f"{self.provider.id}: {type(val).__name__}: {val}", self.provider.id)
        self.ttft_ms = (time.monotonic() - self._t0) * 1000
        if kind == "done":
            with self._lock:
                self._finish(val)  # empty reply
        else:
            self._first = str(val)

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
        self.cost_usd = self.router._cost(resp, self.info, self.estimate)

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
