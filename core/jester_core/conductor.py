"""The conductor: decides what a new message means while Jester is busy.

Every task or remark you give Jester while it works passes through here. The conductor sees the
current task, the queue and the new message, and picks one of:

  steer    a correction or detail for the task that is running ("use the cheaper one")
  queue    a separate task to do afterwards ("then email it to Sam")
  replace  stop the current task and do this one instead ("no, open Spotify instead")
  stop     stop the current task ("stop", "don't do that")
  cancel   take a queued task off the list ("skip the email one")
  clear    stop everything and empty the queue ("stop everything")

Clear words are matched locally (free, instant, English + Hinglish). Anything else goes to one short
text-only call to the planner (no screenshot, a few hundred tokens). If that call fails, a simple
rule decides, so the conductor never blocks you.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

from . import fastpath, spec

log = logging.getLogger(__name__)

INTENTS = ("steer", "queue", "replace", "stop", "cancel", "clear")       # and "same": you said it again, only decided here

_S = spec.load_json("conductor.json")
(_CLEAR, _STOP, _REPLACE, _NO, _INSTEAD, _QUEUE, _STEER, _STEER_NOW, _LEAD, _REFERS) = (
    re.compile(_S[k], re.I) for k in ("clear", "stop", "replace", "no", "instead", "queue", "steer", "steer_now", "task_lead", "refers"))
_TASK = [re.compile(p, re.I) for p in _S["task"]]


@dataclass
class Route:
    intent: str
    text: str = ""
    index: int | None = None   # 0-based queue position, for "cancel"
    source: str = "rule"       # "rule" (local) or "model"


def _bare(text: str) -> str:
    return " ".join(re.findall(r"\w+", _LEAD.sub("", text.casefold())))


def new_task(message: str) -> str | None:
    """A task of its own ("open YouTube", "search for cats"), without its "and also": nothing in it points at the task that is running."""
    m = _LEAD.sub("", " ".join(message.split())).strip(" ,") or message
    return m if any(p.search(m.rstrip(" .!?")) for p in _TASK) and not _REFERS.search(m) else None


_GLOBAL_STOP = re.compile(r"(?:please )?(?:stop|cancel|abort) (?:it )?(?:everything|every thing|all(?: (?:the )?tasks)?)", re.I)
_TARGET_STOP = re.compile(r"(?:stop|cancel) (?:swarm|orchestrator|(?:swarm )?task (?:one|two|three|four|five|[1-5]))"
                          r"|(?:stop|cancel|end) (?:the |that |my |all )*background (?:tasks?|jobs?|work)", re.I)


def stop_scope(text: str) -> str:
    words = text.strip().rstrip("!?.").strip()
    return "all" if _GLOBAL_STOP.fullmatch(words) else "background" if _TARGET_STOP.fullmatch(words) else ""


def plain(message: str, platform: str = "desktop") -> bool:
    """An order that needs no thinking: a new task, a stop, "go back"."""
    m = " ".join(message.split())
    return bool(new_task(m) or _CLEAR.search(m) or _STOP.search(m) or fastpath.while_busy(m, platform))


def quick(message: str, running: bool, queued: list[str], platform: str = "desktop", current: str = "") -> Route | None:
    """Local rules for unambiguous messages. None means: ask the model."""
    m = " ".join(message.split())
    if not m:
        return None
    if not running:
        return Route("queue", m) if queued else None
    if _CLEAR.search(m):
        return Route("clear")
    if _STOP.search(m):
        return Route("stop")
    if order := fastpath.while_busy(m, platform):      # "go back", "scroll down", "go to the home screen"
        return Route("steer" if order == "now" else "replace", m)
    if _QUEUE.search(m):
        return Route("queue", _QUEUE.sub("", m, count=1).lstrip(" ,:") or m)
    rep = _REPLACE.match(m)
    if rep and _INSTEAD.search(m) and len(m.split()) >= 3:
        return Route("replace", _INSTEAD.sub("", m[rep.end():]).strip(" ,.") or m)
    if (no := _NO.match(m)) and (task := new_task(m[no.end():])):
        return Route("replace", task)
    if task := new_task(m):
        said = _bare(task)
        if said in map(_bare, queued) or f"{_bare(current)} ".startswith(f"{said} "):
            return Route("same", task)                 # it took too long, so you said it again
        return Route("queue", task)
    if (said := _bare(m)) and said in map(_bare, [current, *queued]):
        return Route("same", m)
    if _STEER_NOW.search(m):
        return Route("steer", m)
    return None


def fallback(message: str) -> Route:
    """When the model can't be asked: short corrections steer, anything task-shaped waits its turn."""
    m = " ".join(message.split())
    if _STEER.search(m) or len(m.split()) <= 3:
        return Route("steer", m)
    return Route("queue", m)


PROMPT = _S["prompt"].replace("{device}", "computer")


class _Late:
    """Set once the time is up: you are waiting for this answer, and a simple rule can give it too."""

    def __init__(self, seconds: float) -> None:
        self.until = time.monotonic() + seconds

    def is_set(self) -> bool:
        return time.monotonic() > self.until


def classify(message: str, current: str, queued: list[str], router: Any, *, timeout_s: float = 3.0) -> Route:
    """Ask the planner chain (text only, tiny reply) what the message means."""
    from .providers.base import Message

    lines = [f"Current task: {current or '(none)'}"]
    lines += [f"Queued {i + 1}: {q}" for i, q in enumerate(queued)] or ["Queued: (none)"]
    lines.append(f"New message: {message}")
    msgs = [Message("system", PROMPT, cache=True), Message("user", "\n".join(lines))]
    resp = router.complete("planner", msgs, max_tokens=120, json_mode=True, temperature=0.0, cancel=_Late(timeout_s))
    return parse(resp.response.text, message, len(queued))


def parse(text: str, message: str, n_queued: int) -> Route:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("no JSON in reply")
    data = json.loads(m.group(0))
    intent = str(data.get("intent", "")).strip().lower()
    if intent in ("cancel_queued", "remove"):
        intent = "cancel"
    if intent not in INTENTS:
        raise ValueError(f"unknown intent {intent!r}")
    out = str(data.get("text") or "").strip() or message
    idx = None
    if intent == "cancel":
        try:
            idx = int(data.get("index")) - 1
        except (TypeError, ValueError):
            idx = None
        if idx is None or not 0 <= idx < n_queued:
            if n_queued == 0:
                return Route("steer", message, source="model")
            idx = n_queued - 1  # "cancel that" most often means the last one you added
    return Route(intent, out, idx, "model")


def route(message: str, current: str, queued: list[str], router: Any = None, *, running: bool = True, platform: str = "desktop") -> Route:
    """The full decision: local rules, then the model, then the fallback rule."""
    r = quick(message, running, queued, platform, current)
    if r is not None:
        return r
    if not running:
        return Route("queue", " ".join(message.split()))
    if router is not None:
        try:
            return classify(message, current, queued, router)
        except Exception as e:  # noqa: BLE001 - any failure falls back to the local rule
            log.info("conductor model failed (%s); using the local rule", e)
    return fallback(message)
