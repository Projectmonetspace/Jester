"""One request with several tasks in it: "find three flights to Goa, look up the weather there, then put both in an Excel file".

- worth_asking() is a free look at the shape of the sentence. It knows the joining words of the languages in spec/split.json, and the
  commas and full stops of any; a request it can't take apart stays one task. It never decides that something is split.
- faster() is a forecast: planning, starting a task and reporting back cost time too, so several short look-ups are done sooner by one
  task. Only what should clearly be faster is split by itself, and that is known before a model is asked. asked_for(): you said
  "at the same time", so it is done that way without a forecast.
- A model (one short text call, no screenshot) names the tasks, where each can be done, and what each one needs first.
- check() holds its answer against the rules: known places only, no address, e-mail or file you didn't name, and at least two
  tasks that can really run side by side. Anything else, and the request stays one task, done the usual way.

A split gives no task a right it didn't have: each runs with the tools and approvals of the place it runs in.
Rules and wording: spec/split.json.
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from . import spec
from .safety.gate import RiskGate

WEB = "a browser tab"
SCREEN = "the screen"
FILES = "files"

_ADDRESS = re.compile(r"https?://[^\s\"'<>]+|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\b[\w-]+\.(?:xlsx|docx|pptx|pdf|csv|txt|md|html?)\b", re.I)

_DOCUMENT = re.compile(r"[\w-]\.(?:xlsx|docx|pptx|csv|txt|md)\b", re.I)         # a PDF or a page may well be on the web


class NotSplit(ValueError):
    """The model's answer isn't a plan that may be used; the request is done as one task."""


@dataclass(frozen=True)
class Part:
    text: str
    place: str
    after: tuple[int, ...] = ()         # 0-based
    reads: bool = False                 # it only looks things up
    files: tuple[str, ...] = ()         # names it creates or changes


def rules() -> dict[str, Any]:
    return spec.load_json("split.json")


_joins: re.Pattern[str] | None = None


def _cut() -> re.Pattern[str]:
    global _joins
    if _joins is None:
        words = sorted(rules()["joins"], key=len, reverse=True)
        spaced = [re.escape(w) for w in words if not _unspaced(w)]
        close = [re.escape(w) for w in words if _unspaced(w)]
        _joins = re.compile(rf"[.;,!?\n、。，；！？।؛،]+(?=\s|$|[^\x00-\x7f])|(?<!\w)(?:{'|'.join(spaced)})(?!\w)|{'|'.join(close)}", re.I)
    return _joins


def _unspaced(text: str) -> bool:
    """Chinese, Japanese and Thai write without spaces between words."""
    return bool(re.search(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]", text))


def asked_for(text: str) -> bool:
    """You said "at the same time", in one of the languages that are listed."""
    said = " ".join(text.casefold().split())
    return any(w in said if _unspaced(w) else re.search(rf"(?<!\w){re.escape(w)}(?!\w)", said) for w in rules()["at_once"])


def _pieces(text: str) -> list[str]:
    return [p.strip() for p in _cut().split(" ".join(text.split())) if p and p.strip()]


def worth_asking(text: str) -> bool:
    """Its shape allows for two tasks: long enough, and made of several pieces that could each be an order."""
    r, text = rules(), " ".join(text.split())
    close, asked = _unspaced(text), "_asked" if asked_for(text) else ""
    least = r["min_letters" + (asked or "_without_spaces")] if close else r["min_words" + asked]
    if len(text) > 4000 or (len(text) if close else len(text.split())) < least:
        return False
    return sum(len(p) >= 4 if close else len(p.split()) >= 2 for p in _pieces(text)) >= r["min_parts"]


def amounts(text: str) -> list[int]:
    """How many things each order in the text names: "find the birth years of Curie, Lovelace and Turing, then …" is [3, 1]. A short
    piece goes on with the list before it, a longer one is an order of its own."""
    r, out = rules(), []
    for p in _pieces(text):
        short = len(p) <= r["item_letters"] if _unspaced(p) else len(p.split()) <= r["item_words"]
        if short and out:
            out[-1] += 1
        elif not short:
            out.append(1)
    return out or [1]


def _length(jobs: Sequence[tuple[float, Sequence[int], bool]], slots: int) -> float:
    """How long the tasks take, in model calls, when up to `slots` run at once (and one on the screen). jobs: (calls, after, screen)."""
    ends: dict[int, float] = {}
    now, running = 0.0, {}
    while len(ends) < len(jobs):
        for n, (calls, after, screen) in enumerate(jobs):
            if n in ends or n in running or any(a not in ends for a in after):
                continue
            if any(jobs[m][2] for m in running) if screen else sum(not jobs[m][2] for m in running) >= slots:
                continue
            running[n] = now + calls
        n = min(running, key=running.__getitem__)
        now = ends[n] = running.pop(n)
    return now


def faster(request: str, slots: int, parts: Sequence[Part] = ()) -> bool:
    """Should several tasks clearly be done sooner than one? With no parts yet, as if none had to wait for another."""
    r = rules()
    c = r["costs"]
    if slots < 2:
        return False
    if parts:
        work = [c["file"] if p.place == FILES else float(sum(amounts(p.text))) for p in parts]
        jobs = [(w + c["start"] + c["report"], p.after, p.place == SCREEN) for w, p in zip(work, parts, strict=True)]
    else:
        work = [float(n) for n in amounts(request)]
        jobs = [(w + c["start"] + c["report"], (), False) for w in work]
    return c["plan"] + _length(jobs, slots) <= r["gain"] * (sum(work) + c["report"])


def prompt(places: Sequence[str]) -> str:
    about = {WEB: "looking up or using websites", SCREEN: "anything that needs the user's own screen, mouse or an app not listed; only one at a time",
             FILES: "making, reading or changing files and Office documents, without opening the app"}
    listed = "\n".join(f"- {p}: {about.get(p, 'work inside this open program')}" for p in places)
    r = rules()
    return r["prompt"].replace("{places}", listed).replace("{most}", str(r["max_tasks"]))


def side_by_side(parts: Sequence[Part]) -> int:
    """The most tasks that may ever run at the same moment."""
    level: list[int] = []
    for p in parts:
        level.append(1 + max((level[i] for i in p.after), default=-1))
    return max((level.count(n) for n in set(level)), default=0)


def wider(text: str, request: str) -> str:
    """A kind of order (send, delete, buy, …) that is in the task but not in your words. A task's words are what it may do."""
    yours, its = RiskGate(), RiskGate()
    yours.set_task(request)
    its.set_task(text)
    return next((c for c in its.task_words if its.in_scope(c) and not yours.in_scope(c)), "")


def _plain(place: str) -> str:
    """Models copy "a browser tab" as "browser tab", or with the dash of the list in front."""
    return re.sub(r"^(?:a|an|the) ", "", place.casefold().strip(" -\"'`.:"))


def check(reply: str, request: str, places: Sequence[str]) -> list[Part]:
    """The plan in a model's reply. NotSplit: do it as one task."""
    r = rules()
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        rows = json.loads(m.group(0))["tasks"] if m else []
    except (ValueError, KeyError, TypeError):
        raise NotSplit("no plan in the reply") from None
    if not isinstance(rows, list) or not 2 <= len(rows) <= r["max_tasks"]:
        raise NotSplit("one task")
    known = {_plain(p): p for p in places}
    said = " ".join(request.casefold().split())
    out: list[Part] = []
    # Asked to count from 1, some models count from 0. A 0 anywhere says so; then every number must fit that way.
    from_0 = any(isinstance(row, dict) and isinstance(row.get("after"), list) and any(type(i) is int and i == 0 for i in row["after"]) for row in rows)
    for n, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("do"), str):
            raise NotSplit("a task without words")
        text = " ".join(row["do"].split())
        place = known.get(_plain(str(row.get("in") or "")))
        after, files = row.get("after") or [], row.get("files") or []
        if not 3 <= len(text) <= r["max_task_chars"] or place is None:
            raise NotSplit("a task with no place to do it")
        if not isinstance(after, list) or any(type(i) is not int or not 1 <= i + from_0 <= n for i in after):
            raise NotSplit("a task that waits for one that comes later")
        if not isinstance(files, list) or not all(isinstance(f, str) and 0 < len(f) <= 200 for f in files):
            raise NotSplit("unclear files")
        for found in _ADDRESS.findall(text):
            if found.rstrip(".,;:!?)").casefold() not in said:
                raise NotSplit("an address or a file you didn't name")
        if place == WEB and (any(files) or _DOCUMENT.search(text)):
            raise NotSplit("a browser tab can't write a file")
        more = wider(text, request)
        if more and not (more == "submit" and place == FILES):       # "create a chart": in files there is no form to submit
            raise NotSplit(f"more than you asked for ({more})")
        # A file you named in other words ("an Excel file") may get a name. It is only used to keep two tasks off one file.
        out.append(Part(text, place, tuple(sorted({i - 1 + from_0 for i in after})), row.get("only_reads") is True and place == WEB,
                        tuple(f.strip().casefold() for f in files if f.strip())))
    if len({p.text.casefold() for p in out}) != len(out):
        raise NotSplit("the same task twice")
    if side_by_side(out) < 2:
        raise NotSplit("nothing can be done at the same time")
    return out
