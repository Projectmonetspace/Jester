"""Runs your schedules while Jester is open (jester_core/schedule.py keeps them).

- A reminder is a notification and stays on the pill until you put it away.
- A briefing ("every morning at 8 brief me") is read here from your calendar and schedules, without an AI model, and stays there too.
- "Every morning, in the background, …" and "…on box, …" run beside you, like any background task.
- Any other task needs your screen. It waits until Jester is free, then counts down on the pill: Skip (or Esc twice)
  drops this run, Start now doesn't wait. If you give Jester something else meanwhile, that goes first.
- An approval during a scheduled task waits ten minutes instead of five seconds, as you may not be looking.
- The names of new files are handed over as information, never as part of what you asked for.
"""
from __future__ import annotations

import ctypes
import logging
import math
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jester_core import schedule
from jester_core.tools import Result

if TYPE_CHECKING:
    from .runner import Session

log = logging.getLogger(__name__)
LOOK_S = 10.0          # how often watched folders are looked at
COUNTING = "Starting in"
RETRY = {"failed", "error"}     # how a run may end and still be tried again


def screen_locked() -> bool:
    """The screen is locked, so there is nothing to work on. False when it can't be told."""
    try:
        if sys.platform == "win32":
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            user32.OpenInputDesktop.restype = ctypes.c_void_p
            desk = user32.OpenInputDesktop(0, False, 0x0100)
            if not desk:
                return True
            user32.CloseDesktop(ctypes.c_void_p(desk))
            return False
        if sys.platform == "darwin":
            import Quartz
            return bool((Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"))
        sid = os.environ.get("XDG_SESSION_ID")
        if not sid:
            return False
        r = subprocess.run(["loginctl", "show-session", sid, "-p", "LockedHint", "--value"], capture_output=True, text=True,
                           timeout=2)
        return r.stdout.strip() == "yes"
    except Exception:  # noqa: BLE001
        return False


@dataclass
class Run:
    item: dict[str, Any]
    since: float
    files: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.item["id"])


class Scheduler:
    def __init__(self, session: Session, schedules: schedule.Schedules, lock: schedule.Lock | None = None,
                 countdown_s: float = 10.0) -> None:
        self.session, self.schedules = session, schedules
        self.countdown_s = countdown_s
        self.lock = lock or schedule.Lock(schedules.path.with_suffix(".lock"))
        self.folders = schedule.Folders()
        self.waiting: list[Run] = []            # they need your screen, one at a time
        self.active: dict[str, Run] = {}        # started and not finished, by schedule
        self._pill: list[str] = []              # reminders that stay on the pill
        self._pill_due = False
        self._brief: Any = None                 # a briefing that waits for the pill
        self._briefing = False                  # one is being put together
        self._ends = 0.0                        # when the countdown is over (0 = not counting)
        self._seen = False                      # the pill has shown the countdown
        self._said_locked = False
        self._first = True
        self._looked = 0.0
        self._locked_at = 0.0
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._guard = threading.RLock()

    # ---------------------------------------------------------------- life

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="jester-schedules", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(3)
        self.lock.release()

    def wake(self) -> None:
        """Something changed: look now."""
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                wait = self.tick()
            except Exception:
                log.exception("schedules")
                wait = 20.0
            self._wake.wait(wait)
            self._wake.clear()

    # ---------------------------------------------------------------- one look

    def tick(self) -> float:
        """Do what is due. Returns how long to wait before the next look."""
        with self._guard:
            first, self._first = self._first, False
            if not self.lock.take():
                return 20.0                     # another Jester runs them
            if first:
                self._cut_off()
            late: list[str] = []
            for d in self.schedules.due(started=first):
                if d.item["kind"] == "brief":
                    if not d.missed:            # this morning's briefing is no use in the evening
                        self.brief(str(d.item.get("calendar") or ""))
                elif d.missed:
                    late.append(d.item["text"])
                elif d.item["kind"] == "remind":
                    self._remind(d)
                else:
                    self._take(Run(d.item, time.monotonic()))
            if late:
                self.session.tell("Missed while Jester wasn't running", "; ".join(late))
            self._watch()
            self._show_reminders()
            self._show_brief()
            self._screen()
            if self.waiting or self._pill_due or self._brief is not None:
                return 0.25
            return self.schedules.wait_s(LOOK_S if self._watched() else 20.0)

    def _cut_off(self) -> None:
        """Runs that a crash or closing Jester ended. They are told, not repeated."""
        lost = self.schedules.cut_off()
        offered = str(((self.session.recovered or {}).get("task") or {}).get("text") or "")
        lost = [t for t in lost if t != offered and not any(c in t for c in self.session.background.cut_off)]
        if lost:
            self.session.tell("Cut off when Jester closed", "; ".join(lost) + ". I haven't run it again.")

    def _watched(self) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        if not self.schedules.paused:
            for i in self.schedules.items:
                if i["on"] and i["when"]["type"] == "file":
                    out.setdefault(i["when"]["folder"], []).append(i)
        return out

    def _watch(self) -> None:
        now = time.monotonic()
        if now - self._looked < LOOK_S - 0.5 and self._looked:
            return
        self._looked = now
        watched = self._watched()
        for folder, names in self.folders.new(set(watched)).items():
            for item in watched[folder]:
                if item["kind"] == "remind":
                    self._remind(schedule.Due(item, files=names))
                else:
                    self._take(Run(item, now, list(names)))

    # ---------------------------------------------------------------- reminders

    def _remind(self, d: schedule.Due) -> None:
        text = str(d.item["text"])
        if d.files:
            text += f" ({', '.join(d.files[:5])})"
        if d.late > timedelta(minutes=2):
            text += f" (this was due {_ago(d.late)} ago)"
        self.session.news("Reminder", text)
        if not self.session.free():
            self.session._toast(f"Reminder: {text}")
        self.session.ui.say(f"Reminder: {text}")
        m = self.session.hud.view.model
        if not self._pill_due and not (m.state == "ready" and m.text.startswith("Reminder")):
            self._pill = []                     # you put the earlier ones away
        self._pill.append(text)
        self._pill_due = True

    def brief(self, calendar: str) -> None:
        """Put the briefing together beside everything else: a calendar behind a link can take a while."""
        if self._briefing:
            return
        self._briefing = True

        def work() -> None:
            from .briefing import day_plan
            try:
                plan = day_plan(calendar, self.schedules, self.schedules.now(), self._stop)
            except InterruptedError:
                return
            except Exception:
                log.exception("the briefing failed")
                return
            finally:
                self._briefing = False
            with self._guard:
                self._brief = plan
            self.session.news("Your briefing", plan.summary)
            self.wake()
        threading.Thread(target=work, name="jester-briefing", daemon=True).start()

    def brief_now(self) -> str:
        """You asked for it."""
        self.brief(self.schedules._calendar())
        return "One moment, here comes your briefing."

    def _show_brief(self) -> None:
        if self._brief is not None and not self._pill_due and self._ends == 0 and self.session.free():
            plan, self._brief = self._brief, None
            self.session.show_card("Your briefing", plan.text, ["hide"])
            self.session.ui.say(plan.summary)

    def _show_reminders(self) -> None:
        if self._pill_due and self._ends == 0 and self.session.free():
            self._pill_due = False
            n = len(self._pill)
            self.session.show_card(f"Reminder: {self._pill[0]}" if n == 1 else f"Reminders ({n})", "\n".join(self._pill[-6:]), ["hide"])

    def remind_again(self) -> None:
        """Something else was on the pill for a moment: put the reminders back."""
        with self._guard:
            self._pill_due = bool(self._pill)
        self.wake()

    # ---------------------------------------------------------------- tasks

    def _take(self, run: Run) -> None:
        for r in self.waiting:
            if r.id == run.id:                  # still waiting from last time: once is enough
                r.files = list(dict.fromkeys([*r.files, *run.files]))
                return
        if run.id in self.active and not run.files:
            return
        job = self.session.background.job(run.item["text"])
        self.schedules.begin(run.id)
        if job is None:
            self.waiting.append(run)
            return
        why = self.session.background.refuse(job)
        if why:
            self._ended(run, False, why, False)
            return
        job.results = _files(run)
        job.on_end = lambda res, approved: self._finish(run, res, approved)
        self.active[run.id] = run
        self.session.background.submit(job)

    def _screen(self) -> None:
        """Start the first waiting task once the screen is free and the countdown is over."""
        if not self.waiting:
            self._ends = 0.0
            return
        run, now, s = self.waiting[0], time.monotonic(), self.session
        if now - run.since > schedule.rules()["catch_up_hours"] * 3600:
            self.waiting.pop(0)
            self._ended(run, None, "there was no free moment for it", False)
            return
        m = s.hud.view.model
        shown = m.state == "ready" and m.text.startswith(COUNTING)
        if self._ends and self._seen and m.state == "hidden":
            self.skip()                         # Skip, Hide or Esc twice
            return
        if not s.free():
            self._ends = 0.0
            return
        if not self._ends:
            if self._locked(now):
                return
            self._ends, self._seen = now + self.countdown_s, False
            s.notify(f"{COUNTING} {round(self.countdown_s)} seconds", run.item["text"][:200])
            s.ui.say(f"In a moment I'll start: {run.item['text']}")
        self._seen = self._seen or shown
        left = self._ends - now
        if left <= 0:
            self._launch(run)
            return
        # (100.3 + 60) - 100.3 is a hair more than 60, and must not read "61 s"
        text = f"{COUNTING} {math.ceil(left - 0.001)} s: {run.item['text']}"[:200]
        if m.text != text:
            s.show_card(text, f"Scheduled: {run.item['text']}", ["start", "skip"])

    def _locked(self, now: float) -> bool:
        if now - self._locked_at < 5:
            return True
        if not screen_locked():
            self._said_locked = False
            return False
        self._locked_at = now
        if not self._said_locked:
            self._said_locked = True
            self.session.notify("Waiting for you", f"The screen is locked. Once you unlock it: {self.waiting[0].item['text']}"[:240])
        return True

    def start_now(self) -> None:
        with self._guard:
            if self._ends:
                self._ends = time.monotonic()
        self.wake()

    def skip(self) -> None:
        with self._guard:
            if self._ends and self.waiting:
                self._ends = 0.0
                self._ended(self.waiting.pop(0), None, "skipped", False)

    def _launch(self, run: Run) -> None:
        if self.session.start_scheduled(run.item["text"], _files(run), lambda res, approved: self._finish(run, res, approved)):
            self.active[run.id] = self.waiting.pop(0)
        self._ends = 0.0

    # ---------------------------------------------------------------- how it went

    def _finish(self, run: Run, res: Any, approved: bool) -> None:
        """Called by the thread that ran it."""
        with self._guard:
            self.active.pop(run.id, None)
            if res is None or res.status == "stopped":
                self._ended(run, None, "stopped", False)
            else:
                self._ended(run, res.success, res.summary, res.status in RETRY and not approved)
        self.wake()

    def _ended(self, run: Run, ok: bool | None, note: str, again: bool) -> None:
        nxt = self.schedules.finished(run.id, ok, note, again)
        text = str(run.item["text"])
        if ok:
            self.session.tell("Done, as scheduled", note or text)
        elif ok is False:
            self.session.tell("A scheduled task didn't finish", f"{text}: {note} {nxt}".strip())
        elif note not in ("stopped", "skipped"):
            self.session.tell("A scheduled task was left out", f"{text}: {note}.")


def _files(run: Run) -> list[Result]:
    if not run.files:
        return []
    names = ", ".join(run.files[:20]) + (f" and {len(run.files) - 20} more" if len(run.files) > 20 else "")
    folder = Path(run.item["when"].get("folder") or "")
    return [Result("new files", folder.name, f"New in {folder}: {names}")]


def _ago(late: timedelta) -> str:
    m = int(late.total_seconds() // 60)
    if m < 60:
        return f"{m} minutes"
    h = round(m / 60)
    return f"{h} hour{'s' if h != 1 else ''}"
