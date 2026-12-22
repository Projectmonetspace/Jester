"""Tasks on disk, so a crash or a closed window loses nothing and repeats nothing.

<data dir>/tasks.json holds:
- "current": the task running now, with a checkpoint after every completed action (what it did, and whether
  that action was one you approved: sent, submitted, bought, deleted…);
- "queue": tasks waiting their turn;
- "interrupted": a task that was running when Jester stopped unexpectedly, and the queue it left behind.

On the next start the interrupted task is offered back, never re-run on its own: "resume" starts it again with
the list of what was already done, and the instruction not to repeat any of it. Writes are atomic (a temporary
file, then a rename), so a crash mid-write leaves the previous state.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from .paths import data_dir
from .secrets import redact

log = logging.getLogger(__name__)
MAX_DONE = 60  # checkpoints kept per task (a task stops at 40 steps by default)


class TaskStore:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else data_dir() / "tasks.json"
        self._lock = threading.Lock()
        self.state = self._read()

    # ---------------------------------------------------------------- disk

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {"current": data.get("current"), "queue": list(data.get("queue") or []),
                        "interrupted": data.get("interrupted")}
        except (OSError, ValueError):
            pass
        return {"current": None, "queue": [], "interrupted": None}

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.warning("couldn't save the task list to %s", self.path)

    # ---------------------------------------------------------------- start of a run

    def recover(self) -> dict[str, Any] | None:
        """Call once at start-up. A task still marked as running was cut off: move it, with the queue it left,
        to "interrupted" and return it. Returns the earlier interrupted record if there is one, else None."""
        with self._lock:
            cur, queue = self.state.get("current"), self.state.get("queue") or []
            if cur or queue:
                self.state["interrupted"] = {"task": cur, "queue": queue, "at": time.time()}
                self.state["current"], self.state["queue"] = None, []
                self._write()
            return self.state.get("interrupted")

    def interrupted(self) -> dict[str, Any] | None:
        with self._lock:
            return self.state.get("interrupted")

    def take_interrupted(self) -> dict[str, Any] | None:
        """Hand the interrupted record over (to resume it) and forget it."""
        with self._lock:
            rec, self.state["interrupted"] = self.state.get("interrupted"), None
            self._write()
            return rec

    def forget_interrupted(self) -> None:
        self.take_interrupted()

    # ---------------------------------------------------------------- while running

    def save_queue(self, queue: list[tuple[str, str | None]]) -> None:
        with self._lock:
            self.state["queue"] = [{"text": t, "mode": m} for t, m in queue]
            self._write()

    def begin(self, text: str, mode: str | None, queue: list[tuple[str, str | None]]) -> None:
        with self._lock:
            self.state["current"] = {"text": text, "mode": mode, "started": time.time(), "done": []}
            self.state["queue"] = [{"text": t, "mode": m} for t, m in queue]
            self._write()

    def checkpoint(self, step: int, did: str, approved: str = "") -> None:
        """One action finished. `did` is the plain description shown on the HUD (redacted again here)."""
        with self._lock:
            cur = self.state.get("current")
            if not cur:
                return
            cur["done"] = (cur.get("done") or [])[-(MAX_DONE - 1):] + [
                {"step": step, "did": redact(did)[:160], **({"approved": approved} if approved else {})}]
            self._write()

    def current(self) -> dict[str, Any] | None:
        """The running task so far."""
        with self._lock:
            cur = self.state.get("current")
            return {**cur, "done": list(cur.get("done") or [])} if cur else None

    def end(self) -> None:
        with self._lock:
            self.state["current"] = None
            self._write()


MARK = "\n\n(Resuming:"     # splits your own words from the note: only your words set what a task may do


def _steps(done: list[Any]) -> str:
    return "\n".join(f"- {d.get('did', '')}" + (f"  [you approved this: {d['approved']}]" if d.get("approved") else "")
                     for d in done if isinstance(d, dict))


def handover_text(rec: dict[str, Any], device: str) -> str:
    """A task that was begun on your phone (or computer) and goes on here."""
    text = str(rec.get("text") or "").strip()
    if not rec.get("done"):
        return text
    return (f"{text}{MARK} the user began this task on their {device} and wants it finished here. These steps were already "
            f"done there:\n{_steps(rec['done'])}\nThis is another screen: apps, pages and drafts that were open on the {device} "
            "aren't open here. Look first, and carry on from what was already achieved. Never send, submit, buy or delete "
            "anything a second time. If you can't tell whether a step happened, ask.)")


def resume_text(rec: dict[str, Any]) -> str | None:
    """The task to run again after a crash: the original words plus what was already done."""
    task = (rec or {}).get("task") or {}
    text = str(task.get("text") or "").strip()
    if not text:
        return None
    done = task.get("done") or []
    if not done:
        return text
    return (f"{text}{MARK} Jester stopped unexpectedly part-way through this task. These steps were "
            "already done:\n" + _steps(done) + "\nLook at the screen first and carry on from where it stopped. "
            "Do not repeat a step that is already done, and never send, submit, buy or delete anything a second "
            "time. If you can't tell whether a step happened, ask.)")
