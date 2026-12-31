"""Two ways to the same calendar: one read of a file for this window, or the briefing that comes by itself.

The first keeps nothing. The second keeps the calendar you choose for it with your schedules (encrypted like them) and reads
it each time; turning it off forgets it."""
from __future__ import annotations

import threading
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTime
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QTabWidget, QTimeEdit, QVBoxLayout)

from jester_core import schedule

from . import briefing
from .hud.platform import exclude_from_capture
from .widgets import Later


class BriefingWindow(QDialog):
    def __init__(self, parent, schedules=None):
        super().__init__(parent)
        self.setWindowTitle("Morning briefing")
        self.resize(640, 640)
        layout = QVBoxLayout(self)
        self.schedules, self.calendar = schedules, ""
        if schedules is not None:
            self._by_itself(layout)
        note = QLabel("Choose a calendar export for one local read. Jester uses dates, times and titles. "
                      "It ignores alarms, attachments and descriptions. Times use this computer’s time zone. "
                      "Only simple daily and weekly repeats are supported. No calendar sync or model call.")
        note.setWordWrap(True)
        layout.addWidget(note)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd MMM yyyy")
        self.day.setAccessibleName("Briefing date")
        top.addWidget(self.day)
        self.open_calendar = QPushButton("Choose .ics calendar…")
        self.open_calendar.clicked.connect(self.choose)
        top.addWidget(self.open_calendar)
        top.addStretch()
        self.status = QLabel("No calendar selected. Up to 2 MiB and 2,000 events.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.agenda = QPlainTextEdit()
        self.agenda.setReadOnly(True)
        self.agenda.setAccessibleName("Calendar briefing")
        self.notes = QPlainTextEdit()
        self.notes.setAccessibleName("Meeting notes")
        self.tabs.addTab(self.agenda, "Briefing")
        self.tabs.addTab(self.notes, "Meeting notes")
        self.tabs.setTabEnabled(1, False)
        note = QLabel("Copy notes you want to keep before closing. Closing clears this view and unsaved edits. "
                      "The original file and any copies you make stay where you put them.")
        note.setWordWrap(True)
        layout.addWidget(note)
        close = QPushButton("Clear and close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.pending = threading.Event()
        self.finished.connect(self.clear)

    # ---------------------------------------------------------------- by itself

    def _by_itself(self, layout):
        head = QLabel("By itself, every day")
        head.setObjectName("title")
        layout.addWidget(head)
        about = QLabel("Appointments, reminders and scheduled tasks of the day come to the pill at this time, while Jester is open. "
                       "No AI model reads them. The calendar is optional: a file on this computer, or the private link that your "
                       "calendar gives (in Google Calendar: Settings, “Secret address in iCal format”). Jester keeps it with your "
                       "schedules and reads it each time. The spoken line and the notification have no titles in them.")
        about.setWordWrap(True)
        layout.addWidget(about)
        self.at = QTimeEdit(QTime(8, 0))
        self.at.setDisplayFormat("HH:mm")
        self.at.setAccessibleName("Time of the briefing")
        self.days = QComboBox()
        self.days.addItems(["Every day", "Weekdays"])
        self.days.setAccessibleName("Days of the briefing")
        self.use_file, self.use_link, self.use_none = QPushButton("Use a file…"), QPushButton("Use a link…"), QPushButton("No calendar")
        for b, do in ((self.use_file, self._file), (self.use_link, self._link), (self.use_none, lambda: self._use(""))):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, do=do: do())
        row = QHBoxLayout()
        for w in (self.at, self.days, self.use_file, self.use_link, self.use_none):
            row.addWidget(w)
        row.addStretch()
        layout.addLayout(row)
        self.source = QLabel()
        self.source.setWordWrap(True)
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.source)
        self.keep, self.drop = QPushButton("Turn on"), QPushButton("Turn off")
        self.keep.clicked.connect(lambda: self._keep())
        self.drop.clicked.connect(lambda: self._drop())
        row = QHBoxLayout()
        for w in (self.keep, self.drop):
            w.setAutoDefault(False)
            row.addWidget(w)
        self.kept = QLabel()
        self.kept.setWordWrap(True)
        row.addWidget(self.kept, 1)
        layout.addLayout(row)
        head = QLabel("Once, for this window")
        head.setObjectName("title")
        layout.addSpacing(8)
        layout.addWidget(head)
        self._mine()

    def _item(self):
        self.schedules.reload()
        return next((i for i in self.schedules.items if i["kind"] == "brief"), None)

    def _mine(self):
        item = self._item()
        if item is not None and item["when"]["type"] == "weekly":
            self.at.setTime(QTime.fromString(item["when"]["time"], "HH:mm"))
            self.days.setCurrentIndex(1 if list(item["when"]["days"]) == [0, 1, 2, 3, 4] else 0)
        self._use(str((item or {}).get("calendar") or ""), changed=False)
        self.keep.setText("Turn on" if item is None else "Save changes")
        self.drop.setVisible(item is not None)
        self.kept.setText("" if item is None else f"On: {schedule.describe(item['when'], self.schedules.now())}."
                          + ("" if item["on"] and not self.schedules.paused else " Paused in the list of schedules."))

    def _use(self, calendar, changed=True):
        self.calendar = calendar
        self.source.setText("Calendar: none" if not calendar else "Calendar: your private link" if briefing.is_link(calendar)
                            else f"Calendar: {calendar}")
        self.use_none.setVisible(bool(calendar))
        if changed and self._item() is not None:
            self.kept.setText("Not saved yet.")

    def _file(self):
        name, _ = QFileDialog.getOpenFileName(self, "A calendar to read every day", "", "iCalendar (*.ics)")
        if name:
            self._use(name)

    def _link(self):
        text, ok = QInputDialog.getText(self, "Calendar link", "The private link to your calendar (https://…/basic.ics). Whoever has it "
                                        "can read the calendar.", QLineEdit.EchoMode.Password)
        if ok and text.strip():
            if briefing.is_link(text.strip()) and " " not in text.strip():
                self._use(text.strip())
            else:
                self.kept.setText("That isn't an https link.")

    def _keep(self):
        when = {"type": "weekly", "days": [0, 1, 2, 3, 4] if self.days.currentIndex() else [0, 1, 2, 3, 4, 5, 6],
                "time": self.at.time().toString("HH:mm")}
        ok, said = self.schedules.brief(when, self.calendar)
        self._mine()
        self.kept.setText(said)

    def _drop(self):
        self.schedules.remove({i["id"] for i in self.schedules.items if i["kind"] == "brief"})
        self._mine()
        self.kept.setText("Off. Jester has forgotten the calendar.")

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(int(self.winId()))

    def clear(self):
        self.pending.set()
        self.agenda.clear()
        self.notes.clear()

    def choose(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Read a local calendar once", "", "iCalendar (*.ics)")
        if filename:
            self.load(Path(filename), self.day.date().toPython())

    def load(self, path: Path, day: date):
        if self.pending.is_set() or not self.open_calendar.isEnabled():
            return
        self.open_calendar.setEnabled(False)
        self.day.setEnabled(False)
        self.status.setText("Reading this calendar locally…")
        later = Later(self)

        def present(result):
            later.deleteLater()
            if self.pending.is_set():
                return
            if result is None:
                self.status.setText("Could not read this calendar. Choose a UTF-8 .ics file up to 2 MiB and 2,000 events.")
                self.day.setEnabled(True)
                self.open_calendar.setEnabled(True)
                return
            self.status.setText(f"Partial calendar · {result.skipped} events skipped." if result.skipped else
                                "Snapshot loaded. Confirm meeting details against the original calendar.")
            self.agenda.setPlainText(result.display())
            self.notes.setPlainText(result.notes())
            self.tabs.setTabEnabled(1, bool(result.entries))

        def work():
            try:
                result = briefing.read(path, day, self.pending)
            except Exception:
                result = None
            if not self.pending.is_set():
                try:
                    later.call.emit(lambda: present(result))
                except RuntimeError:
                    pass  # the dialog closed before the worker returned

        threading.Thread(target=work, name="jester-briefing", daemon=True).start()
