"""Read one saved task on demand. Keep raw model replies, typed text and screenshots out of the summary."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from jester_core import log

from . import look


def summary(records: list[dict[str, Any]]) -> str:
    lines = []
    steps = {}
    end = {}
    for row in records:
        if not isinstance(row, dict):
            continue
        kind = row.get("kind")
        if kind == "task_start":
            lines.append(str(row.get("message", "")))
        elif kind == "action":
            # A planned action, its grounded target and its result can share a step.
            step = row.get("step")
            if isinstance(step, int):
                steps[step] = row
        elif kind == "task_end":
            end = row
    for step, row in steps.items():
        action, result = row.get("action") or {}, row.get("result") or {}
        name = action.get("action", row.get("message") or "Action")
        if name == "open_app" or row.get("message") == "local window command":
            name = f"{name} {action.get('name', '')}".strip()
        status = ("already minimized" if result.get("already") else "done" if result.get("ok")
                  else "failed" if "ok" in result else "requested")
        lines.append(f"{step}. {name} — {status}")
    if end:
        lines.append(str(end.get("message") or "Finished"))
        lines.extend(str(model) for model in (end.get("action") or {}).get("models", []))
    elif lines:
        lines.append("No final result recorded yet.")
    return "\n\n".join(lines) or "No readable steps in this log."


class TaskLogs(QDialog):
    loaded = Signal(int, str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Jester · Task logs")
        self.resize(640, 470)
        look.dress(self)
        self._request = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        title = QLabel("Recent task logs")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addWidget(QLabel("Choose a task to see the request, actions and models used on this computer."))
        self.tasks = QComboBox()
        self.tasks.setAccessibleName("Recent tasks, newest first")
        self.tasks.currentIndexChanged.connect(self._read)
        layout.addWidget(self.tasks)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        layout.addWidget(self.details)
        buttons = QHBoxLayout()
        self.folder = QPushButton("Open logs folder")
        self.folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.root))))
        buttons.addWidget(self.folder)
        buttons.addStretch()
        close = QPushButton("Done")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.loaded.connect(self._display)
        self.finished.connect(self._clear)

    def _clear(self) -> None:
        self._request += 1
        self.details.clear()

    def refresh(self, directory: str) -> None:
        self._clear()
        self.root = Path(directory or log.log_dir()).absolute()
        self.tasks.clear()
        self.folder.setEnabled(self.root.is_dir())
        try:
            items = sorted((p for p in self.root.iterdir() if p.is_dir() and not p.is_symlink()
                            and (p / "steps.jsonl").is_file()), reverse=True) if self.root.is_dir() else []
        except OSError:
            self.details.setPlainText("Couldn't open the logs folder.")
            return
        if not items:
            self.details.setPlainText("No saved tasks here. Check whether task logging is enabled in Settings.")
        for path in items[:30]:
            try:
                at = datetime.strptime(path.name[:15], "%Y%m%d-%H%M%S")
                label = f"{at:%Y-%m-%d  %H:%M:%S}   ·   {path.name[16:]}"
            except ValueError:
                label = path.name
            self.tasks.addItem(label, path.name)

    def _read(self, index: int) -> None:
        if index < 0:
            return
        self._request += 1
        request, path = self._request, self.root / self.tasks.itemData(index)
        self.details.setPlainText("Reading task…")

        def read() -> None:
            try:
                text = summary(log.read(path))
            except (OSError, ValueError, TypeError, AttributeError):
                text = "Couldn't read this task log."
            self.loaded.emit(request, text)

        QThreadPool.globalInstance().start(read)

    def _display(self, request: int, text: str) -> None:
        if request == self._request:
            self.details.setPlainText(text)
