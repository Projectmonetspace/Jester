"""The HUD's view model: turns a hud-state document (spec/schema/hud-state.schema.json)
into exactly what the HUD draws. Pure Python so it is easy to test."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

STATES = ("hidden", "listening", "thinking", "acting", "pointing", "approval", "paused", "done", "ready", "error")
PILL_CHARS = 40

DEFAULT_BUTTONS: dict[str, list[str]] = {
    "hidden": [],
    "listening": ["stop"],
    "thinking": ["stop"],
    "acting": ["stop"],
    "pointing": ["done"],
    "approval": ["approve", "cancel"],
    "paused": ["resume", "stop"],
    "done": [],
    "ready": ["hide"],
    "error": ["retry"],
}

BUTTON_LABELS = {"stop": "Stop", "done": "Got it", "approve": "Approve", "cancel": "Cancel",
                 "resume": "Resume", "retry": "Retry", "hide": "Hide", "clear": "Clear",
                 "show": "Show tab", "start": "Start now", "skip": "Skip"}

DEFAULT_TEXT = {"listening": "Listening…", "thinking": "Thinking…", "acting": "Working…",
                "pointing": "Here it is", "approval": "Allow this?", "paused": "Paused",
                "done": "Done", "ready": "Ready for the next task", "error": "Something went wrong"}


def clip(text: str, limit: int = PILL_CHARS) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


@dataclass
class HudModel:
    state: str = "hidden"
    text: str = ""
    level: float = 0.0
    task: str = ""
    steps: list[dict[str, str]] = field(default_factory=list)
    model: str = ""
    tokens: int = 0
    cost_usd: float | None = None
    cost_limit_usd: float | None = 0.05      # None: no limit. 0: free models only
    approval: dict[str, Any] | None = None
    point: dict[str, Any] | None = None
    cursor: dict[str, Any] | None = None
    buttons: list[str] = field(default_factory=list)
    auto_hide_ms: int = 0
    warning: str = ""
    transcript: str = ""
    queue: list[str] = field(default_factory=list)
    models: list[str] = field(default_factory=list)   # after a task: a line for each model that really ran

    @classmethod
    def from_doc(cls, doc: dict[str, Any], prev: HudModel | None = None) -> HudModel:
        state = doc.get("state", "hidden")
        if state not in STATES:
            state = "error"
        keep = prev or cls()
        m = cls(
            state=state,
            text=str(doc.get("text") or ""),
            level=float(min(max(doc.get("level", 0.0) or 0.0, 0.0), 1.0)),
            task=str(doc.get("task", keep.task) or ""),
            steps=[dict(s) for s in (doc.get("steps", keep.steps) or [])][-5:],
            model=str(doc.get("model", keep.model) or ""),
            tokens=int(doc.get("tokens", keep.tokens) or 0),
            cost_usd=doc.get("cost_usd", keep.cost_usd),
            cost_limit_usd=None if doc.get("cost_limit_usd", keep.cost_limit_usd) is None else float(
                doc.get("cost_limit_usd", keep.cost_limit_usd)),
            approval=doc.get("approval"),
            point=doc.get("point"),
            cursor=doc.get("cursor"),
            buttons=list(doc["buttons"]) if "buttons" in doc else list(DEFAULT_BUTTONS[state]),
            auto_hide_ms=int(doc["auto_hide_ms"] if doc.get("auto_hide_ms") is not None
                             else (3000 if state == "done" else 0)),
            warning=str(doc.get("warning") or ""),
            transcript=str(doc.get("transcript") or ""),
            queue=[str(q) for q in (doc.get("queue", keep.queue) or [])][:20],
            # kept until the next task starts working
            models=[str(x) for x in (doc.get("models", [] if state in ("thinking", "acting") else keep.models) or [])][:8],
        )
        if state == "approval" and "stop" in m.buttons and len(m.buttons) > 2:
            m.buttons.remove("stop")  # the pill has room for two choices
        return m

    @property
    def pill_text(self) -> str:
        if self.state == "listening" and self.transcript:
            from jester_core.voice import listening_text
            return listening_text(self.transcript, PILL_CHARS)
        if self.state == "approval" and self.approval and not self.text:
            return clip(self.approval.get("prompt", ""))
        return clip(self.text or DEFAULT_TEXT.get(self.state, ""))

    @property
    def approval_timeout_s(self) -> float:
        if self.approval:
            return max(1.0, self.approval.get("timeout_ms", 5000) / 1000)
        return 5.0

    @property
    def cost_text(self) -> str:
        if self.cost_usd is None:
            return "cost unknown"
        return f"${self.cost_usd:.4f}" if self.cost_usd < 0.1 else f"${self.cost_usd:.2f}"

    @property
    def tokens_text(self) -> str:
        t = self.tokens
        return f"{t / 1000:.1f}k tokens" if t >= 1000 else f"{t} tokens"
