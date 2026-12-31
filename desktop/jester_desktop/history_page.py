"""Tools, History: what you asked and what Jester answered. Off until you choose how long to keep it."""
from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jester_core import settings
from jester_core.config import Config
from jester_core.history import History, rules
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QPlainTextEdit, QVBoxLayout, QWidget)

from .settings_page import SureButton

SHOWN = 200          # more are found by searching


class HistoryPage(QWidget):
    def __init__(self, cfg: Callable[[], Config], reload: Callable[[], None], phones: Callable[[], bool]) -> None:
        super().__init__()
        self.cfg, self.reload, self.phones = cfg, reload, phones
        self._seen: Any = None
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        words = QLabel("What you asked and what Jester answered, for as long as you say. It stays on your devices, encrypted, and no model reads it. "
                       "What looks like a password, a code or a card number is left out.")
        words.setWordWrap(True)
        lay.addWidget(words)
        self.keep = QComboBox()
        self.keep.setAccessibleName("Keep the history for")
        for days, name in rules()["keep_days"]:
            self.keep.addItem(name, days)
        self.keep.activated.connect(lambda _i: self._save("log.conversation_days", self.keep.currentData()))
        self.share = QCheckBox("Share it with my phone")
        self.share.setToolTip("Turn it on there too. What you delete goes on both, also when this is off.")
        self.share.toggled.connect(lambda on: self._filling or self._save("devices.share_history", on))
        row = QHBoxLayout()
        row.addWidget(QLabel("Keep for"))
        row.addWidget(self.keep)
        row.addStretch(1)
        row.addWidget(self.share)
        lay.addLayout(row)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setAccessibleName("Search the history")
        self.search.textChanged.connect(lambda _t: self.refresh(True))
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setAccessibleName("History")
        self.list.setMinimumHeight(150)
        self.list.currentItemChanged.connect(lambda *_: self._show())
        lay.addWidget(self.list, 2)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("What was said")
        self.text.setMinimumHeight(90)
        lay.addWidget(self.text, 1)
        self.note = QLabel("")
        self.note.setObjectName("dim")
        self.note.setWordWrap(True)
        self.delete = QPushButton("Delete")
        self.delete.clicked.connect(lambda: self.remove())
        self.all = SureButton("Delete all", self.clear, lambda words, _kind: self.note.setText(words))
        self.save_as = QPushButton("Export…")
        self.save_as.clicked.connect(lambda: self.export())
        row = QHBoxLayout()
        for b in (self.delete, self.all):
            b.setAutoDefault(False)
            row.addWidget(b)
        row.addStretch(1)
        self.save_as.setAutoDefault(False)
        row.addWidget(self.save_as)
        lay.addLayout(row)
        lay.addWidget(self.note)
        self.refresh(True)

    def _days(self) -> int:
        return int(self.cfg().log.get("conversation_days") or 0)

    def _save(self, key: str, value: Any) -> None:
        try:
            settings.save(self.cfg(), {key: value})
        except (OSError, ValueError) as e:
            self.note.setText(f"Couldn't save: {e}")
        else:
            self.note.setText("")
            self.reload()
            History(self._days()).prune()
        self.refresh(True)

    def refresh(self, force: bool = False) -> None:
        """Every 0.7 s while the window is open: the phone or a task may have changed it."""
        h = History(self._days())
        now = ([e["id"] for e in h.entries], h.keep, bool(self.cfg().devices.get("share_history", False)), self.phones())
        if now == self._seen and not force:
            return
        self._seen, self._filling = now, True
        self.keep.setCurrentIndex(max(0, self.keep.findData(h.keep)))
        self.share.setChecked(now[2])
        self.share.setVisible(now[3])
        chosen = self._id()
        found = h.find(self.search.text())
        self.list.clear()
        for e in found[:SHOWN]:
            when = time.strftime("%d %b, %H:%M", time.localtime(e["at"]))
            item = QListWidgetItem(f"{e['you'][:120]}\n{when}" + (f" · {e['where']}" if e["where"] else "") + ("" if e["ok"] else " · didn't finish"))
            item.setData(Qt.ItemDataRole.UserRole, e)
            self.list.addItem(item)
            if e["id"] == chosen:
                self.list.setCurrentItem(item)
        self._filling = False
        for w in (self.search, self.list, self.text, self.delete, self.all, self.save_as):
            w.setEnabled(bool(h.entries))
        self.list.setVisible(h.keep > 0)
        self.text.setVisible(h.keep > 0)
        self.search.setVisible(h.keep > 0)
        if len(found) > SHOWN:
            self.note.setText(f"The newest {SHOWN} of {len(found)}. Search for older ones.")
        elif not h.entries:
            self.note.setText("Nothing is kept." if h.keep <= 0 else "Nothing yet. Your next task shows up here.")
        elif not found:
            self.note.setText("Nothing with these words.")
        elif self.note.text().startswith(("Nothing", "The newest")):
            self.note.setText("")
        self._show()

    def _id(self) -> str:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole)["id"] if item is not None else ""

    def _show(self) -> None:
        if self._filling:
            return
        item = self.list.currentItem()
        self.delete.setEnabled(item is not None)
        e = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        self.text.setPlainText(f"You: {e['you']}\n\nJester: {e['reply'] or '(no words)'}" if e else "")

    def remove(self) -> None:
        if chosen := self._id():
            ok = History(self._days()).delete({chosen})
            self.refresh(True)
            self.note.setText(self._gone("Deleted") if ok else "Couldn't delete it.")

    def clear(self) -> str:
        ok = History(self._days()).clear()
        self.refresh(True)
        return self._gone("All of it is deleted") if ok else "Couldn't delete it."

    def _gone(self, what: str) -> str:
        return f"{what}. It goes on your phone too, as soon as it is connected." if self.phones() else f"{what}."

    def export(self, path: str = "") -> None:
        path = path or QFileDialog.getSaveFileName(self, "Export the history", "jester-history.md", "Text (*.md *.txt)")[0]
        if not path:
            return
        try:
            Path(path).write_text(History(self._days()).text(), encoding="utf-8")
        except OSError as e:
            self.note.setText(f"Couldn't save: {e.strerror or e}")
            return
        self.note.setText("Saved. That file isn't encrypted, and deleting here doesn't change it.")
