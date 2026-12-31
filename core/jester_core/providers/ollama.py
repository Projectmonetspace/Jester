"""Ollama's own chat API (POST /api/chat).

Its OpenAI-compatible one has no way to say how long a question may be. Ollama then takes a length from the graphics card's memory, 4,096
tokens on most computers, and drops the beginning of anything longer without a word: Jester's instructions. Here Jester says the length,
asks Ollama to refuse rather than cut, and gives more room when it does.
"""
from __future__ import annotations

import dataclasses
import json
import re
import time
from typing import Any, Generator

from .base import BadRequest, ProviderError, Request, Response, Usage, raise_for_status
from .openai_compat import OpenAICompatProvider

ROOM = 8192               # tokens for question and answer. Each doubling costs memory, and Ollama loads the model again for it
MOST = 131072
_TOO_LONG = re.compile(r"\((\d+) tokens\) exceeds the available context size|exceeds? .{0,40}context", re.I)


def _ollamas(line: str) -> bool:
    """Some servers answer every address, in their own way."""
    try:
        part = json.loads(line)
    except ValueError:
        return False
    return isinstance(part, dict) and not {"message", "done", "error"}.isdisjoint(part)


class OllamaProvider(OpenAICompatProvider):
    """Falls back to the OpenAI-compatible API where the server at that address isn't Ollama."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.native = True
        self.room: dict[str, int] = {}

    def _more(self, req: Request, tokens: int = 0) -> bool:
        """More room for this model from now on. False when there is no more to give."""
        now = self.room.get(req.model, ROOM)
        want = now
        while want < MOST and want < (tokens + req.max_tokens if tokens else now * 2):
            want *= 2
        self.room[req.model] = want
        return want > now

    def _native_body(self, req: Request, stream: bool) -> dict[str, Any]:
        extra = dict(req.extra_body or {})
        body: dict[str, Any] = {
            "model": req.model, "stream": stream, "truncate": False,
            "messages": [{"role": m.role, "content": m.text, **({"images": [im.data_b64 for im in m.images]} if m.images else {})}
                         for m in req.messages],
            "options": {"num_ctx": self.room.get(req.model, ROOM), "num_predict": req.max_tokens, "temperature": req.temperature,
                        **(extra.pop("options", None) or {})},
        }
        if req.json_mode:
            body["format"] = "json"
        effort = extra.pop("reasoning_effort", None)
        if effort is not None:
            extra.setdefault("think", effort != "none")
        return {**extra, **body}

    def _send(self, req: Request, stream: bool) -> Generator[str, None, Response]:
        import httpx
        t0 = time.monotonic()
        text: list[str] = []
        ttft, last, first = None, {}, True
        base = self.base_url.rstrip("/").removesuffix("/v1")
        try:
            with self._client_or_new().stream("POST", f"{base}/api/chat", headers=self._headers(),
                                              json=self._native_body(req, stream), timeout=req.timeout_s) as r:
                if r.status_code >= 400:
                    r.read()
                    raise_for_status(r.status_code, r.text, self.id, r.headers.get("retry-after"))
                for line in r.iter_lines():
                    if not line.strip():
                        continue
                    if first and not _ollamas(line):
                        raise BadRequest(f"{self.id}: this isn't Ollama's API", self.id, 404)
                    first = False
                    part = json.loads(line)
                    if part.get("error"):
                        raise ProviderError(f"{self.id}: {str(part['error'])[:200]}", self.id)
                    if new := (part.get("message") or {}).get("content"):
                        ttft = ttft or (time.monotonic() - t0) * 1000
                        text.append(new)
                        yield new
                    if part.get("done"):
                        last = part
        except httpx.TimeoutException as e:
            raise ProviderError(f"{self.id}: timed out", self.id) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.id}: connection failed ({type(e).__name__})", self.id) from e
        except (ValueError, AttributeError, TypeError) as e:
            raise ProviderError(f"{self.id}: unexpected response shape", self.id) from e
        if not last:
            raise ProviderError(f"{self.id}: the answer broke off", self.id)
        asked = int(last.get("prompt_eval_count") or 0)
        if asked + req.max_tokens > self.room.get(req.model, ROOM):
            self._more(req, asked)                 # it fitted, but a long answer next time wouldn't
        return Response(text="".join(text), provider=self.id, model=str(last.get("model") or req.model),
                        usage=Usage(asked, int(last.get("eval_count") or 0)), raw=last,
                        latency_ms=(time.monotonic() - t0) * 1000, ttft_ms=ttft)

    def _ask(self, req: Request, stream: bool) -> Generator[str, None, Response]:
        """Nothing has been yielded when it is refused, so asking again is safe."""
        while True:
            try:
                return (yield from self._send(req, stream))
            except BadRequest as e:
                said = str(e)
                if long := _TOO_LONG.search(said):
                    if self._more(req, int(long[1] or 0)):
                        continue
                    raise BadRequest(f"{self.id}: this is too long for {req.model}", self.id, e.status) from e
                if "does not support thinking" in said and (req.extra_body or {}).get("think"):
                    req = dataclasses.replace(req, extra_body={k: v for k, v in (req.extra_body or {}).items() if k != "think"})
                    continue
                if e.status == 404 and "model" not in said:
                    self.native = False           # LM Studio, llama.cpp and others at this address
                raise

    def _old(self, req: Request) -> Request:
        extra = dict(req.extra_body or {})
        if extra.pop("think", None) is False:
            extra.setdefault("reasoning_effort", "none")
        extra.pop("options", None)
        return dataclasses.replace(req, extra_body=extra or None)

    def _complete_once(self, req: Request) -> Response:
        if self.native:
            answer = self._ask(req, False)
            try:
                while True:
                    next(answer)
            except StopIteration as done:
                return done.value
            except BadRequest:
                if self.native:
                    raise
        return super()._complete_once(self._old(req))

    def _stream_once(self, req: Request, started: list[bool]) -> Generator[str, None, Response]:
        if self.native:
            answer = self._ask(req, True)
            try:
                while True:
                    new = next(answer)
                    started[0] = True
                    yield new
            except StopIteration as done:
                return done.value
            except BadRequest:
                if self.native:
                    raise
            finally:
                answer.close()
        return (yield from super()._stream_once(self._old(req), started))
