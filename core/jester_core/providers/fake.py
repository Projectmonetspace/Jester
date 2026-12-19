"""Offline provider for tests, demos and dry runs. Replays a script of replies (or calls a function)."""

from __future__ import annotations

import json
from collections import deque
from typing import Any, Callable, Iterable

from .base import Provider, Request, Response, Usage


class FakeProvider(Provider):
    kind = "fake"

    def __init__(self, provider_id: str = "fake", script: Iterable[str | dict | Exception] | None = None,
                 responder: Callable[[Request], str] | None = None, **kwargs: Any) -> None:
        super().__init__(provider_id, **kwargs)
        self.script: deque[str | dict | Exception] = deque(script or [])
        self.responder = responder
        self.requests: list[Request] = []

    def _complete(self, req: Request) -> Response:
        self.requests.append(req)
        if self.script:
            item = self.script.popleft()
            if isinstance(item, Exception):
                raise item
            text = json.dumps(item) if isinstance(item, dict) else item
        elif self.responder:
            text = self.responder(req)
        else:
            text = json.dumps({"action": "done", "summary": "Demo finished", "success": True})
        tokens_in = sum(len(m.text) // 4 + 500 * len(m.images) for m in req.messages)
        return Response(text=text, provider=self.id, model=req.model,
                        usage=Usage(tokens_in, max(1, len(text) // 4), 0.0))

    def list_models(self) -> list[dict[str, Any]]:
        return [{"id": "demo", "vision": True, "free": True}]
