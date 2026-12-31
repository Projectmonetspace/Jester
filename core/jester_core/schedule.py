"""Schedules: tasks and reminders for later, set by saying so. "Every morning at 9 check my email and tell me what's
new", "remind me at 6 to call Mum", "whenever a new file appears in Downloads, sort it".

- No model is involved in understanding the time, and Jester repeats what it understood, so a mistake is heard at once.
- What a scheduled task may do is set by the words you scheduled it with. Sending, buying and deleting still wait for
  your click, every time.
- <data dir>/schedules.json holds them, so they survive a restart. They run while Jester is running. A run that was
  missed (the computer was off) is caught up once if it is a few hours late at most; otherwise you are told.
- A run is marked as started on disk before it starts: a crash can lose one, never do one twice. A run that failed is
  tried again twice, unless it already did something you had to approve.

Times are local wall-clock times: 9:00 stays 9:00 when the clocks change. The phrases are in spec/schedule.json and
shared with the Android core (Schedules.kt).
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import spec, vault
from .memory import sensitive, words
from .paths import data_dir
from .secrets import redact

log = logging.getLogger(__name__)
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
TABLES = ("numbers", "units", "days", "parts")
RECURRING = {"every", "every_part", "daily", "weekdays", "weekends", "every_day_of_week"}
UNFINISHED = (".crdownload", ".part", ".partial", ".download", ".tmp", ".opdownload")


@lru_cache(maxsize=1)
def rules() -> dict[str, Any]:
    def nfc(v: Any) -> Any:
        if isinstance(v, str):
            return unicodedata.normalize("NFC", v)
        if isinstance(v, list):
            return [nfc(x) for x in v]
        return {nfc(k): nfc(x) for k, x in v.items()} if isinstance(v, dict) else v

    r = nfc(spec.load_json("schedule.json"))
    names = dict(zip(TABLES, ("num", "unit", "day", "part"), strict=True))
    for t, name in names.items():
        keys = "|".join(re.escape(k) for k in sorted(r[t], key=lambda k: (-len(k), k)))
        for a in r["atoms"]:
            a["re"] = a["re"].replace("({" + name + "})", f"({keys})").replace("{" + name + "}", f"(?:{keys})")
    for a in r["atoms"]:
        a["c"] = re.compile(f"(?:{a['re']})(?=[\\s,]|$)", re.IGNORECASE)
    return r


@dataclass
class Command:
    intent: str                                   # add | list | cancel | cancel_last | cancel_all | pause | resume | unclear
    kind: str = "task"                            # task | remind (a schedule may also be a "brief": see is_briefing)
    text: str = ""                                # what to do; for cancel: which one; for unclear: what to answer
    when: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------------------ understanding the sentence

# When "morning" and the others are for you (Settings, Behaviour). The words of every language follow the English one.
_PART_OF = {"09:00": "morning", "14:00": "afternoon", "18:00": "evening", "21:00": "night"}
PART_TIMES: dict[str, str] = {}


def use_times(schedules: dict[str, Any]) -> None:
    PART_TIMES.clear()
    PART_TIMES.update({k: str(schedules[k]) for k in _PART_OF.values() if schedules.get(k)})


def tidy(sentence: str) -> str:
    return " ".join(unicodedata.normalize("NFC", sentence).split()).rstrip(" .!।?")


def _match(patterns: list[str], s: str) -> re.Match[str] | None:
    return next((m for m in (re.match(p, s, re.IGNORECASE) for p in patterns) if m), None)


def _atom(s: str, at: int) -> tuple[dict[str, Any], re.Match[str]] | None:
    """The longest piece of a time that starts at this position."""
    best = None
    for a in rules()["atoms"]:
        m = a["c"].match(s, at)
        if m and m.end() > at and (best is None or m.end() > best[1].end()):
            best = (a, m)
    return best


def _run(s: str, at: int) -> tuple[list[tuple[dict[str, Any], re.Match[str]]], int]:
    """Pieces of a time following each other from this position, and where they end."""
    out, end = [], at
    while (got := _atom(s, at)) is not None:
        out.append(got)
        end = got[1].end()
        gap = re.compile(r"[\s,]*(?:and (?=at )|on (?=\w))?").match(s, end)
        at = gap.end() if gap else end
        if at >= len(s) or at == end:
            break
        if _atom(s, at) is None:  # "on" may belong to the day that follows
            gap = re.compile(r"[\s,]*").match(s, end)
            at = gap.end() if gap else end
    return out, end


def _front(s: str) -> tuple[list[Any], str]:
    atoms, end = _run(s, 0)
    return atoms, s[end:].strip(" ,")


def _back(s: str) -> tuple[list[Any], str]:
    """The time at the end of the sentence: the earliest place from which only time follows."""
    for m in re.finditer(r"(?:^|(?<=[\s,]))\S", s):
        atoms, end = _run(s, m.start())
        if atoms and not s[end:].strip(" ,"):
            return atoms, s[:m.start()].strip(" ,")
    return [], s


def _number(text: str) -> int:
    return int(text) if text.isdigit() else int(rules()["numbers"][text.lower()])


def _clock_time(hour: int, minute: int, half: str, part: str) -> tuple[int, int, bool, bool] | None:
    """(hour, minute, sure, next day). sure: no doubt between morning and evening."""
    if hour > 23 or minute > 59:
        return None
    base = {"09:00": "am", "14:00": "pm", "18:00": "pm", "21:00": "night"}.get(rules()["parts"].get(part, ""), "")
    half = half.lower().replace(".", "")
    if hour > 12 or (hour == 0):
        return hour, minute, True, False
    if half in ("am", "pm"):
        return hour % 12 + (12 if half == "pm" else 0), minute, True, False
    if base == "am":
        return hour % 12, minute, True, False
    if base == "pm":
        return hour % 12 + 12, minute, True, False
    if base == "night":
        return (hour % 12, minute, True, True) if hour == 12 or hour < 5 else (hour + 12, minute, True, False)
    return hour, minute, False, False


def _when(atoms: list[Any], now: datetime, asked: bool = False) -> dict[str, Any] | str | None:
    """What the pieces mean together. None: not a time to schedule by. str: what is wrong with it.
    asked: you said "remind me", so a bare day is a time and not part of a title."""
    r = rules()
    every = days = offset = weekday = delta = clock = None
    part, half, vague, strong = "", "", False, asked
    for a, m in atoms:
        kind = a["is"]
        if kind in ("every", "every_part", "daily", "weekdays", "weekends", "every_day_of_week") and \
                (every is not None or days is not None):
            return None
        if kind == "every":
            n, unit = _number(m[1]) if m[1] else 1, r["units"][m[2].lower()]
            if n < 1:
                return None
            if n * unit == 1440:
                days = list(range(7))
            elif n * unit == 10080:
                days = [now.weekday()]
            else:
                every = n * unit
            strong = True
        elif kind == "every_part":
            days, part, strong = list(range(7)), m[1].lower(), True
        elif kind == "daily":
            days, vague = list(range(7)), True
        elif kind == "weekdays":
            days, strong = [0, 1, 2, 3, 4], True
        elif kind == "weekends":
            days, strong = [5, 6], True
        elif kind == "every_day_of_week":
            found = {r["days"].get(w, r["days"].get(w[:-1] if w.endswith("s") else w)) for w in
                     re.findall(r"[^\s,&]+", m[0].lower())}
            days, strong = sorted(d for d in found if d is not None), True
        elif kind == "date":
            offset = a["days"]
            if a.get("part"):
                part = a["part"]
            if offset:
                strong = True
            else:
                vague = True
        elif kind in ("day_of_week", "bare_day"):
            weekday = r["days"][m[1].lower()]
            strong = strong or (kind == "day_of_week" and not m[0].lower().startswith(("next ", "this ", "coming ")))
            vague = vague or kind == "bare_day"
        elif kind == "part":
            part = m[1].lower()
            vague = True
        elif kind == "clock":
            g = [*m.groups(), None, None, None]
            clock, half = (int(g[0]), int(g[1] or 0)), str(g[2] or "")
            # "09:30" and "18:30" are written the 24-hour way: nothing left to guess
            strong = True
            if g[0].startswith("0") and g[1]:
                half = "am" if clock[0] else ""
        elif kind == "clock_word":
            g = [*m.groups(), None, None]
            clock, half, strong = (_number(g[0]), 0), str(g[2] or ""), True
        elif kind == "fixed":
            h, mi = map(int, a["time"].split(":"))
            clock, half, strong = (h, mi), "pm" if h else "am", True
            if not h:
                clock = (0, 0)
        elif kind in ("in", "in_minutes"):
            delta = a["minutes"] if kind == "in_minutes" else _number(m[1]) * r["units"][m[2].lower()]
            strong = True
    if not strong or (vague and clock is None and not part and every is None and offset is None):
        return None
    if vague and clock is None and days is not None and not part:
        return None                                      # "daily mix", "roz": not a time by itself
    if delta is not None:
        if every is not None or days is not None or clock is not None or offset is not None or weekday is not None or delta < 1:
            return None
        return {"type": "once", "at": _iso(now + timedelta(minutes=delta))}
    if every is not None and every < 1440:
        return None if clock or part or offset is not None or weekday is not None else \
            {"type": "every", "minutes": every, "from": _iso(now)}
    if weekday is not None and days is not None:
        return None

    plain = clock is None
    if plain:
        h, mi = map(int, PART_TIMES.get(_PART_OF.get(r["parts"].get(part, ""), ""), r["parts"].get(part, r["default_time"])).split(":"))
        got: tuple[int, int, bool, bool] | None = (h, mi, True, False)
    else:
        got = _clock_time(clock[0], clock[1], "" if half in ("baje", "बजे") or half.lower().startswith("o") else half, part)
    if got is None:
        return None
    h, mi, sure, after_midnight = got
    usual = h if sure else (12 if h == 12 else h + 12 if h < 7 else h)
    if days is not None:
        return {"type": "weekly", "days": days, "time": f"{usual:02d}:{mi:02d}"}
    if every is not None:
        first = now.replace(hour=usual, minute=mi, second=0, microsecond=0)
        return {"type": "every", "minutes": every, "from": _iso(first if first > now else first + timedelta(days=1))}
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if weekday is not None:
        day += timedelta(days=(weekday - now.weekday()) % 7)
        at = day + timedelta(hours=usual, minutes=mi)
        return {"type": "once", "at": _iso(at if at > now else at + timedelta(days=7))}
    if offset:
        return {"type": "once", "at": _iso(day + timedelta(days=offset + (1 if after_midnight else 0), hours=usual, minutes=mi))}
    # Today, or no day at all: the next time the clock shows it.
    options = [h] if sure else [h % 12, h % 12 + 12]
    for d in range(2):
        for hour in options:
            at = day + timedelta(days=d, hours=hour, minutes=mi)
            if at > now and not (offset == 0 and d == 1 and not after_midnight):
                return {"type": "once", "at": _iso(at)}
    return "That time has already passed today. Say it with the day, like “tomorrow at 9 …”."


def _iso(t: datetime) -> str:
    return t.replace(microsecond=0).isoformat()


def _strip(text: str) -> str:
    """Drop the little words between the time and the thing to do."""
    text = text.strip(" ,")
    while (m := re.match(rules()["connectors"], text, re.IGNORECASE)) and m.end():
        text = text[m.end():].strip(" ,")
    return text


ASK_WHEN = "When? For example: “remind me at 6 pm to call Mum” or “remind me in 20 minutes to check the oven”."


def parse(sentence: str, now: datetime | None = None) -> Command | None:
    """A schedule command in your words, or None if this is something to do now."""
    r, now = rules(), (now or datetime.now())
    s = tidy(sentence)
    s = s[re.match(r["address"], s, re.IGNORECASE).end():].strip(" ,")  # type: ignore[union-attr]
    if not s:
        return None
    for intent in ("list", "cancel_all", "cancel_last", "pause", "resume"):
        if _match(r[intent], s):
            return Command(intent)
    m = _match(r["cancel"], s)
    if m:
        return Command("cancel", text=m[1].strip(" ,\"“”"))
    m = _match(r["file"], s)
    if m and _strip(m[2]):
        return Command("add", text=_strip(m[2]), when={"type": "file", "folder": m[1].strip(" ,\"“”")})
    m = _match(r["start"], s)
    if m and _strip(m[1]):
        return Command("add", text=_strip(m[1]), when={"type": "start"})

    if (c := _event(s)) is not None:
        return c
    m = _match(r["remind"], s)
    if m:
        rest = " ".join(g for g in m.groups() if g).strip()
        if re.match(r["not_a_reminder"], rest, re.IGNORECASE):
            return None
        first, middle = _front(_strip(rest))
        last, text = _back(_strip(middle)) if middle else ([], "")
        when = _when(first + last, now, asked=True) if first or last else None
        if when is None and first and last:     # "at 5 …" and something that only looks like a time
            when, text = _when(first, now, asked=True), _strip(middle)
        text = _strip(text)
        if isinstance(when, str):
            return Command("unclear", "remind", when)
        if when is None:
            return Command("unclear", "remind", ASK_WHEN)
        if not words(text):
            return Command("unclear", "remind", "What should I remind you of?")
        return Command("add", "remind", text, when)

    atoms, text = _front(s)
    if re.match(r["belongs"], text, re.IGNORECASE):
        return None                                      # "kal ka match", "every day by …": part of a name
    text = _strip(text)
    if atoms and not any(a["is"] in RECURRING for a, _ in atoms) and re.match(r["question"], text, re.IGNORECASE):
        return None                                      # "tomorrow what's the weather": a question for now
    repeats = False
    if not atoms or not text:
        atoms, text = _back(s)
        repeats = any(a["is"] in RECURRING for a, _ in atoms)
        if not repeats or re.match(r["question"], text, re.IGNORECASE):
            return None
    if not words(text) or re.match(r["statement"], text, re.IGNORECASE) or re.search(r["own_time"], text, re.IGNORECASE):
        return None
    when = _when(atoms, now)
    if when is None:
        return None
    if isinstance(when, str):
        return Command("unclear", "task", when)
    if when["type"] == "every" and when["minutes"] < r["min_task_minutes"]:
        return Command("unclear", "task", f"I can repeat a task every {r['min_task_minutes']} minutes at most.")
    return Command("add", "task", text, when)


@lru_cache(maxsize=1)
def _events() -> list[tuple[re.Pattern[str], list[str], dict[str, Any], bool]]:
    e, out = rules()["events"], []
    for shape in e["shapes"]:
        for p in e["phrases"]:
            text = shape["re"].replace("{if}", e["if"]).replace("{phrase}", p["re"]).replace("{name}", e["word" if shape.get("word") else "name"])
            take = [g for t in shape["take"] for g in (p["take"] if t == "phrase" else [t])]
            out.append((re.compile(text, re.IGNORECASE), take, p, bool(shape.get("remind"))))
    return out


def _event(s: str) -> Command | None:
    """"When I get home, …", "whenever a notification from … comes, …": for the phone, which can notice it."""
    e = rules()["events"]
    if not re.search(e["gate"], s, re.IGNORECASE):
        return None
    for rx, take, p, remind in _events():
        m = rx.match(s)
        if m is None:
            continue
        got = {k: (v or "").strip(" ,\"“”") for k, v in zip(take, m.groups(), strict=True)}
        text, kind = _strip(got["text"]), "remind" if remind else "task"
        if not remind and (said := _match(rules()["remind"], text)):
            text, kind = _strip(" ".join(g for g in said.groups() if g)), "remind"
        if not words(text) or not got["name"]:
            continue
        each = re.match(e["each"], got["each"], re.IGNORECASE) is not None
        if p["type"] == "notice":
            return Command("add", kind, text, {"type": "notice", "app": got["name"], "words": got.get("words", ""), "each": each})
        place = next((k for k, v in e["places"].items() if got["name"].lower() in v), got["name"])
        return Command("add", kind, text, {"type": "place", "place": place, "on": p["on"], "each": each})
    return None


_BRIEF = re.compile(r"(?:please )?(?:(?:give|show|read|tell|send) me |i want )?(?:my |the |a )?(?:morning |daily |today'?s )?brief(?:ing)?"
                    r"(?: for today| of the day)?(?:,? please)?|(?:please )?brief me(?: on (?:my|the) day)?(?:,? please)?", re.IGNORECASE)


def is_briefing(sentence: str) -> bool:
    """"Give me my briefing", "brief me": the overview of your day that needs no AI model."""
    s = tidy(sentence)
    s = s[re.match(rules()["address"], s, re.IGNORECASE).end():]  # type: ignore[union-attr]
    return _BRIEF.fullmatch(s.strip(" ,.!?")) is not None


# ------------------------------------------------------------------------------ when it runs

def next_run(when: dict[str, Any], after: datetime) -> datetime | None:
    """The first time after `after`, or None (over, or started by an event)."""
    kind = when.get("type")
    if kind == "once":
        at = datetime.fromisoformat(when["at"])
        return at if at > after else None
    if kind == "every":
        start, step = datetime.fromisoformat(when["from"]), timedelta(minutes=max(1, int(when["minutes"])))
        if start > after:
            return start
        return start + step * ((after - start) // step + 1)
    if kind == "weekly":
        h, m = map(int, when["time"].split(":"))
        for d in range(8):
            at = (after + timedelta(days=d)).replace(hour=h, minute=m, second=0, microsecond=0)
            if at > after and at.weekday() in when["days"]:
                return at
    return None


def latest(when: dict[str, Any], first: datetime, now: datetime) -> datetime:
    """The most recent run that fell due, when several were missed since `first`."""
    if when["type"] == "every":
        step = timedelta(minutes=max(1, int(when["minutes"])))
        return first + step * ((now - first) // step)
    while (t := next_run(when, first)) is not None and t <= now:
        first = t
    return first


def clock_text(t: datetime) -> str:
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def day_text(t: datetime, now: datetime) -> str:
    gap = (t.date() - now.date()).days
    return "today" if gap == 0 else "tomorrow" if gap == 1 else DAYS[t.weekday()] if 1 < gap < 7 else \
        f"{t.day} {t.strftime('%B')}"


def describe(when: dict[str, Any], now: datetime) -> str:
    """The time in words, as Jester understood it."""
    kind = when.get("type")
    if kind == "once":
        t = datetime.fromisoformat(when["at"])
        return f"{day_text(t, now)} at {clock_text(t)}"
    if kind == "every":
        n = int(when["minutes"])
        num, unit = (n // 1440, "day") if n % 1440 == 0 else (n // 60, "hour") if n % 60 == 0 else (n, "minute")
        text = f"every {unit}" if num == 1 else f"every {num} {unit}s"
        return text + (f" at {clock_text(datetime.fromisoformat(when['from']))}" if unit == "day" else "")
    if kind == "weekly":
        days = when["days"]
        named = {(0, 1, 2, 3, 4, 5, 6): "every day", (0, 1, 2, 3, 4): "every weekday", (5, 6): "every weekend day"}
        names = [DAYS[d] for d in days]
        text = named.get(tuple(days)) or "every " + (names[0] if len(names) == 1 else
                                                     ", ".join(names[:-1]) + " and " + names[-1])
        h, m = map(int, when["time"].split(":"))
        return f"{text} at {clock_text(now.replace(hour=h, minute=m))}"
    if kind == "file":
        return f"when a new file appears in {Path(str(when.get('folder'))).name or when.get('folder')}"
    if kind in ("place", "notice"):
        often = "every time" if when["each"] else "the next time"
        if kind == "notice":
            return f"{often} {when['app']} shows a notification" + (f" with “{when['words']}”" if when["words"] else "")
        verb = "leave" if when["on"] == "leave" else "get" if when["place"] == "home" else "arrive at"
        return f"{often} you {verb} {when['place']}"
    return "when Jester starts"


def find_folder(name: str, allowed: list[str]) -> Path | None:
    """The folder you mean: one you allowed, a usual one in your home folder, or a full path."""
    low = name.strip().lower()
    for f in allowed:
        p = Path(f).expanduser()
        if p.name.lower() == low and p.is_dir():
            return p.resolve()
    p = Path(name).expanduser()
    if not p.is_absolute():
        usual = low if low.endswith("s") or low == "desktop" else low + "s"
        p = Path.home() / usual.capitalize() if usual in ("downloads", "documents", "desktop", "pictures", "music", "videos") \
            else Path.home() / name
    return p.resolve() if p.is_dir() else None


# ------------------------------------------------------------------------------ the list on disk

@dataclass
class Due:
    item: dict[str, Any]
    late: timedelta = timedelta(0)
    files: list[str] = field(default_factory=list)   # new files that started it (names are information, not words of yours)
    missed: bool = False                             # too late to catch up: tell, don't run


class Schedules:
    def __init__(self, path: str | Path | None = None, clock: Any = datetime.now) -> None:
        self.path = Path(path) if path else data_dir() / "schedules.json"
        self.now = clock
        self._lock = threading.RLock()
        self._stamp: Any = None
        self.items: list[dict[str, Any]] = []
        self.paused = False
        self.reload()

    # ---------------------------------------------------------------- disk

    def reload(self) -> None:
        """Read it again if another window or `jester schedule` changed it."""
        with self._lock:
            try:
                st = vault.where(self.path).stat()
                stamp = (st.st_mtime_ns, st.st_size)
            except OSError:
                stamp = None
            if stamp == self._stamp and stamp is not None:
                return
            self._stamp = stamp
            try:
                data = json.loads(vault.read(self.path)) if stamp else {}
                self.items = [i for i in data.get("schedules") or [] if _valid(i)]
                self.paused = bool(data.get("paused"))
            except (OSError, ValueError, AttributeError):
                log.warning("couldn't read %s", self.path)
                self.items = []

    def _write(self) -> bool:
        try:
            vault.write(self.path, json.dumps({"paused": self.paused, "schedules": self.items}, ensure_ascii=False, indent=1))
            st = vault.where(self.path).stat()
            self._stamp = (st.st_mtime_ns, st.st_size)
            return True
        except OSError:
            log.warning("couldn't save schedules to %s", self.path)
            return False

    # ---------------------------------------------------------------- changes

    def brief(self, when: dict[str, Any], calendar: str | None = None) -> tuple[bool, str]:
        """The briefing by itself at this time, in place of the one before. calendar: a file or an https link that you chose for
        it ("" for none, None to keep what it had)."""
        with self._lock:
            self.reload()
            old = [i for i in self.items if i["kind"] == "brief"]
            if calendar is None:
                calendar = next((str(i.get("calendar") or "") for i in old), "")
            ok, said = self.add("your briefing", when, "brief", calendar=calendar)
            if ok and old:
                self.remove({i["id"] for i in old})
            return ok, said

    def add(self, text: str, when: dict[str, Any], kind: str = "task", **more: Any) -> tuple[bool, str]:
        r, now = rules(), self.now()
        text = " ".join(text.split())
        if not words(text) or len(text) > r["max_text_chars"]:
            return False, "Say what to do in a sentence or two."
        if sensitive(text) or redact(text) != text:
            return False, "I don't keep passwords, PINs, codes, keys or card and account numbers in a schedule."
        nxt = next_run(when, now)
        if nxt is None and when["type"] not in ("file", "start"):
            return False, "That time has already passed."
        item = {"id": secrets.token_hex(4), "kind": kind, "text": text, "when": when, "next": _iso(nxt) if nxt else None,
                "on": True, "added": _iso(now), **more}
        with self._lock:
            self.reload()
            if len(self.items) >= r["max_items"]:
                return False, f"There are already {r['max_items']} schedules; cancel some first."
            self.items = [*self.items, item]
            if not self._write():
                self.items.pop()
                return False, "I couldn't save that schedule to disk."
        said = describe(when, now)
        if kind == "brief":
            return True, f"Your briefing comes {said}, while Jester is open."
        if kind == "remind":
            return True, f"I'll remind you {said}: {text}."
        return True, f"Scheduled {said}: {text}." + (" Say “cancel that schedule” if I got it wrong.")

    def remove(self, ids: set[str]) -> None:
        with self._lock:
            self.reload()
            self.items = [i for i in self.items if i["id"] not in ids]
            self._write()

    def switch(self, item_id: str, on: bool) -> None:
        """Turn one schedule on or off."""
        with self._lock:
            self.reload()
            for i in self.items:
                if i["id"] == item_id:
                    i["on"], i["fails"] = on, 0
                    i.pop("retry", None)
                    nxt = next_run(i["when"], self.now())
                    i["next"] = _iso(nxt) if nxt else None
            self._write()

    def set_paused(self, on: bool) -> None:
        with self._lock:
            self.reload()
            self.paused = on
            if not on:  # what fell due during the pause is skipped, not run all at once
                now = self.now()
                for i in self.items:
                    if i.get("next") and datetime.fromisoformat(i["next"]) <= now and i["when"]["type"] != "once":
                        nxt = next_run(i["when"], now)
                        i["next"] = _iso(nxt) if nxt else None
            self._write()

    def _calendar(self) -> str:
        return next((str(i.get("calendar") or "") for i in self.items if i["kind"] == "brief"), "")

    def find(self, name: str) -> list[dict[str, Any]]:
        """The schedules these words fit best (all with the same score)."""
        want = [w for w in words(name) if len(w) > 1 or w.isdigit()]
        now, best, top = self.now(), [], 0
        for i in self.items:
            have = set(words(i["text"] + " " + describe(i["when"], now)))
            score = sum(1 for w in want if w in have or any(len(w) > 3 and h[:4] == w[:4] for h in have))
            if score > top:
                best, top = [i], score
            elif score and score == top:
                best.append(i)
        return best if want and top * 2 >= len(want) else []

    # ---------------------------------------------------------------- your commands

    def lines(self) -> list[str]:
        now = self.now()
        return [f"{'Reminder ' if i['kind'] == 'remind' else ''}{describe(i['when'], now)}: {i['text']}"
                + ("" if i["on"] else " (off)") for i in self.items]

    def handle(self, sentence: str, folders: list[str] | None = None, events: bool = True, place: str = "") -> str | None:
        """Carry out a schedule command. The reply for you, or None if this is something to do now.
        events=False: this device can't watch folders. place: words before the task that say where it runs
        ("in the background, ")."""
        c = parse(sentence, self.now())
        if c is None:
            return None
        self.reload()
        if c.intent == "unclear":
            return c.text
        if c.intent == "add":
            when = c.when
            if when["type"] in ("place", "notice"):
                return "Only your phone can notice that. Say it to Jester on your phone."
            if when["type"] == "file":
                if not events:
                    return None
                folder = find_folder(when["folder"], folders or [])
                if folder is None:
                    return f"I couldn't find a folder called “{when['folder'][:60]}”."
                when = {"type": "file", "folder": str(folder)}
            if c.kind == "task" and when["type"] in ("weekly", "every") and is_briefing(c.text):
                ok, said = self.brief(when)
                return said + ("" if not ok or self._calendar() else " For your appointments, choose a calendar in Tools → Schedule → "
                               "Morning briefing.")
            return self.add((place if c.kind == "task" else "") + c.text, when, c.kind)[1]
        if c.intent == "list":
            if not self.items:
                return "Nothing is scheduled. Say for example “every day at 9 check my email”."
            head = "Schedules are paused. " if self.paused else ""
            return head + "\n".join(self.lines())
        if c.intent in ("pause", "resume"):
            if not self.items:
                return "Nothing is scheduled."
            self.set_paused(c.intent == "pause")
            return "Schedules are paused. Say “resume my schedules” to go on." if self.paused else "Schedules are running again."
        if c.intent == "cancel_all":
            n = len(self.items)
            self.remove({i["id"] for i in self.items})
            return f"Cancelled {n} schedule{'s' if n != 1 else ''}." if n else "Nothing is scheduled."
        found = self.items[-1:] if c.intent == "cancel_last" else self.find(c.text)
        if not found:
            return "Nothing is scheduled." if not self.items else f"I found no schedule like “{c.text[:60]}”." if c.text else None
        if len(found) > 1:
            return "Which one?\n" + "\n".join(f"{describe(i['when'], self.now())}: {i['text']}" for i in found)
        self.remove({found[0]["id"]})
        return f"Cancelled: {found[0]['text']} ({describe(found[0]['when'], self.now())})."

    # ---------------------------------------------------------------- running them

    def due(self, started: bool = False) -> list[Due]:
        """What should run now. Each is marked as run on disk before it is returned. started: Jester has just started."""
        with self._lock:
            self.reload()
            now, out = self.now(), []
            if self.paused:
                return out
            limit = timedelta(hours=rules()["catch_up_hours"])
            for i in self.items:
                if not i["on"]:
                    continue
                retry = datetime.fromisoformat(i["retry"]) if i.get("retry") else None
                nxt = datetime.fromisoformat(i["next"]) if i.get("next") else None
                if started and i["when"]["type"] == "start":
                    out.append(Due(i))
                elif nxt is not None and nxt <= now:
                    late = now - latest(i["when"], nxt, now)
                    out.append(Due(i, late, missed=i["kind"] in ("task", "brief") and late > limit))
                    i.pop("retry", None)
                    i["tries"] = 0
                    after = next_run(i["when"], now)
                    i["next"] = _iso(after) if after else None
                elif retry is not None and retry <= now:
                    i.pop("retry")
                    if now - retry <= limit:
                        out.append(Due(i))
            if out:
                for d in out:
                    if d.missed:
                        d.item["last"] = {"at": _iso(now), "ok": False, "note": "missed"}
                self.items = [i for i in self.items if not _over(i) or (i["kind"] == "task" and not
                                                                       any(d.item is i and d.missed for d in out))]
                if not self._write():
                    # Not on disk means it could run twice after a restart: say so rather than run it.
                    log.error("schedules can't be saved, so nothing was started")
                    return []
            return out

    def begin(self, item_id: str) -> None:
        """This run has started, or waits for its turn. If finished() never comes, cut_off() tells about it."""
        with self._lock:
            self.reload()
            for i in self.items:
                if i["id"] == item_id:
                    i["running"] = _iso(self.now())
            self._write()

    def cut_off(self) -> list[str]:
        """At start-up: what was running when Jester ended, to tell you. It is not run again by itself."""
        with self._lock:
            self.reload()
            now, lost = self.now(), [i for i in self.items if i["kind"] == "task" and (i.get("running") or _over(i))]
            if lost:
                for i in lost:
                    i.pop("running", None)
                    i["last"] = {"at": _iso(now), "ok": False, "note": "cut off"}
                self.items = [i for i in self.items if not _over(i)]
                self._write()
            return [i["text"] for i in lost]

    def run_now(self, item_id: str) -> None:
        """Once now, besides its usual times (the open Jester picks it up)."""
        with self._lock:
            self.reload()
            for i in self.items:
                if i["id"] == item_id:
                    i["retry"] = _iso(self.now())
            self._write()

    def finished(self, item_id: str, ok: bool | None, note: str = "", again: bool = True) -> str:
        """A scheduled task ended. ok: None = you stopped or skipped it. again: it may be tried again.
        Returns what happens next, for the notification."""
        with self._lock:
            self.reload()
            i = next((x for x in self.items if x["id"] == item_id), None)
            if i is None:
                return ""
            r, now, said = rules(), self.now(), ""
            i.pop("running", None)
            i["last"] = {"at": _iso(now), "ok": ok, "note": redact(note)[:200]}
            tries = int(i.get("tries") or 0)
            if ok:
                i["fails"] = i["tries"] = 0
            elif ok is None:
                i["tries"] = 0
            elif again and tries < len(r["retry_minutes"]):
                wait = r["retry_minutes"][tries]
                i["tries"], i["retry"] = tries + 1, _iso(now + timedelta(minutes=wait))
                said = f"I'll try again in {wait} minutes."
            else:
                i["tries"] = 0
                i["fails"] = int(i.get("fails") or 0) + 1
                if i["fails"] >= r["give_up_after"] and not _over(i):
                    i["on"] = False
                    said = f"It failed {i['fails']} times in a row, so I turned this schedule off."
            if _over(i) and not i.get("retry"):
                self.items = [x for x in self.items if x is not i]
            self._write()
            return said

    def wait_s(self, most: float = 20.0) -> float:
        """How long nothing will fall due (short enough to notice sleep, clock changes and new schedules)."""
        with self._lock:
            now = self.now()
            times = [datetime.fromisoformat(i[k]) for i in self.items if i["on"] for k in ("next", "retry") if i.get(k)]
            return max(0.2, min([most, *((t - now).total_seconds() for t in times)]))


def _over(i: dict[str, Any]) -> bool:
    return i["when"]["type"] == "once" and not i.get("next") and not i.get("retry")


def _valid(i: Any) -> bool:
    """Edited by hand or damaged: a broken entry must not stop the others."""
    try:
        if not (isinstance(i, dict) and i["id"] and words(i["text"]) and i["kind"] in ("task", "remind", "brief")
                and isinstance(i.get("calendar", ""), str)):
            return False
        for k in ("next", "retry"):
            if i.get(k):
                datetime.fromisoformat(i[k])
        if "running" in i and not isinstance(i["running"], str):
            i.pop("running")
        if i["when"]["type"] not in ("once", "every", "weekly", "file", "start"):
            return False
        next_run(i["when"], datetime(2020, 1, 1))
        describe(i["when"], datetime(2020, 1, 1))
        i["on"] = bool(i.get("on", True))
        return True
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return False


# ------------------------------------------------------------------------------ new files

class Folders:
    """Notices new files by looking at the names in a folder now and then. Files that came while Jester was closed, and
    downloads that aren't finished, don't count."""

    def __init__(self) -> None:
        self._seen: dict[str, dict[str, int | None]] = {}    # folder → {name: size if it was new, else None} at the last look
        self._new: dict[str, dict[str, int]] = {}            # folder → {new name: size}, until it stops growing

    def _look(self, folder: str, before: dict[str, int | None] | None, waiting: dict[str, int]) -> dict[str, int | None] | None:
        """All names, with the size only for new files: asking for the size of every file is most of the work."""
        now: dict[str, int | None] = {}
        try:
            with os.scandir(folder) as it:
                for e in it:
                    n = e.name
                    if not e.is_file() or n.startswith((".", "~$")) or n.lower().endswith(UNFINISHED):
                        continue
                    if before is not None and (n not in before or n in waiting):
                        now[n] = e.stat().st_size
                    else:
                        if not now:
                            e.stat()        # one is enough to notice a folder that can't be entered
                        now[n] = None
        except OSError:
            return None
        return now

    def new(self, folders: set[str]) -> dict[str, list[str]]:
        """{folder: new finished files} since the last look."""
        out: dict[str, list[str]] = {}
        for gone in set(self._seen) - folders:
            self._seen.pop(gone)
            self._new.pop(gone, None)
        for f in folders:
            before, waiting = self._seen.get(f), self._new.get(f, {})
            now = self._look(f, before, waiting)
            if now is None:
                continue
            self._seen[f] = now
            if before is None:
                continue
            done = {n for n, size in waiting.items() if now.get(n) == size and size > 0}
            self._new[f] = {n: size for n, size in now.items() if size is not None and n not in done}
            if done:
                out[f] = sorted(done)
        return out


# ------------------------------------------------------------------------------ one Jester at a time

class Lock:
    """Held by the Jester that runs the schedules, so two open Jesters never both do a task."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else data_dir() / "schedules.lock"
        self._f: Any = None

    def take(self) -> bool:
        if self._f is not None:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            f = open(self.path, "a+b")
        except OSError:
            return False
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._f = f
        return True

    def release(self) -> None:
        if self._f is not None:
            self._f.close()
            self._f = None
