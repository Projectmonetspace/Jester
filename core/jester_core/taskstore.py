"""Tasks on disk, so a crash or a closed window loses nothing and repeats nothing.

<data dir>/tasks.json holds:
- "current": the task running now, with a checkpoint after every completed action (what it did, and whether
  that action was one you approved: sent, submitted, bought, deleted…) and the exact values it keeps (kept.py);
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

from . import vault
from .paths import data_dir
from .secrets import redact

log = logging.getLogger(__name__)
MAX_DONE = 60  # checkpoints kept per task (a task stops at 40 steps by default)


class TaskStore:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else data_dir() / "tasks.json"
        self._lock = threading.Lock()
        self.state = self._read()
        self._dirty = False

    # ---------------------------------------------------------------- disk

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(vault.read(self.path))
            if isinstance(data, dict):
                return {"current": data.get("current"), "queue": list(data.get("queue") or []),
                        "interrupted": data.get("interrupted")}
        except (OSError, ValueError):
            pass
        return {"current": None, "queue": [], "interrupted": None}

    def _write(self) -> None:
        try:
            vault.write(self.path, json.dumps(self.state, ensure_ascii=False, indent=1))
            self._dirty = False
        except OSError:
            self._dirty = True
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
            items = [{"text": t, "mode": m} for t, m in queue]
            if not self._dirty and items == self.state["queue"]:
                return
            self.state["queue"] = items
            self._write()

    def begin(self, text: str, mode: str | None, queue: list[tuple[str, str | None]], done: list[Any] | None = None,
              kept: dict[str, str] | None = None) -> None:
        """done, kept: what an earlier run of it did already, and the exact values it kept (kept.py); cut off again, it still
        knows them."""
        with self._lock:
            self.state["current"] = {"text": text, "mode": mode, "started": time.time(),
                                     "done": [{**d, "did": redact(str(d.get("did") or ""))[:160]} for d in done or [] if isinstance(d, dict)][-MAX_DONE:],
                                     **({"kept": dict(kept)} if kept else {})}
            self.state["queue"] = [{"text": t, "mode": m} for t, m in queue]
            self._write()

    def checkpoint(self, step: int, did: str, approved: str = "") -> None:
        """One action finished. `did` is the plain description shown on the HUD (redacted again here)."""
        with self._lock:
            cur = self.state.get("current")
            if not cur:
                return
            self._settle(cur, step)
            cur["done"] = (cur.get("done") or [])[-(MAX_DONE - 1):] + [
                {"step": step, "did": redact(did)[:160], **({"approved": approved} if approved else {})}]
            self._write()

    def keep(self, kept: dict[str, str]) -> None:
        """The exact values the running task keeps now."""
        with self._lock:
            if cur := self.state.get("current"):
                cur["kept"] = dict(kept)
                self._write()

    def intent(self, step: int, did: str, approved: str) -> None:
        """Something you approved is about to happen. Written down first: after a crash right then, nobody can tell whether it
        did, and it must not simply be done again."""
        with self._lock:
            cur = self.state.get("current")
            if cur:
                self._settle(cur, step)
                cur["doing"] = {"step": step, "did": redact(did)[:160], "approved": approved}
                self._write()

    @staticmethod
    def _settle(cur: dict[str, Any], step: int) -> None:
        """What was about to happen before this: the same step has happened now; an earlier one failed, and may have worked."""
        doing = cur.pop("doing", None)
        if isinstance(doing, dict) and doing.get("step") != step:
            cur["done"] = (cur.get("done") or [])[-(MAX_DONE - 1):] + [{**doing, "unsure": True}]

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


def done_steps(task: dict[str, Any]) -> list[dict[str, Any]]:
    """What a cut-off task did, with the step it was cut off in at the end ("unsure")."""
    doing = task.get("doing")
    return [d for d in task.get("done") or [] if isinstance(d, dict)] + ([{**doing, "unsure": True}] if isinstance(doing, dict) else [])


def _steps(done: list[Any]) -> str:
    return "\n".join(f"- {d.get('did', '')}" + (f"  [you approved this: {d['approved']}]" if d.get("approved") else "")
                     + ("  [it is not known whether this worked. Look, or ask]" if d.get("unsure") else "")
                     for d in done if isinstance(d, dict))


def handover_text(rec: dict[str, Any], device: str) -> str:
    """A task that was begun on your phone (or computer) and goes on here."""
    text = str(rec.get("text") or "").strip()
    if not done_steps(rec):
        return text
    return (f"{text}{MARK} the user began this task on their {device} and wants it finished here. These steps were already "
            f"done there:\n{_steps(done_steps(rec))}\nThis is another screen: apps, pages and drafts that were open on the {device} "
            "aren't open here. Look first, and carry on from what was already achieved. Never send, submit, buy or delete "
            "anything a second time. If you can't tell whether a step happened, ask.)")


def resume_text(rec: dict[str, Any]) -> str | None:
    """The task to run again after a crash: the original words plus what was already done."""
    task = (rec or {}).get("task") or {}
    text = str(task.get("text") or "").strip()
    if not text:
        return None
    done = done_steps(task)
    if not done:
        return text
    return (f"{text}{MARK} Jester stopped unexpectedly part-way through this task. These steps were "
            "already done:\n" + _steps(done) + "\nLook at the screen first and carry on from where it stopped. "
            "Do not repeat a step that is already done, and never send, submit, buy or delete anything a second "
            "time. If you can't tell whether a step happened, ask.)")
