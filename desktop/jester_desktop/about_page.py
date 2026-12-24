"""The About page: what Jester is, where its code and credits are, and who makes it."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPainter
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import __version__, look
from .hud import theme as t
from .widgets import label

SOURCE = "https://github.com/Projectmonetspace/Jester"
LINKS = (("Source code and licence", SOURCE), ("Credits", f"{SOURCE}/blob/main/NOTICE.md"),
         ("Privacy: what goes where", f"{SOURCE}/blob/main/docs/PRIVACY.md"))


class LinkRow(QPushButton):
    def __init__(self, text: str, url: str) -> None:
        super().__init__(text)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(url)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QPushButton { max-height: 100px; min-height: 0; border: 0; }")
        self.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(320, 48)

    minimumSizeHint = sizeHint

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(QRectF(0, r.bottom() - 1, r.width(), 1), QColor(*t.LINE))
        p.setFont(look.font(15, QFont.Weight.Medium))
        p.setPen(QColor(t.TEXT))
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        look.draw_icon(p, "chevron-right", QRectF(r.right() - 22, r.center().y() - 9, 18, 18),
                       t.TEXT if self.underMouse() else t.NAV)
        p.end()


class AboutPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("pane")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 16)
        lay.setSpacing(0)
        lay.addLayout(self._sign(look.balls_pixmap(44), "Jester", "big", f"Version {__version__}", 16))
        lay.addSpacing(24)
        what = label("An open-source assistant that sees your screen and does what you ask, with the AI model you choose.")
        what.setMaximumWidth(560)
        lay.addWidget(what)
        lay.addSpacing(20)
        for text, url in LINKS:
            row = LinkRow(text, url)
            row.setMaximumWidth(560)
            lay.addWidget(row)
        lay.addSpacing(40)
        lay.addLayout(self._sign(look.monet_mark(56), "Project Monet", "name",
                                 look.link("projectmonet.org", "https://projectmonet.org"), 20))
        lay.addStretch(1)

    @staticmethod
    def _sign(pm: Any, name: str, style: str, sub: str, gap: int) -> QHBoxLayout:
        row, text = QHBoxLayout(), QVBoxLayout()
        row.setSpacing(gap)
        pic = label()
        pic.setPixmap(pm)
        row.addWidget(pic)
        text.setSpacing(2)
        text.addWidget(label(name, style, False))
        second = label(sub, "dim", False)
        second.setOpenExternalLinks(True)
        text.addWidget(second)
        row.addLayout(text, 1)
        return row
