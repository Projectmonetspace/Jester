"""Live, local task list. Created on demand, with no timer while hidden."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QPlainTextEdit, QVBoxLayout,
)

from jester_core.secrets import hide_secrets
from . import look
from .hud import theme
from .hud.platform import exclude_from_capture
from .orchestrator import RESEARCH

ALL = "Paused with all tasks"


@dataclass(frozen=True)
class Entry:
    owner: Any
    control: Any
    job: Any
    title: str
    target: str
    activity: str
    usage: Any
    team: Any = None
    number: int = 0
    finding: str = ""

    @property
    def complete(self):
        return bool(self.number and self.team.finished(self.number))

    @property
    def status(self):
        if self.complete:
            outcome = getattr(self.team, "outcome", None)
            return outcome(self.number) if outcome else "Finished"
        if self.control.stopped:
            return "Stopping"
        if self.control.paused:
            return "Paused"
        return self.activity or "Working"

    def cursor(self):
        ui = self.owner.ui
        if (isinstance(self.job, str) or self.complete or self.control.stopped
                or getattr(ui, "control", None) is not self.control):
            return None
        return ui.cursor

    def details(self):
        usage = self.usage
        models = ", ".join(usage.by_model.copy()) if usage else ""
        cost = charge([self])
        steps = self.owner.step
        lines = [self.title, f"{self.target} · {self.status}", f"{steps} steps · {cost}",
                 models or ("Model details unavailable" if usage and usage.calls else "No model calls yet")]
        if position := self.cursor():
            x, y, width, height = position
            lines.append(f"Virtual cursor · last target ({x}, {y}) in {width} × {height}")
        if self.number and self.owner.sources:
            lines.append("Read " + ", ".join(self.owner.sources[-5:]))
        if self.finding:
            lines.append(self.finding)
        return hide_secrets("\n".join(lines))

    def apply(self, action, together=False):
        owner = self.owner
        with owner._lock:
            if (owner.control is not self.control or owner.current is not self.job
                    or self.complete or self.control.stopped):
                return
            if action == "stop":
                if self.number:
                    self.team.stop(self.number)
                elif self.team:
                    self.team.stop()
                elif isinstance(self.job, str):
                    owner._stop_current()
                else:
                    owner.stop_current(self.job)
                return
            if not self.can_pause():
                return
            if action == "pause" and not self.control.paused:
                if isinstance(self.job, str):
                    owner.on_takeover("Paused in Active tasks")
                else:
                    self.control.pause("Paused in Active tasks")
                if together:
                    self.control.pause_reason = ALL
            elif action == "resume" and self.control.paused:
                if isinstance(self.job, str):
                    owner.resume_foreground()
                else:
                    self.control.resume()

    def can_pause(self):
        if self.complete or self.control.stopped:
            return False
        if isinstance(self.job, str):
            return not self.owner.ui.asking and self.owner.ui.last_state != "approval"
        return not self.job.phone and not (self.owner.ui and self.owner.ui.card is not None)


def entries(session):
    rows = []
    with session._lock:
        if session.control and session.current:
            rows.append(Entry(session, session.control, session.current, session.current, "Desktop",
                              session.ui.last_state.capitalize(), session.active_usage))
        waiting = len(session.queue)
    for index, lane in enumerate(session.background._lanes(), 1):
        with lane._lock:
            waiting += len(lane.queue)
            job = lane.current
            if not job or not lane.control:
                continue
            team = job.team
            named = getattr(team, "label", None)
            target = "All tasks" if named else "Coordinator" if team else job.where or f"Browser {index}"
            rows.append(Entry(lane, lane.control, job, job.text, target, lane.doing, lane.active_usage, team))
            if team:
                for n, child in enumerate(team.children, 1):
                    sub = child.current
                    n = sub.lane if named else n      # of several tasks, only those that have started are here
                    rows.append(Entry(child, child.control, sub, sub.text.removeprefix(RESEARCH),
                                      named(n) if named else f"Research {n}", child.doing, child.active_usage, team, n, team.finding(n)))
    return rows, waiting


def charge(rows):
    whole = {id(r.team) for r in rows if r.team and not r.number}          # its count includes that of its parts
    uses = [r.usage for r in rows if r.usage is not None and not (r.number and id(r.team) in whole)]
    calls = sum(u.calls for u in uses)
    cost = sum(u.cost_usd for u in uses)
    partial = any(u.unknown_cost_calls for u in uses)
    suffix = " + unpriced calls" if partial else " estimated" if any(u.estimated_usd for u in uses) else ""
    return f"{calls} call{'s' if calls != 1 else ''} · ${cost:.4f}{suffix}"


def cursor_icon(position):
    """A miniature worker viewport. No screenshots, screen overlay or mouse events."""
    if not position:
        return QIcon()
    x, y, width, height = position
    pixmap = QPixmap(112, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(theme.MUTED))
        painter.setBrush(QColor(theme.CHIP))
        painter.drawRoundedRect(1, 1, 110, 62, 9, 9)
        cx, cy = round(10 + 92*x/width), round(10 + 44*y/height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.TEXT))
        painter.drawEllipse(cx-8, cy-8, 16, 16)
        painter.setBrush(QColor(theme.CHIP))
        painter.drawEllipse(cx-3, cy-3, 6, 6)
    return QIcon(pixmap)


class ActiveTasks(QDialog):
    def __init__(self, session):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Jester · Active tasks")
        self.session = session
        self.rows = []
        self._choose_first = True
        look.dress(self)
        self.resize(520, 450)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(10)
        self.count = QLabel()
        self.count.setObjectName("title")
        layout.addWidget(self.count)
        self.listing = QListWidget()
        self.listing.setIconSize(QSize(56, 32))
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.listing.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.listing.setAccessibleName("Active tasks")
        self.listing.currentRowChanged.connect(self.selected)
        layout.addWidget(self.listing, 2)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("Task details")
        layout.addWidget(self.detail, 2)
        self.total = QLabel()
        self.total.setObjectName("dim")
        layout.addWidget(self.total)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.toggle = self.button(bar, "Pause", self.change)
        self.end = self.button(bar, "Stop", lambda: self.change(stop=True))
        bar.addStretch()
        self.pause_all = self.button(bar, "Pause all", self.change_all)
        self.button(bar, "Stop all", self.stop_all)
        note = QLabel("Pause applies between actions to current desktop and browser tasks. Stop all also clears the queue.")
        note.setWordWrap(True)
        note.setObjectName("small")
        layout.addWidget(note)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)

    def button(self, bar, text, callback):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(callback)
        bar.addWidget(button)
        return button

    def present(self, hud):
        if self.isVisible():
            self.hide()
            return
        if hud.isVisible():
            x, bottom, top = hud.view.card_anchor(hud.x(), hud.y())
            area = hud.screen().availableGeometry()
            y = bottom if bottom + self.height() <= area.bottom() else top - self.height()
            self.move(max(area.left(), min(int(x - self.width()/2), area.right() - self.width())),
                      max(area.top(), min(int(y), area.bottom() - self.height())))
        self.show()
        self.raise_()

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(int(self.winId()))
        self.refresh()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        self.rows = []
        self._choose_first = True
        self.listing.clear()
        self.detail.clear()
        super().hideEvent(event)

    def current(self):
        i = self.listing.currentRow()
        return self.rows[i] if 0 <= i < len(self.rows) else None

    def refresh(self):
        selected = self.current()
        rows, waiting = entries(self.session)
        self.rows = rows
        self.listing.blockSignals(True)
        while self.listing.count() > len(rows):
            self.listing.takeItem(self.listing.count()-1)
        choice = 0 if self._choose_first else -1
        if rows:
            self._choose_first = False
        for i, row in enumerate(rows):
            if selected and selected.control is row.control:
                choice = i
            if i >= self.listing.count():
                self.listing.addItem(QListWidgetItem())
            item = self.listing.item(i)
            pos = row.cursor()
            key = list(pos) if pos else None
            if item.data(Qt.ItemDataRole.UserRole) != key:
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setIcon(cursor_icon(pos))
                item.setToolTip("Virtual cursor · last successful target in this task" if pos else "")
            label = f"{hide_secrets(row.target)}  ·  {hide_secrets(row.status)[:36]}  —  {hide_secrets(row.title)[:100]}"
            if item.text() != label:
                item.setText(label)
        self.listing.setCurrentRow(choice if rows else -1)
        self.listing.blockSignals(False)
        active = sum(not r.complete for r in rows)
        self.count.setText(f"{active} active   ·   {waiting} queued")
        self.total.setText("Listed tasks   ·   " + charge(rows))
        available = [r for r in rows if r.can_pause()]
        self.pause_all.setEnabled(bool(available))
        self.pause_all.setText("Resume all" if available and all(r.control.paused for r in available) else "Pause all")
        self.selected()

    def selected(self):
        row = self.current()
        self.toggle.setEnabled(bool(row and row.can_pause()))
        self.end.setEnabled(bool(row and not row.complete and not row.control.stopped))
        self.toggle.setText("Resume" if row and row.control.paused else "Pause")
        details = row.details() if row else "Select a task." if self.rows else "No tasks running."
        if self.detail.toPlainText() != details:
            self.detail.setPlainText(details)

    def change(self, stop=False):
        row = self.current()
        if row:
            action = "stop" if stop else self.toggle.text().lower()
            if action == "resume" and row.owner is self.session:
                self.hide()
            row.apply(action)
            self.refresh_if_open()

    def change_all(self):
        rows = self.rows
        action = "resume" if self.pause_all.text() == "Resume all" else "pause"
        if action == "resume" and any(r.owner is self.session for r in rows):
            self.hide()
        if action == "resume" and (ours := [r for r in rows if r.control.pause_reason == ALL and r.control.paused]):
            rows = ours                         # one that you paused by itself, before, stays paused
        for row in rows:
            row.apply(action, True)
        self.refresh_if_open()

    def stop_all(self):
        self.session.stop()
        self.refresh_if_open()

    def refresh_if_open(self):
        if self.isVisible():
            self.refresh()
