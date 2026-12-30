"""The local calendar permission lasts for one file read and one open window."""
from __future__ import annotations

import threading
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (QDateEdit, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout)

from . import briefing
from .hud.platform import exclude_from_capture
from .widgets import Later


class BriefingWindow(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Morning briefing")
        self.resize(620, 540)
        layout = QVBoxLayout(self)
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
