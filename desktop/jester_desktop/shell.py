"""The frame of Jester's windows: pages in a sidebar on the left, the page on the right, a bar that stays at the bottom.

In a small window, or on a screen scaled to 200%, the sidebar becomes a list at the top.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from . import look
from .hud import theme as t
from .widgets import scrolled

SIDE_W = 288
SMALL_W, SMALL_H = 900, 560      # below this the sidebar gives way


class NavRow(QPushButton):
    """One page in the sidebar: an icon, its name, a line about it, and a tick when you are on it."""

    def __init__(self, name: str, icon: str) -> None:
        super().__init__(name)
        self.setObjectName("nav")
        self._icon, self.sub = icon, ""
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QPushButton#nav { max-height: 100px; min-height: 0; border: 0; }")

    def set_sub(self, text: str) -> None:
        self.sub = text
        self.setToolTip(text)
        self.setAccessibleDescription(text)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(SIDE_W - 60, look.sized(60 if self.sub else 44))

    minimumSizeHint = sizeHint

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        on = self.isChecked()
        if on or self.underMouse():
            p.setPen(QPen(QColor(t.WHITE), 1) if on else Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.SELECTED if on else t.SURFACE))
            p.drawRoundedRect(r, 10, 10)
        ink = t.TEXT if on or self.underMouse() else t.NAV
        mid = r.center().y()
        look.draw_icon(p, self._icon, QRectF(13, mid - 9, 18, 18), ink)
        right = r.right() - 12
        if on:
            look.draw_icon(p, "check", QRectF(right - 16, mid - 8, 16, 16), t.TEXT)
            right -= 24
        f, small = look.font(look.sized(14), QFont.Weight.Medium), look.font(look.sized(13))
        p.setFont(f)
        p.setPen(QColor(ink))
        line = look.sized(20)
        top = mid - (line - 1 if self.sub else line / 2)
        p.drawText(QRectF(41, top, right - 41, line), Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.sub:
            p.setFont(small)
            p.setPen(QColor(t.SUPPORT))
            p.drawText(QRectF(41, top + line, right - 41, look.sized(18)), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(small).elidedText(self.sub, Qt.TextElideMode.ElideRight, int(right - 41)))
        p.end()


class Shell(QWidget):
    def __init__(self, title: str, line: str, sign: QPixmap, note: str = "", beside: bool = False,
                 on_search: Callable[[str], None] | None = None) -> None:
        super().__init__()
        self.setObjectName("shell")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.on_page: Callable[[int], None] = self.show_page        # a click on a page; the window may do more
        self.rows: list[NavRow] = []
        self._group = QButtonGroup(self)

        self.side = QWidget()
        self.side.setObjectName("side")
        self.side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.side.setFixedWidth(SIDE_W)
        s = QVBoxLayout(self.side)
        s.setContentsMargins(24, 28, 12, 24)
        s.setSpacing(0)
        mark = QLabel()
        mark.setPixmap(sign)
        if beside:                                    # Jester's own mark with the title next to it
            head = QHBoxLayout()
            head.setSpacing(12)
            head.addWidget(mark)
            name = QLabel(title)
            name.setObjectName("title")
            head.addWidget(name, 1)
            s.addLayout(head)
            s.addSpacing(20)
        else:
            s.addWidget(mark)
            s.addSpacing(20)
            for text, name_, gap in ((title, "big", 6), (line, "dim", 24)):
                w = QLabel(text)
                w.setObjectName(name_)
                w.setWordWrap(True)
                s.addWidget(w)
                s.addSpacing(gap)
        self.search, self.search_small = QLineEdit(), QLineEdit()
        for box in (self.search, self.search_small):
            box.setPlaceholderText("Search settings")
            box.setAccessibleName("Search settings")
            box.setClearButtonEnabled(True)
            box.addAction(look.icon("search", 16, t.NAV), QLineEdit.ActionPosition.LeadingPosition)
            box.textEdited.connect(lambda text: (on_search or (lambda _t: None))(text))
            if on_search is None:
                box.hide()
        s.addWidget(self.search)
        s.addSpacing(16 if on_search is not None else 0)
        self._nav, self._low = QVBoxLayout(), QVBoxLayout()
        for lay in (self._nav, self._low):
            lay.setSpacing(4)
        names = QWidget()
        names.setObjectName("pane")
        self._nav.setContentsMargins(0, 0, 12, 0)     # room for the scroll bar when the window is low
        names.setLayout(self._nav)
        self._nav.setAlignment(Qt.AlignmentFlag.AlignTop)
        s.addWidget(scrolled(names), 1)
        s.addSpacing(12)
        if note:
            w = QLabel(note)
            w.setObjectName("small")
            w.setWordWrap(True)
            s.addWidget(w)
            s.addSpacing(12)
        self._low.setContentsMargins(0, 0, 12, 0)
        s.addLayout(self._low)

        self.top = QWidget()
        self.top.setObjectName("topbar")
        self.top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        h = QHBoxLayout(self.top)
        h.setContentsMargins(20, 12, 20, 12)
        h.setSpacing(12)
        small = QLabel()
        small.setPixmap(sign)
        small.setFixedSize(36, 36)
        small.setScaledContents(True)
        h.addWidget(small)
        self.pick = QComboBox()
        self.pick.setAccessibleName("Page")
        self.pick.activated.connect(lambda i: self.on_page(i))
        h.addWidget(self.pick, 1)
        h.addWidget(self.search_small, 1)

        self.pages = QStackedWidget()
        self.holder = QWidget()                       # the page's margins depend on the window's width
        self._page_lay = QVBoxLayout(self.holder)
        self._page_lay.setSpacing(8)
        self._page_lay.addWidget(self.pages, 1)

        self.bar = QWidget()
        self.bar.setObjectName("bar")
        self.bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._bar_lay = QHBoxLayout(self.bar)
        self._bar_lay.setSpacing(10)

        main = QVBoxLayout()
        main.setSpacing(0)
        main.addWidget(self.top)
        main.addWidget(self.holder, 1)
        main.addWidget(self.bar)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.side)
        lay.addLayout(main, 1)
        self._small: bool | None = None
        self._fit()

    def add_page(self, name: str, icon: str, page: QWidget, low: bool = False) -> NavRow:
        i = self.pages.addWidget(page)
        r = NavRow(name, icon)
        r.clicked.connect(lambda _=False: self.on_page(i))
        self._group.addButton(r)
        (self._low if low else self._nav).addWidget(r)
        self.rows.append(r)
        self.pick.addItem(name)
        if i == 0:
            r.setChecked(True)
        return r

    def add_to_bar(self, w: QWidget, stretch: int = 0) -> None:
        self._bar_lay.addWidget(w, stretch)

    def show_page(self, i: int) -> None:
        self.pages.setCurrentIndex(i)
        if i < len(self.rows):
            self.rows[i].setChecked(True)
            self.pick.setCurrentIndex(i)

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._fit()

    def _fit(self) -> None:
        small = self.width() < SMALL_W or self.height() < SMALL_H
        if small == self._small:
            return
        self._small = small
        self.side.setVisible(not small)
        self.top.setVisible(small)
        side = 20 if small else 40
        self._page_lay.setContentsMargins(side, 16 if small else 32, side, 0)
        self._bar_lay.setContentsMargins(side, 10 if small else 12, side, 10 if small else 12)
