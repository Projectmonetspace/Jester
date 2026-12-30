"""Opt-in, session-only suggestions. No event recording, model calls or autonomous execution."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from jester_core import kept, memory, skills


@dataclass(frozen=True)
class Draft:
    task: str
    steps: tuple[str, ...]


def private(text: str) -> bool:
    return not text.isprintable() or memory.sensitive(text) or kept.secret("workflow", text)


class Suggestions:
    """One draft at a time. Only the last 12 request and step fingerprints survive a first run."""

    def __init__(self):
        self.recent: deque[int] = deque(maxlen=12)
        self.draft: Draft | None = None

    def consider(self, task, history):
        if self.draft or not task or len(task) > skills.rules()["max_task_chars"] or private(task):
            return False
        steps = []
        for step in history:
            action = step.action
            kind = action.get("action")
            if kind in ("wait", "done", "finish"):
                continue
            if (kind not in ("open_app", "click", "scroll", "hotkey") or step.outcome != "ok"
                    or action.get("risk", "none") not in ("none", None)):
                return False
            # Only click labels and structured action fields. No evidence, typing or model reasons.
            if kind == "open_app":
                name = action.get("name") or action.get("package")
                if not name or private(name):
                    return False
                steps.append(f"Open {name}")
            elif kind == "click":
                if not step.label or private(step.label):
                    return False
                steps.append(f"Click {' '.join(step.label.split())[:60]}")
            elif kind == "scroll":
                direction = action.get("direction", "down")
                if direction not in ("up", "down", "left", "right"):
                    return False
                steps.append(f"Scroll {direction}")
            else:
                keys = action.get("keys") or []
                if not keys or not all(k.isalnum() and len(k) <= 12 for k in keys):
                    return False
                steps.append("Press " + "+".join(keys))
        if not 2 <= len(steps) <= skills.rules()["max_steps"]:
            return False
        if any(len(s) > skills.rules()["max_step_chars"] or private(s) for s in steps):
            return False
        draft = Draft(task, tuple(steps))
        fingerprint = hash(draft)
        if fingerprint not in self.recent:
            self.recent.append(fingerprint)
            return False
        self.recent.remove(fingerprint)
        self.draft = draft
        return True

    def save(self, draft, name, guide):
        if not draft or self.draft is not draft:
            return False, "This suggestion expired."
        name = " ".join(name.split())
        steps = [s.strip() for s in guide.splitlines() if s.strip()]
        limits = skills.rules()
        if len(memory.words(name)) < 2 or len(name) > limits["max_name_chars"]:
            return False, "Give the skill a distinctive name of at least two words."
        if not steps or len(steps) > limits["max_steps"] or any(len(s) > limits["max_step_chars"] for s in steps):
            return False, "Use 1–25 steps with up to 160 characters each."
        if private(name) or any(private(s) for s in steps):
            return False, "Remove sensitive details before saving."
        book = skills.Skills()
        if any(memory.words(s["name"]) == memory.words(name) for s in book.items):
            return False, "That name is in use. Choose a different name."
        if len(book.items) >= limits["max_skills"]:
            return False, "The skill list is full. Remove a skill first."
        ok, message = book.save(name, draft.task, steps)
        if ok and not any(s.get("task") == draft.task and s.get("steps") == steps and s.get("name") == name
                          for s in skills.Skills().items):
            return False, "Could not verify the saved skill. Check local storage."
        if ok:
            self.draft = None
        return ok, message
