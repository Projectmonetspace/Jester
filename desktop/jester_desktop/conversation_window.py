"""Open on both paired devices. Never execute or auto-forward text from a peer."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from .conversation import LIMIT, valid
from .hud.platform import exclude_from_capture
from .widgets import label


class ConversationWindow(QDialog):
    def __init__(self, together, session, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Shared conversation")
        self.resize(580, 560)
        self.together, self.session = together, session
        self._count = 0
        lay = QVBoxLayout(self)
        lay.addWidget(label("Open Shared conversation on your paired phone under Your computer. Review and edit "
                            "each entry before sending. Only the text you choose goes over the paired link. "
                            "Nothing runs automatically. Select text to copy it for a follow-up."))
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setAccessibleName("Shared conversation history")
        lay.addWidget(self.history, 2)
        self.draft = QPlainTextEdit()
        self.draft.setAccessibleName("Review before sharing")
        self.draft.setPlaceholderText("Type a message or review your last local exchange. Remove private details.")
        lay.addWidget(self.draft)
        lay.addWidget(label("Up to 5 entries each, 4,000 UTF-8 bytes per entry. Clears when either view closes, "
                            "the link drops or 15 minutes pass. The original task, logs and copies you made are separate."))
        buttons = QHBoxLayout()
        lay.addLayout(buttons)
        self.load_last = QPushButton("Load last exchange")
        self.share = QPushButton("Send to phone")
        self.leave = QPushButton("Close and clear")
        for button in (self.load_last, self.share, self.leave):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        self.leave.clicked.connect(self.reject)
        self.load_last.clicked.connect(self._load)
        self.share.clicked.connect(self._share)
        self.draft.textChanged.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(self._clear)
        self.share.setEnabled(False)
        self.load_last.setEnabled(False)
        self.timer.start(500)
        QTimer.singleShot(0, self, self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(int(self.winId()))

    def _load(self):
        if value := self.together.session.review_exchange():
            self.draft.setPlainText(value)

    def _share(self):
        self.refresh()
        if self.share.isEnabled() and self.session.share(self.draft.toPlainText()):
            self.draft.clear()
        self.refresh()

    def refresh(self):
        active, ready, rows = self.session.view()
        if not active or self.together.session.running or self.together.locked():
            self.share.setEnabled(False)
            if self.timer.isActive():
                self.reject()
            return
        if self._count != len(rows):
            self.history.setPlainText("\n\n".join(f"{sender}\n{text}" for sender, text in rows))
            self._count = len(rows)
        phone = self.together.peers.phones.get(self.session.who, "Phone")
        text = self.draft.toPlainText()
        usable = valid(text)
        state = "Connected" if ready else "Waiting for the phone"
        if text and not usable:
            state = "Shorten this draft or remove non-printing characters"
        self.status.setText(f"{phone} · {state} · {self.session.sent}/{LIMIT} sent")
        self.share.setEnabled(ready and usable and self.session.sent < LIMIT)
        self.load_last.setEnabled(not text and bool(getattr(self.together.session, "_reviewable", False)))

    def _clear(self):
        self.timer.stop()
        self.together.clear_conversation(self.session)
        self.draft.setPlainText("")
        self.history.setPlainText("")
