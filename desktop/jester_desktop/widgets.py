"""Small Qt pieces shared by the settings windows."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QPainter
from PySide6.QtWidgets import QFrame, QLabel, QLayout, QPushButton, QScrollArea, QSizePolicy, QWidget

from .look import rich


class FlowLayout(QLayout):
    """Items in a row that wraps when the window is narrow."""

    def __init__(self, parent: QWidget | None = None, gap: int = 8) -> None:
        super().__init__(parent)
        self._items: list[Any] = []
        self._gap = gap
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: Any) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int) -> Any:  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int) -> Any:  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._place(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        return size

    def _place(self, rect: QRect, move: bool) -> int:
        x, y, line = rect.x(), rect.y(), 0
        for it in self._items:
            w = it.widget()
            if w is not None and w.isHidden():
                continue
            hint = it.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                x, y, line = rect.x(), y + line + self._gap, 0
            if move:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._gap
            line = max(line, hint.height())
        return y + line - rect.y()


class Later(QObject):
    """Runs a function on the UI thread: Later().call.emit(fn) from any thread."""

    call = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.call.connect(lambda fn: fn())


def fit(window: QWidget, width: int, height: int) -> None:
    """That size, or what the screen has room for beside the taskbar and a title bar. The bar with Done must not end up behind it."""
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is not None:
        room = screen.availableGeometry()
        width, height = min(width, room.width() - 16), min(height, room.height() - 48)
    window.resize(max(width, window.minimumWidth()), max(height, window.minimumHeight()))


def keep_in_sight(window: QWidget) -> None:
    """Its frame is known once it is shown: move it, if a part is beyond the free part of the screen."""
    if window.isMaximized() or window.isFullScreen() or window.isMinimized() or window.screen() is None:
        return
    room, frame = window.screen().availableGeometry(), window.frameGeometry()
    if not room.contains(frame):
        window.move(max(room.left(), min(frame.left(), room.right() + 1 - frame.width())), max(room.top(), min(frame.top(), room.bottom() + 1 - frame.height())))


def label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    w = QLabel(rich(text))
    w.setWordWrap(wrap)
    if name:
        w.setObjectName(name)
    return w


class Elided(QLabel):
    """One line that ends in … when there is no room for all of it."""

    def __init__(self, text: str, name: str = "") -> None:
        super().__init__(text)
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width()))
        p.end()


def button(text: str, fn: Callable[[], Any], name: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setAutoDefault(False)
    if name:
        b.setObjectName(name)
    b.clicked.connect(lambda _=False: fn())
    return b


def scrolled(page: QWidget) -> QScrollArea:
    """The page, with a scroll bar when the window is too small for it."""
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.Shape.NoFrame)
    s.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    s.setWidget(page)
    s.viewport().setAutoFillBackground(False)
    return s


def renamed(w: QWidget, name: str) -> None:
    """Another name for the style sheet, applied at once."""
    if w.objectName() != name:
        w.setObjectName(name)
        w.style().unpolish(w)
        w.style().polish(w)


def clear(layout: QLayout) -> None:
    while (it := layout.takeAt(0)) is not None:
        w = it.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear(it.layout())
