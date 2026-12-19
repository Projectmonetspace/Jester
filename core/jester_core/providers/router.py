"""Fallback router: walks a role's provider chain, handles 429 cooldowns, missing keys and cancellation."""

from __future__ import annotations

import concurrent.futures as cf
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from ..config import Config, ModelInfo, expand_url
from ..secrets import get_secret, redact
from ..usage import UsageTracker
from .anthropic import AnthropicProvider
from .base import AuthError, BadRequest, Message, Provider, ProviderError, RateLimited, Request, Response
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


class AllProvidersFailed(ProviderError):
    retryable = False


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

    def provider(self, provider_id: str) -> Provider:
        if provider_id not in self._providers:
            self._providers[provider_id] = build_provider(self.cfg, provider_id)
        return self._providers[provider_id]

    def first_available(self, role: str) -> ModelInfo | None:
        for pid, model in self.cfg.chain(role):
            if pid in self._disabled or self._cooldown.get(f"{pid}:{model}", 0) > self._clock():
                continue
            return self.cfg.model_info(pid, model)
        return None

    def complete(self, role: str, messages: list[Message], *, max_tokens: int = 600, json_mode: bool = False,
                 cancel: threading.Event | None = None, temperature: float = 0.2) -> RoutedResponse:
        chain = self.cfg.chain(role)
        if not chain:
            raise AllProvidersFailed(f"no models configured for role {role!r}")
        attempts: list[Attempt] = []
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
            msgs = messages if info.vision else _strip_images(messages)
            sent_images = info.vision and any(m.images for m in messages)
            req = Request(messages=msgs, model=model, max_tokens=max_tokens, temperature=temperature,
                          json_mode=json_mode and info.json_mode, timeout_s=provider.timeout_s)
            try:
                resp = self._call(provider, req, cancel)
            except RateLimited as e:
                cool = e.retry_after if e.retry_after is not None else 30.0
                self._cooldown[ref] = self._clock() + min(cool, 3600)
                attempts.append(Attempt(ref, f"rate limited; cooling down {cool:.0f}s"))
                log.info("%s rate limited, falling back", ref)
                continue
            except AuthError as e:
                self._disabled[pid] = "authentication failed"
                attempts.append(Attempt(ref, redact(str(e))))
                continue
            except BadRequest as e:
                attempts.append(Attempt(ref, redact(str(e))))
                continue
            except ProviderError as e:
                attempts.append(Attempt(ref, redact(str(e))))
                continue
            cost = self.usage.add(resp, info.price_in, info.price_out)
            attempts.append(Attempt(ref, "ok"))
            return RoutedResponse(resp, info, cost, attempts, sent_images)
        detail = "; ".join(f"{a.ref}: {a.outcome}" for a in attempts)
        raise AllProvidersFailed(f"all models for {role!r} failed ({detail})")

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


def _strip_images(messages: list[Message]) -> list[Message]:
    out = []
    for m in messages:
        if m.images:
            out.append(Message(m.role, m.text + "\n(Screenshot omitted: this model cannot see images. Use the element list.)"))
        else:
            out.append(m)
    return out
