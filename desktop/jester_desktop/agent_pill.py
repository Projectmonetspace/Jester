"""The small sign that says which program can see your screen, for as long as it can. A click ends it."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QWidget

from . import look
from .hud.platform import exclude_from_capture
from .widgets import button, label


class SharePill(QWidget):
    def __init__(self, stop: Callable[[], Any]) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setObjectName("sharepill")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(look.STYLE + f"QWidget#sharepill {{ background: {look.t.SURFACE}; border: 1px solid {look.t.WARN}; }} "
                           "QPushButton { min-height: 26px; max-height: 26px; border-radius: 13px; padding: 0 12px; }")
        self.said = label("", "", wrap=False)
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        self.stop = button("Stop", stop, "danger")
        self.stop.setAccessibleName("Stop sharing the screen")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 8, 6)
        lay.addWidget(self.said)
        lay.addWidget(self.stop)

    def tell(self, names: list[str], live: bool) -> None:
        """Who can see the screen now. Nobody: gone."""
        if not names:
            self.hide()
            return
        self.said.setText(f"●  {' and '.join(names)} {'follow' if live and len(names) > 1 else 'follows' if live else 'can see'} your screen")
        self.adjustSize()
        if not self.isVisible():
            self.show()
            exclude_from_capture(int(self.winId()))
        if screen := QGuiApplication.primaryScreen():
            room = screen.availableGeometry()
            self.move(room.right() - self.width() - 16, room.bottom() - self.height() - 16)
