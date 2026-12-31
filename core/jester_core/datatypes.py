"""Plain data types shared across the core."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Platform = Literal["desktop", "browser", "window", "files", "android"]


@dataclass
class Element:
    id: int
    role: str
    bounds: tuple[float, float, float, float]  # x, y, w, h in screen pixels
    name: str = ""
    value: str = ""
    description: str = ""
    enabled: bool = True
    focused: bool = False
    editable: bool = False
    clickable: bool = False
    checked: bool | None = None
    password: bool = False
    filled: bool = False      # a password field with something in it: never what, and False also when nobody can tell
    selected: bool = False
    native_id: str = ""
    shown: str | None = None  # what a model gets to see in place of `value` (a terminal: without passwords and keys)
    options: list[str] = field(default_factory=list)  # of a drop-down, where it can't be opened to see them

    @property
    def center(self) -> tuple[float, float]:
        x, y, w, h = self.bounds
        return x + w / 2, y + h / 2

    def label(self) -> str:
        return (self.name or self.description or self.for_model() or "").strip()

    def for_model(self) -> str:
        return self.value if self.shown is None else self.shown

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"id": self.id, "role": self.role, "bounds": list(self.bounds)}
        for k in ("name", "value", "description", "native_id"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        for k in ("enabled", "focused", "editable", "clickable", "password", "selected"):
            d[k] = getattr(self, k)
        if self.filled:
            d["filled"] = True
        if self.options:
            d["options"] = self.options
        if self.checked is not None:
            d["checked"] = self.checked
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Element":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        known["bounds"] = tuple(d["bounds"])
        return cls(**known)


@dataclass
class Observation:
    platform: Platform
    width: int
    height: int
    elements: list[Element] = field(default_factory=list)
    timestamp: float = 0.0
    app: str = ""
    window_title: str = ""
    a11y_available: bool = True
    image: Any = None  # PIL.Image.Image of the full screen, or None
    frame_hash: str = ""
    changed: bool = True
    scale: float = 1.0

    def element(self, eid: int) -> Element | None:
        for e in self.elements:
            if e.id == eid:
                return e
        return None

    def focused(self) -> Element | None:
        return next((e for e in self.elements if e.focused), None)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "platform": self.platform,
            "timestamp": self.timestamp,
            "screen": {"width": self.width, "height": self.height, "scale": self.scale},
            "elements": [e.to_dict() for e in self.elements],
            "a11y_available": self.a11y_available,
        }
        if self.app:
            d["app"] = self.app
        if self.window_title:
            d["window_title"] = self.window_title
        if self.frame_hash:
            d["frame"] = {"hash": self.frame_hash, "changed": self.changed}
        return d


class DeviceLost(Exception):
    """The screen this task works on is gone (a worker's connection dropped). The message is for the user."""


@dataclass
class ActionResult:
    ok: bool
    error: str = ""
    data: dict[str, Any] = field(default_factory=dict)
