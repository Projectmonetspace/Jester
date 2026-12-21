"""Offline provider for tests, demos and dry runs. Replays a script of replies (or calls a function)."""

from __future__ import annotations

import json
from collections import deque
from typing import Any, Callable, Iterable

from .base import Decision, Provider, Request, Response, Usage


class FakeProvider(Provider):
    kind = "fake"

    def __init__(self, provider_id: str = "fake", script: Iterable[str | dict | Exception] | None = None,
                 responder: Callable[[Request], str] | None = None,
                 decisions: Iterable[dict | Exception] | None = None,
                 decider: Callable[[str, Any, dict[str, Any]], dict] | None = None, **kwargs: Any) -> None:
        super().__init__(provider_id, **kwargs)
        self.script: deque[str | dict | Exception] = deque(script or [])
        self.responder = responder
        self.requests: list[Request] = []
        self.decisions: deque[dict | Exception] = deque(decisions or [])
        self.decider = decider
        self.decided: list[tuple[str, Any, dict[str, Any]]] = []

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

    def decide(self, model: str, state: Any, questions: dict[str, Any], timeout_s: float | None = None) -> Decision:
        """Scripted answers ({key: answer}); with nothing scripted, every choice is "other" (ask the planner)."""
        self.decided.append((model, state, questions))
        if self.decisions:
            item = self.decisions.popleft()
            if isinstance(item, Exception):
                raise item
            answers = item
        elif self.decider:
            answers = self.decider(model, state, questions)
        else:
            answers = {k: ({"type": "choice", "choice": "other", "confidence": 1.0} if q.get("type") == "choice"
                           else {"type": "noul", "noul": 0.5, "confidence": 0.5}) for k, q in questions.items()}
        text = state if isinstance(state, str) else json.dumps([p for p in state if isinstance(p, str)])
        return Decision(answers, self.id, model, Usage(len(text) // 4 + 40, 0, 0.0))

    def list_models(self) -> list[dict[str, Any]]:
        return [{"id": "demo", "vision": True, "free": True}]
