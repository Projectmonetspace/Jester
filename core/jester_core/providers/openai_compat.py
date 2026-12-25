"""OpenAI Chat Completions wire format. Covers Ollama, LM Studio, Groq, OpenRouter, Cerebras, Mistral,
GitHub Models, NVIDIA NIM, Cloudflare, Hugging Face, SambaNova, Together, OpenAI, xAI, DeepSeek."""

from __future__ import annotations

import dataclasses
import json
import time
from typing import TYPE_CHECKING, Any, Generator

if TYPE_CHECKING:
    import httpx

from .base import (BadRequest, Decision, Message, Provider, ProviderError, Request, Response, Usage,
                   http_client, raise_for_status)


def _content(m: Message, cache_control: bool = False) -> Any:
    if not m.images and not (cache_control and m.cache and m.text):
        return m.text
    parts: list[dict[str, Any]] = [{"type": "text", "text": m.text}] if m.text else []
    if cache_control and m.cache and parts:
        # OpenRouter passes this through to hosts that need explicit breakpoints (Alibaba Qwen, Anthropic,
        # Gemini); hosts that cache automatically (DeepSeek) ignore it.
        parts[-1]["cache_control"] = {"type": "ephemeral"}
    for im in m.images:
        parts.append({"type": "image_url", "image_url": {"url": f"data:{im.mime};base64,{im.data_b64}"}})
    return parts


def _sent_reasoning(req: Request) -> bool:
    return bool(req.extra_body and "reasoning" in req.extra_body)


def _without_reasoning(req: Request) -> Request:
    """The same request with a gentler reasoning field, for a host that rejects it: "off" becomes a low effort
    (so the model doesn't fall back to thinking at length), a low effort is dropped."""
    from ..reasoning import softer

    sent = (req.extra_body or {}).get("reasoning")
    extra = {k: v for k, v in (req.extra_body or {}).items() if k != "reasoning"}
    retry = softer(sent)
    if retry:
        extra["reasoning"] = retry
    return dataclasses.replace(req, extra_body=extra or None)


def _usage(u: Any) -> Usage:
    u = u if isinstance(u, dict) else {}
    details = u.get("completion_tokens_details")
    thought = details.get("reasoning_tokens") if isinstance(details, dict) else 0
    return Usage(int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0),
                 float(u["cost"]) if isinstance(u.get("cost"), (int, float)) else None, int(thought or 0))


def _served_by(data: dict[str, Any]) -> str | None:
    v = data.get("provider")
    return v if isinstance(v, str) and v else None


class OpenAICompatProvider(Provider):
    kind = "openai"

    def __init__(self, *args: Any, client: httpx.Client | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._client = client

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", **self.headers}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _client_or_new(self) -> httpx.Client:
        if self._client is None:
            self._client = http_client(self.timeout_s)
        return self._client

    def _body(self, req: Request, stream: bool = False) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": req.model,
            "messages": [{"role": m.role, "content": _content(m, req.cache_control)} for m in req.messages],
            "max_tokens": req.max_tokens,
            "temperature": req.temperature,
        }
        if req.json_mode:
            body["response_format"] = {"type": "json_object"}
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        if self.id == "openrouter":
            body["usage"] = {"include": True}
            if req.routing:
                body["provider"] = dict(req.routing)
        if req.extra_body:
            for k, v in req.extra_body.items():
                body.setdefault(k, v)
        return body

    def _complete(self, req: Request) -> Response:
        while True:
            try:
                return self._complete_once(req)
            except BadRequest:
                if not _sent_reasoning(req):
                    raise
                req = _without_reasoning(req)

    def _complete_once(self, req: Request) -> Response:
        import httpx
        try:
            r = self._client_or_new().post(f"{self.base_url}/chat/completions", headers=self._headers(),
                                           json=self._body(req), timeout=req.timeout_s)
        except httpx.TimeoutException as e:
            raise ProviderError(f"{self.id}: timed out", self.id) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.id}: connection failed ({type(e).__name__})", self.id) from e
        raise_for_status(r.status_code, r.text, self.id, r.headers.get("retry-after"))
        try:
            data = r.json()
            text = data["choices"][0]["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"{self.id}: unexpected response shape", self.id) from e
        if isinstance(text, list):  # some servers return content parts
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        return Response(text=text, provider=self.id, model=data.get("model") or req.model,
                        usage=_usage(data.get("usage")), raw=data,
                        served_by=_served_by(data))

    def decide(self, model: str, state: Any, questions: dict[str, Any], timeout_s: float | None = None) -> Decision:
        """OpenRouter's Decisions API (POST /api/v1/decisions), separate from chat completions."""
        import httpx
        if self.id != "openrouter":
            raise BadRequest(f"{self.id}: no Decisions API", self.id)
        t0 = time.monotonic()
        try:
            r = self._client_or_new().post(f"{self.base_url}/decisions", headers=self._headers(),
                                           json={"model": model, "state": state, "questions": questions},
                                           timeout=timeout_s or self.timeout_s)
        except httpx.TimeoutException as e:
            raise ProviderError(f"{self.id}: timed out", self.id) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.id}: connection failed ({type(e).__name__})", self.id) from e
        raise_for_status(r.status_code, r.text, self.id, r.headers.get("retry-after"))
        try:
            data = r.json()
            answers = data["answers"]
            if not isinstance(answers, dict):
                raise TypeError("answers")
        except (ValueError, KeyError, TypeError) as e:
            raise ProviderError(f"{self.id}: unexpected decisions reply", self.id) from e
        u = data.get("usage") or {}
        usage = Usage(int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0),
                      float(u["cost"]) if isinstance(u.get("cost"), (int, float)) else None)
        return Decision(answers, self.id, data.get("model") or model, usage, (time.monotonic() - t0) * 1000,
                        _served_by(data), data)

    def stream(self, req: Request) -> Generator[str, None, Response]:
        """Yield text deltas as they arrive (server-sent events); return the final Response."""
        started = [False]
        while True:
            try:
                return (yield from self._stream_once(req, started))
            except BadRequest:
                if started[0] or not _sent_reasoning(req):
                    raise
                req = _without_reasoning(req)

    def _stream_once(self, req: Request, started: list[bool]) -> Generator[str, None, Response]:
        import httpx
        t0 = time.monotonic()
        text: list[str] = []
        usage = Usage()
        model, served_by, ttft = req.model, None, None
        try:
            with self._client_or_new().stream("POST", f"{self.base_url}/chat/completions", headers=self._headers(),
                                              json=self._body(req, stream=True), timeout=req.timeout_s) as r:
                if r.status_code >= 400:
                    r.read()
                    raise_for_status(r.status_code, r.text, self.id, r.headers.get("retry-after"))
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("error"):
                        raise ProviderError(f"{self.id}: stream error {str(chunk['error'])[:200]}", self.id)
                    model = chunk.get("model") or model
                    served_by = _served_by(chunk) or served_by
                    u = chunk.get("usage")
                    if isinstance(u, dict):
                        usage = _usage(u)
                    for ch in chunk.get("choices") or []:
                        delta = (ch.get("delta") or {}).get("content")
                        if delta:
                            if ttft is None:
                                ttft = (time.monotonic() - t0) * 1000
                            text.append(delta)
                            started[0] = True
                            yield delta
        except httpx.TimeoutException as e:
            raise ProviderError(f"{self.id}: timed out", self.id) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.id}: connection failed ({type(e).__name__})", self.id) from e
        return Response(text="".join(text), provider=self.id, model=model, usage=usage,
                        latency_ms=(time.monotonic() - t0) * 1000, served_by=served_by, ttft_ms=ttft)

    def list_models(self) -> list[dict[str, Any]]:
        out = self._models(f"{self.base_url}/models")
        if self.id == "openrouter":
            # Decision models are listed apart from chat models.
            try:
                for e in self._models(f"{self.base_url}/models", {"output_modalities": "decisions"}):
                    e["decisions"] = True
                    out.append(e)
            except ProviderError:
                pass
        return out

    def _models(self, url: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        r = self._client_or_new().get(url, headers=self._headers(), params=params, timeout=20)
        raise_for_status(r.status_code, r.text, self.id)
        data = r.json()
        items = data.get("data", data if isinstance(data, list) else [])
        out = []
        for m in items:
            mid = m.get("id") or m.get("name")
            if not mid:
                continue
            entry: dict[str, Any] = {"id": mid}
            arch = m.get("architecture") or {}
            mods = arch.get("input_modalities")
            if isinstance(mods, list):
                entry["vision"] = "image" in mods
            pricing = m.get("pricing") or {}
            try:
                if pricing:
                    entry["price_in"] = float(pricing.get("prompt", 0)) * 1e6
                    entry["price_out"] = float(pricing.get("completion", 0)) * 1e6
                    entry["free"] = all(float(v or 0) == 0 for k, v in pricing.items() if k != "overrides")
                    if entry["price_in"] < 0 or entry["price_out"] < 0:   # a router: its price varies
                        entry["price_in"] = entry["price_out"] = None
                        entry["free"] = False
            except (TypeError, ValueError):
                pass
            if mid.endswith(":free"):
                entry["free"] = True
            out.append(entry)
        return out
