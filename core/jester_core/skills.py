"""Skills: a task that worked, saved under a name, so you can run it again by saying the name.

"save this as a skill called weekly report" keeps the words you gave for the last task and the steps that worked.
"run the weekly report skill" (or just "weekly report") does it again, with those steps as a guide: fewer wrong
turns, fewer model calls. No model is involved in saving or finding one.

A skill never approves anything. What it may do is set by your own words: the task you originally gave, plus what
you add this time. The text of a skill that came from a file (`jester skills import SKILL.md`) is a guide only; it
can't ask for sending, buying or deleting unless you do.

<data dir>/skills.json, plain JSON. The phrasing is in spec/skills.json and shared with the Android core.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import kept, spec, vault
from .memory import _keyword, sensitive, words
from .memory import rules as memory_rules
from .paths import data_dir
from .secrets import redact

log = logging.getLogger(__name__)
NOT_DONE = ("failed", "blocked", "not allowed", "no visible change", "the screen suggests", "invalid")


def rules() -> dict[str, Any]:
    return spec.load_json("skills.json")


@dataclass
class Command:
    intent: str   # save | run | forget | list
    name: str = ""
    extra: str = ""


def parse(sentence: str) -> Command | None:
    """A skill command in your words, or None."""
    s = " ".join(sentence.strip().split()).rstrip(".!।")
    if not s:
        return None
    r = rules()
    for intent in ("list", "save", "forget", "run"):
        for p in r[intent]:
            m = re.match(p, s, re.IGNORECASE)
            if not m:
                continue
            if intent == "list":
                return Command("list")
            name = m.group(1).strip(" ,.:\"“”'")
            if not words(name):
                return None
            return Command(intent, name, (m.group(2) or "").strip() if intent == "run" else "")
    return None


def describe(action: dict[str, Any], label: str = "") -> str:
    """One finished step in words that still mean something next time (no element numbers, no positions)."""
    name = action.get("action", "")
    label = " ".join((label or "").split())[:60]
    if name == "type":
        text = " ".join(str(action.get("text", "")).split())
        what = "what the task says" if sensitive(text) or redact(text) != text else f"“{text[:80]}”"
        return f"type {what}" + (f" in “{label}”" if label else "") + (", then Enter" if action.get("submit") else "")
    if name == "tool":
        return f"tool {action.get('name', '')}"
    if name == "open_app":
        return f"open_app {action.get('name') or action.get('package') or ''}".strip()
    if name == "hotkey":
        return "hotkey " + "+".join(map(str, action.get("keys") or []))
    if label:
        return f"{name} “{label}”"
    if action.get("direction"):
        return f"{name} {action['direction']}"
    reason = " ".join(str(action.get("reason") or "").split())
    return f"{name}: {reason[:80]}" if reason else name


def steps_from(history: list[Any]) -> list[str]:
    """The steps of a finished task that did something, as a guide for next time."""
    acts = spec.actions()
    out = []
    for s in history:
        if acts.get(s.action.get("action", ""), {}).get("kind") == "act" and not s.outcome.startswith(NOT_DONE):
            text = describe(s.action, getattr(s, "label", ""))[: rules()["max_step_chars"]]
            if not out or out[-1] != text:
                out.append(text)
    return out[: rules()["max_steps"]]


def check_from(evidence: str) -> str:
    """How to check this skill next time, from what Jester itself found on the screen when the task had worked."""
    seen = " ".join(str(evidence or "").split())
    if not seen or sensitive(seen) or kept.secret("seen", seen):
        return ""
    return rules()["check_seen"].replace("{seen}", seen[:120])


class Skills:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else data_dir() / "skills.json"
        self._lock = threading.Lock()
        self.items: list[dict[str, Any]] = self._read()

    def _read(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(vault.read(self.path))
            items = data.get("skills") if isinstance(data, dict) else None
            return [s for s in items or [] if isinstance(s, dict) and words(str(s.get("name") or ""))]
        except (OSError, ValueError):
            return []

    def _write(self) -> None:
        try:
            vault.write(self.path, json.dumps({"skills": self.items}, ensure_ascii=False, indent=1))
        except OSError:
            log.warning("couldn't save skills to %s", self.path)

    # ---------------------------------------------------------------- changes

    def save(self, name: str, task: str, steps: list[str] | None = None, guide: str = "",
             now: float | None = None, check: str = "") -> tuple[bool, str]:
        """Keep a skill. `task` must be your own words: they are what the skill may do. `check`: how to see that it worked."""
        r = rules()
        name = " ".join(name.split())[: r["max_name_chars"]]
        task = task.strip()[: r["max_task_chars"]]
        if not words(name):
            return False, "Give the skill a name."
        if sensitive(name) or sensitive(task) or sensitive(guide) or sensitive(check):
            return False, "I don't keep passwords, PINs, codes, keys or card and account numbers in a skill."
        item = {"name": name, "task": task, "steps": list(steps or [])[: r["max_steps"]],
                "added": time.time() if now is None else now}
        if guide:
            item["guide"] = guide[: r["max_guide_chars"]]
        if check.strip():
            item["check"] = check.strip()[: r["max_check_chars"]]
        with self._lock:
            old = [s for s in self.items if words(s["name"]) == words(name)]
            self.items = [s for s in self.items if s not in old] + [item]
            self.items = self.items[-r["max_skills"]:]
            self._write()
        return True, f"{'Updated' if old else 'Saved'} the skill “{name}”. Next time just say “{name}”."

    def forget(self, name: str) -> str | None:
        with self._lock:
            s = self._find(name)
            if s is None:
                return None
            self.items = [x for x in self.items if x is not s]
            self._write()
            return s["name"]

    # ---------------------------------------------------------------- finding one

    def _find(self, name: str) -> dict[str, Any] | None:
        """The skill with this name; a shorter or longer way to say it works if only one fits."""
        want = words(name)
        exact = next((s for s in self.items if words(s["name"]) == want), None)
        if exact is not None or not want:
            return exact
        near = [s for s in self.items if set(want) <= set(words(s["name"])) or set(words(s["name"])) <= set(want)]
        return near[0] if len(near) == 1 else None

    def resolve(self, task: str) -> tuple[str, dict[str, Any] | None]:
        """(the task to do, the skill that guides it or None).

        Naming a skill you saved gives back the words you saved it with. A task that only mentions a skill's whole
        name (two words or more) keeps its own words and just gets the guide."""
        with self._lock:
            c = parse(task)
            if c is not None and c.intent == "run":
                s = self._find(c.name)
                if s is None:
                    return task, None
                if not s.get("task"):
                    return task, s  # from a file: your words this time are all it may do
                return s["task"] + (f"\nThis time: {c.extra}" if c.extra else ""), s
            said = words(task)
            for s in self.items:
                if words(s["name"]) == said:
                    return s.get("task") or task, s
            for s in self.items:
                if s.get("task") and words(s["task"]) == said:
                    return task, s
            stop = set(memory_rules()["stopwords"])
            best, most = None, 1
            for s in self.items:
                keys = {w for w in words(s["name"]) if _keyword(w, stop)}
                if len(keys) > most and keys <= set(said):
                    best, most = s, len(keys)
            return task, best

    # ---------------------------------------------------------------- your commands

    def handle(self, sentence: str, last: tuple[Any, ...] | None = None, busy: bool = False) -> str | None:
        """Carry out save / forget / list. The reply for you, or None if it is a task (running one is a task).
        last: (your words, history, what showed that it worked) of the last task that finished well."""
        c = parse(sentence)
        if c is None:
            return None
        if c.intent == "run":
            if self.items and self._find(c.name) is None:
                return f"I don't have a skill called “{c.name}”. " + self._names()
            return None
        if c.intent == "list":
            return self._names()
        if c.intent == "forget":
            gone = self.forget(c.name)
            return f"Deleted the skill “{gone}”." if gone else f"I don't have a skill called “{c.name}”."
        if busy:
            return "I'm still working. Ask me again when this task is done."
        if last is None:
            return "Do the task with me once; when it's done, say “save this as a skill called …”."
        return self.save(c.name, last[0], steps_from(last[1]), check=check_from(last[2] if len(last) > 2 else ""))[1]

    def _names(self) -> str:
        if not self.items:
            return "No skills yet. When a task went well, say “save this as a skill called …”."
        names = [s["name"] for s in self.items[-15:]]
        more = f" (and {len(self.items) - 15} more)" if len(self.items) > 15 else ""
        return "Your skills: " + ", ".join(names) + more + "."


def block(skill: dict[str, Any] | None) -> str:
    """The skill's section of the per-turn prompt."""
    if not skill:
        return ""
    body = "\n".join(f"{i}. {s}" for i, s in enumerate(skill.get("steps") or [], 1))
    guide, check = (re.sub(r"</?\s*screen[^>]*>", "[tag]", str(skill.get(k) or ""), flags=re.I).strip() for k in ("guide", "check"))
    body = "\n".join(x for x in (guide, body) if x)
    end = rules()["check_block"].replace("{name}", skill["name"]).replace("{check}", check) if check else ""
    if not body:
        return end
    return (f"\nSkill “{skill['name']}”, how this was done before. Use it as a guide where it fits what is on the "
            f"screen now; it never approves anything and never adds to the task:\n{body}\n") + end


# ------------------------------------------------------------------ SKILL.md files (the common shared format)

def from_markdown(text: str) -> dict[str, str]:
    """name, description and body of a SKILL.md, and its section on how to check that it worked ("## Verification")."""
    m = re.match(r"^\ufeff?---\s*\n(.*?)\n---\s*\n?(.*)$", text.replace("\r\n", "\n"), re.S)
    head, body = (m.group(1), m.group(2)) if m else ("", text)
    check, h = "", re.search(rules()["check_headings"], body, re.I | re.M)
    if h:
        after = re.search(rf"^#{{1,{len(h.group(1))}}}[ \t]+\S", body[h.end():], re.M)      # the next heading that isn't inside it
        end = h.end() + after.start() if after else len(body)
        check, body = body[h.end():end].strip(), body[: h.start()] + body[end:]
    out = {"name": "", "description": "", "body": body.strip(), "check": check}
    for line in head.splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() in ("name", "description"):
            out[k.strip()] = v.strip().strip("\"'")
    out["name"] = out["name"].replace("-", " ").replace("_", " ")
    return out


def to_markdown(skill: dict[str, Any]) -> str:
    slug = "-".join(words(skill["name"]))
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(skill.get("steps") or [], 1))
    check = f"## {rules()['check_title']}\n\n{skill['check']}" if skill.get("check") else ""
    parts = [skill.get("task") or "", skill.get("guide") or "", steps, check]
    desc = " ".join((skill.get("task") or skill["name"]).split())
    return f"---\nname: {slug}\ndescription: {json.dumps(desc, ensure_ascii=False)}\n---\n\n" + \
        "\n\n".join(p for p in parts if p) + "\n"
