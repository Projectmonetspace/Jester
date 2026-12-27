"""Step log: one JSON line per event in <log dir>/<task_id>/steps.jsonl, plus screenshots if you turn them on.

Every string goes through secrets.redact before it is written, and typed text the gate marked as a credential
is never stored (the agent never types it anyway). Screenshots are off by default (`[log] screenshots = true`
saves them, with password fields blacked out). Task folders older than `keep_days` are deleted when a new task
starts. Records follow spec/schema/step-log.schema.json.
"""

from __future__ import annotations

import io
import json
import threading
import logging
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from . import vault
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


_pruned: dict[str, tuple[float, float]] = {}
_prune_lock = threading.Lock()


def _prune_due(root: str, days: float) -> bool:
    with _prune_lock:
        now = time.monotonic()
        last, previous = _pruned.get(root, (0, 0))
        if days == previous and now - last < min(6 * 3600, days * 86400):
            return False
        _pruned[root] = now, days
        return True


def prune(directory: str | Path | None = None, keep_days: float = 7, now: float | None = None) -> int:
    """Delete task folders (and their screenshots) not touched for keep_days. 0 keeps everything. Returns the
    number removed. Only folders that look like Jester task logs (they hold steps.jsonl) are touched."""
    if not keep_days or keep_days <= 0:
        return 0
    root = Path(directory or log_dir())
    cutoff = (now if now is not None else time.time()) - keep_days * 86400
    removed = 0
    try:
        entries = list(root.iterdir())
    except OSError:
        return 0
    for d in entries:
        try:
            if d.is_dir() and not d.is_symlink() and (d / "steps.jsonl").is_file() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d)
                removed += 1
        except OSError:
            logging.getLogger(__name__).debug("couldn't remove old log %s", d, exc_info=True)
    return removed


def mask(image: Any, rects: list[tuple[float, float, float, float]]) -> Any:
    """A copy of the image with each (x, y, w, h) rect painted black (password fields in saved screenshots)."""
    if not rects:
        return image
    from PIL import ImageDraw

    out = image.copy()
    draw = ImageDraw.Draw(out)
    for x, y, w, h in rects:
        draw.rectangle([int(x) - 2, int(y) - 2, int(x + w) + 2, int(y + h) + 2], fill="black")
    return out


def read(folder: str | Path) -> list[dict[str, Any]]:
    """The steps of one task, encrypted or not. Lines that can't be read are left out."""
    d, out = Path(folder), []
    for line in (d / "steps.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(vault.open_line(line, d.name)))
        except (OSError, ValueError):
            continue
    return out


def new_task_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


class StepLogger:
    def __init__(self, task_id: str, directory: str | Path | None = None, screenshots: bool = False,
                 enabled: bool = True, keep_days: float = 0) -> None:
        self.task_id = task_id
        self.enabled = enabled
        self.screenshots = screenshots
        self.dir = Path(directory or log_dir()) / task_id
        self.records: list[dict[str, Any]] = []
        root = str(self.dir.parent)
        if enabled and keep_days > 0 and _prune_due(root, keep_days):
            prune(root, keep_days)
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
            self._fh.write(vault.seal_line(json.dumps(rec, ensure_ascii=False), self.task_id) + "\n")
            self._fh.flush()
        return rec

    def screenshot(self, step: int, image: Any, suffix: str = "",
                   hide: list[tuple[float, float, float, float]] | None = None) -> str | None:
        """Save a frame (PIL image) as JPEG, with `hide` rects (image pixels) blacked out; returns the path
        relative to the task folder. Nothing is written unless screenshots are on."""
        if not (self.enabled and self.screenshots and image is not None):
            return None
        name = f"step{step:03d}{suffix}.jpg"
        img = image.convert("RGB") if image.mode != "RGB" else image
        img = mask(img, hide or [])
        with io.BytesIO() as buf:
            img.save(buf, "JPEG", quality=60)
            return vault.write_bytes(self.dir / name, buf.getvalue()).name

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None
