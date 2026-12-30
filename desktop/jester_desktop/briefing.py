"""On-demand local calendar snapshot. No planner, scheduling, attachment handling or network access."""
from __future__ import annotations

import re
import stat
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from threading import Event as Stop

MAX_FILE = 2 * 1024 * 1024
MAX_EVENTS = 2000
_FIELDS = {"UID", "DTSTART", "DTEND", "DURATION", "STATUS", "SUMMARY", "RRULE", "EXDATE",
           "RDATE", "RECURRENCE-ID", "EXRULE"}


@dataclass(frozen=True)
class Agenda:
    day: date
    entries: tuple[str, ...]
    skipped: int

    def display(self) -> str:
        text = [self.day.strftime("%A, %d %B %Y"), f"{len(self.entries)} events in this snapshot"]
        if self.skipped:
            text.append(f"Partial calendar · {self.skipped} unsupported or ambiguous events skipped.")
        return "\n".join(text) + "\n\n" + "\n".join(self.entries)

    def notes(self) -> str:
        return "\n\n".join(f"{self.day.isoformat()} · {entry}\n\nAgenda\n• \nDecisions\n• \nFollow-up and owner\n• "
                           for entry in self.entries)


def _events(data: bytes):
    """Pass only selected, unfolded VEVENT properties to the iCalendar decoder."""
    from icalendar import Event

    lines = re.sub(r"\r?\n[ \t]", "", data.decode("utf-8-sig")).splitlines()
    stack, fields = [], []
    if not lines or lines[0].upper() != "BEGIN:VCALENDAR":
        raise ValueError("Expected an iCalendar file.")
    for line in lines:
        key = line.partition(":")[0].split(";", 1)[0].upper()
        if key == "BEGIN":
            stack.append(line.partition(":")[2].upper())
            if len(stack) > 5:
                raise ValueError("Too many nested components.")
            if stack == ["VCALENDAR", "VEVENT"]:
                fields = []
        elif key == "END":
            if not stack or stack[-1] != line.partition(":")[2].upper():
                raise ValueError("Invalid component boundary.")
            if stack == ["VCALENDAR", "VEVENT"]:
                try:
                    yield Event.from_ical("\r\n".join(["BEGIN:VEVENT", *fields, "END:VEVENT", ""]))
                except Exception:
                    yield None
            stack.pop()
        elif stack == ["VCALENDAR", "VEVENT"] and key in _FIELDS:
            if len(line) > 4096 or len(fields) >= 96:
                raise ValueError("Oversized event.")
            fields.append(line)
        elif key == "METHOD" and line.partition(":")[2].upper() == "CANCEL":
            raise ValueError("Cancellation notices aren't calendars.")
    if stack:
        raise ValueError("Incomplete calendar.")


def _local(value):
    if isinstance(value, datetime):
        return value.astimezone().replace(tzinfo=None) if value.tzinfo else value
    return datetime.combine(value, time())


def _times(event, day):
    start, end = event.start, event.end
    for k in ("DTSTART", "DTEND"):
        if k in event and event[k].params.get("TZID") and not getattr(event[k].dt, "tzinfo", None):
            raise ValueError("Unknown time zone")
    if (event.errors or "RECURRENCE-ID" in event or "RDATE" in event or "EXRULE" in event
            or end < start or end - start > timedelta(days=31)):
        raise ValueError("Unsupported calendar entry")
    if "RRULE" not in event:
        return [(start, end)]
    # Only expand small, predictable rules. Never expand attacker-controlled sub-day frequencies.
    rule = event["RRULE"]
    if (set(rule) - {"FREQ", "COUNT", "INTERVAL", "UNTIL", "BYDAY", "WKST"}
            or rule["FREQ"] not in (["DAILY"], ["WEEKLY"]) or len(rule.get("BYDAY", [])) > 7
            or any(str(d) not in ("MO", "TU", "WE", "TH", "FR", "SA", "SU") for d in rule.get("BYDAY", []))
            or not 1 <= int(rule.get("INTERVAL", [1])[0]) <= 366):
        raise ValueError("Unsupported recurrence")
    from dateutil.rrule import rrulestr
    base = start if isinstance(start, datetime) else datetime.combine(start, time())
    if day - base.date() > timedelta(days=3660):
        raise ValueError("Long-running recurrence")
    if base.date() > day + timedelta(days=1):
        return []
    exclusions = event.get("EXDATE", [])
    excluded = {dt.dt for item in (exclusions if isinstance(exclusions, list) else [exclusions]) for dt in item.dts}
    midnight = datetime.combine(day, time(), tzinfo=base.tzinfo)
    limit = midnight + timedelta(days=2)
    # Bound the iterator itself. A daily interval can otherwise skip every permitted weekday.
    boundary = limit.astimezone(timezone.utc) if limit.tzinfo else limit
    if "UNTIL" in rule:
        until = rule["UNTIL"][0]
        if not isinstance(until, datetime):
            until = datetime.combine(until, time.max)
        boundary = min(boundary, until)
    rule["UNTIL"] = [boundary]
    if "COUNT" in rule:
        count = int(rule.pop("COUNT")[0])
        if not 1 <= count <= 100000:
            raise ValueError("Invalid recurrence count")
    else:
        count = None
    series = rrulestr(rule.to_ical().decode("ascii"), dtstart=base)
    lower = midnight - (end - start) - timedelta(days=1)
    dates = []
    for n, occurrence in enumerate(series):
        if occurrence > limit or (count is not None and n >= count):
            break
        if occurrence >= lower:
            dates.append(occurrence)
    occurrences = dates if isinstance(start, datetime) else [dt.date() for dt in dates]
    return [(dt, dt + (end - start)) for dt in occurrences if dt not in excluded]


def read(path: Path, day: date, cancel: Stop | None = None) -> Agenda:
    if (path.suffix.lower() != ".ics" or path.is_symlink() or not stat.S_ISREG(path.stat().st_mode)
            or path.stat().st_size > MAX_FILE):
        raise ValueError("Choose a regular calendar export up to 2 MiB.")
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError("Calendar too large")
    events = []
    for event in _events(data):
        if cancel and cancel.is_set():
            raise InterruptedError
        if len(events) >= MAX_EVENTS:
            raise ValueError("Too many events")
        events.append(event)
    counts = Counter(str(e.get("UID", "")) for e in events if e)
    entries = []
    skipped = 0
    today = datetime.combine(day, time())
    tomorrow = today + timedelta(days=1)
    for event in events:
        if cancel and cancel.is_set():
            raise InterruptedError
        if not event:
            skipped += 1
            continue
        if str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        if not event.get("UID") or counts[str(event["UID"])] != 1:
            skipped += 1
            continue
        try:
            times = _times(event, day)
            raw = str(event.get("SUMMARY") or "Untitled")
            title = " ".join("".join(c if unicodedata.category(c)[0] != "C" else " " for c in raw).split())
            title = re.sub(r"(?i)\b(?:https?://|www\.)\S+", "[link]", title)[:160]
            for start, end in times:
                a, b = _local(start), _local(end)
                if not (today <= a < tomorrow or a < today < b):
                    continue
                when = "All day"
                if isinstance(start, datetime):
                    when = a.strftime("%H:%M") if a >= today else "Ongoing"
                    if a != b:
                        when += "–" + (b.strftime("%H:%M") if b < tomorrow else "24:00")
                entries.append((a, f"{when}    {title}"))
        except Exception:
            skipped += 1
    return Agenda(day, tuple(entry for _, entry in sorted(entries)), skipped)
