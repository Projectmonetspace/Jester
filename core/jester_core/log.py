"""Step log: one JSON line per event in <log dir>/<task_id>/steps.jsonl, plus the screenshots.

Every string goes through secrets.redact before it is written, and typed text the gate marked as a credential
is never stored (the agent never types it anyway). Records follow spec/schema/step-log.schema.json.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from .paths import log_dir
from .secrets import redact


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        return redact(v)
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


def new_task_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


class StepLogger:
    def __init__(self, task_id: str, directory: str | Path | None = None, screenshots: bool = True,
                 enabled: bool = True) -> None:
        self.task_id = task_id
        self.enabled = enabled
        self.screenshots = screenshots
        self.dir = Path(directory or log_dir()) / task_id
        self.records: list[dict[str, Any]] = []
        if enabled:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._fh = open(self.dir / "steps.jsonl", "a", encoding="utf-8")
        else:
            self._fh = None

    def write(self, step: int, kind: str, **fields: Any) -> dict[str, Any]:
        rec: dict[str, Any] = {"task_id": self.task_id, "step": step, "ts": round(time.time(), 3), "kind": kind}
        rec.update({k: _clean(v) for k, v in fields.items() if v is not None})
        self.records.append(rec)
        if self._fh:
            self._fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._fh.flush()
        return rec

    def screenshot(self, step: int, image: Any, suffix: str = "") -> str | None:
        """Save a frame (PIL image) as JPEG; returns the path relative to the task folder."""
        if not (self.enabled and self.screenshots and image is not None):
            return None
        name = f"step{step:03d}{suffix}.jpg"
        img = image.convert("RGB") if image.mode != "RGB" else image
        img.save(self.dir / name, "JPEG", quality=60)
        return name

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None
