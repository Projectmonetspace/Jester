"""The Models page: which model does each job, and a picker over every model there is.

The list comes from jester_core.catalogue (free list calls, cached for a day): it shows at once from the cache and
refreshes behind it. Nothing here asks a model to answer except two buttons: "Measure speed" (the pinned Top picks,
at most five) and "Test this model" (one), and both show the most it can cost first.
"""
from __future__ import annotations

import html
import threading
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from jester_core import catalogue, pointing, slots, speedtest
from jester_core import config as jconfig
from jester_core import onboard
from jester_core.catalogue import Model, View
from jester_core.providers.router import TEMPERATURE
from jester_core.secrets import redact
from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from . import look as looks
from .hud import theme as th
from .widgets import Elided, FlowLayout, Later, button, clear, label

SHOWN_SLOTS = ("clicker", "planner", "stt", "grounder", "tts")
WIDE = 700                       # px: from here on the figures get their own columns, under a header
HEAD_H = 40
SPEECH_CHIPS = ("cheapest", "free", "new")
SPEECH_SORTS = ("cost", "newest", "name")
SPEECH_TABS = ("all", "favourites", "open", "local")
DOES = {"clicker": "Picks each click", "stt": "Speech into text", "grounder": "Finds unlabelled spots",
        "tts": "Reads replies aloud"}
THINKING = (("off", "Off (fastest)"), ("low", "Low"), ("high", "High"), ("default", "The model's own setting"))
HOSTS = (("auto", "Jester's choice"), ("price", "Cheapest"), ("latency", "First to answer"), ("throughput", "Fastest writer"))


class Rows(QAbstractListModel):
    """The filtered models, plus one row under the open model that holds its details."""

    def __init__(self, page: ModelsPage) -> None:
        super().__init__(page)
        self.page = page
        self.items: list[Model | None] = []      # None: the details row
        self.open_ref = ""

    def rowCount(self, parent: QModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(self.items)

    def model_at(self, index: QModelIndex) -> Model | None:
        return self.items[index.row()] if index.isValid() and index.row() < len(self.items) else None

    def data(self, index: QModelIndex, role: int = 0) -> Any:
        m = self.model_at(index)
        if m is None:
            return None
        if role == Qt.ItemDataRole.UserRole:
            return m
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return ", ".join(x for x in (m.name, m.maker, *self.page.badges(m), *self.page.figures(m),
                                         self.page.jobs(m.ref),
                                         "favourite" if m.ref in self.page.favourites else "") if x)
        if role == Qt.ItemDataRole.ToolTipRole:
            return m.id
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if self.model_at(index) is None:
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def set_models(self, models: list[Model]) -> None:
        self.beginResetModel()
        self.items = list(models)
        self.open_ref = ""
        self.endResetModel()

    def row_of(self, ref: str) -> int:
        return next((i for i, m in enumerate(self.items) if m is not None and m.ref == ref), -1)

    def close(self) -> None:
        i = next((i for i, m in enumerate(self.items) if m is None), -1)
        self.open_ref = ""
        if i >= 0:
            self.beginRemoveRows(QModelIndex(), i, i)
            del self.items[i]
            self.endRemoveRows()

    def open(self, ref: str) -> int:
        """Open a model's details; returns the row they are in (-1 when it isn't listed)."""
        self.close()
        i = self.row_of(ref)
        if i < 0:
            return -1
        self.beginInsertRows(QModelIndex(), i + 1, i + 1)
        self.items.insert(i + 1, None)
        self.endInsertRows()
        self.open_ref = ref
        return i + 1


class RowPainter(QStyledItemDelegate):
    """Draws a row. Only the visible ones are ever drawn, so 500 models scroll smoothly."""

    COLS, SPEECH_COLS, STAR = (150, 110, 140), (0, 0, 290), 48        # speed, intelligence, cost; the star

    def __init__(self, page: ModelsPage) -> None:
        super().__init__(page)
        self.page = page

    @property
    def cols(self) -> tuple[int, int, int]:
        return self.SPEECH_COLS if self.page.speech else self.COLS

    def sizeHint(self, option: Any, index: QModelIndex) -> QSize:  # noqa: N802
        if index.data(Qt.ItemDataRole.UserRole) is None:
            return QSize(100, self.page.detail_height)
        return QSize(100, 64 if self.page.view.viewport().width() >= WIDE else 86)

    def paint(self, p: QPainter, option: Any, index: QModelIndex) -> None:
        m: Model | None = index.data(Qt.ItemDataRole.UserRole)
        if m is None:
            return
        page = self.page
        r: QRect = option.rect
        picked = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(QRect(r.x(), r.bottom(), r.width(), 1), QColor(*th.LINE))
        if picked or hover:
            p.setPen(QPen(QColor(th.WHITE), 2 if page.view.hasFocus() else 1) if picked else Qt.PenStyle.NoPen)
            p.setBrush(QColor(th.SELECTED))
            p.drawRoundedRect(QRectF(r).adjusted(2, 2, -2, -2), 10, 10)
        big, small = looks.font(15, QFont.Weight.Medium), looks.font(13)
        fb, fs = QFontMetrics(big), QFontMetrics(small)
        wide = page.view.viewport().width() >= WIDE
        right = r.right() - self.STAR
        text_right = right - (sum(self.cols) + 12 if wide else 0)
        x, y = r.x() + 16, r.y() + 11

        def draw(x: int, y: int, w: int, text: str, font: QFont, fm: QFontMetrics, color: str) -> int:
            p.setFont(font)
            p.setPen(QColor(color))
            t = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, w))
            p.drawText(QRect(x, y, max(0, w), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t)
            return fm.horizontalAdvance(t)

        used = draw(x, y, text_right - x, m.name or m.id, big, fb, th.TEXT)
        if (jobs := page.jobs(m.ref)) and x + used + 50 < text_right:
            looks.draw_icon(p, "check", QRectF(x + used + 12, y + 3, 14, 14), th.TEXT)
            draw(x + used + 32, y, text_right - x - used - 32, jobs[2:], small, fs, th.TEXT)
        draw(x, y + 22, text_right - x, " · ".join(filter(None, (m.maker, *page.badges(m)))), small, fs, th.SUPPORT)
        if wide:
            cx = right - sum(self.cols)
            for w, text in zip(self.cols, page.columns(m), strict=True):
                if w and text:
                    figure = text[:1] in "$#" or text[:1].isdigit()
                    p.setFont(looks.font(14, QFont.Weight.Medium) if figure else small)
                    p.setPen(QColor(th.TEXT if figure else th.SUPPORT))
                    p.drawText(QRect(cx, r.y(), w - 14, r.height()), Qt.AlignmentFlag.AlignVCenter
                               | Qt.AlignmentFlag.AlignRight | Qt.TextFlag.TextWordWrap, text)
                cx += w
        else:
            draw(x, y + 42, text_right - x, " · ".join(t for t in page.figures(m) if t), small, fs, th.NAV)
        on = m.ref in page.favourites
        looks.draw_icon(p, "star", QRectF(right + (self.STAR - 18) / 2, r.center().y() - 9, 18, 18),
                        th.WHITE if on else th.NAV, filled=on)
        p.restore()


class Header(QWidget):
    """The names of the columns, above the list."""

    def __init__(self, view: ModelList) -> None:
        super().__init__(view)
        self.view = view

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        d = self.view.itemDelegate()
        if not isinstance(d, RowPainter):
            return
        p = QPainter(self)
        p.fillRect(QRect(0, self.height() - 1, self.width(), 1), QColor(*th.LINE))
        p.setFont(looks.font(13))
        p.setPen(QColor(th.SUPPORT))
        p.drawText(QRect(16, 0, 200, self.height()), Qt.AlignmentFlag.AlignVCenter, "Model")
        x = self.view.viewport().width() - 1 - d.STAR - sum(d.cols)
        for w, text in zip(d.cols, ("", "", "Price") if d.page.speech else ("Speed", "Intelligence", "20-step task"), strict=True):
            p.drawText(QRect(x, 0, w - 14, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, text)
            x += w
        p.end()


class ModelList(QListView):
    """Arrow keys move, Enter or Space opens, F is favourite, Escape closes the details."""

    toggled = Signal(str)
    starred = Signal(str)
    resized = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("models")
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setAccessibleName("Models")
        self.setProperty("ownFocus", True)         # the row the keyboard is on has a border of its own
        self.head = Header(self)
        self.head.hide()

    def current(self) -> Model | None:
        return self.currentIndex().data(Qt.ItemDataRole.UserRole)

    def keyPressEvent(self, e: Any) -> None:  # noqa: N802
        m = self.current()
        if m is not None and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.toggled.emit(m.ref)
        elif m is not None and e.key() == Qt.Key.Key_F and not e.modifiers():
            self.starred.emit(m.ref)
        elif e.key() == Qt.Key.Key_Escape and self.model().open_ref:
            self.toggled.emit(self.model().open_ref)
        else:
            super().keyPressEvent(e)

    def mouseReleaseEvent(self, e: Any) -> None:  # noqa: N802
        super().mouseReleaseEvent(e)
        i = self.indexAt(e.position().toPoint())
        m = i.data(Qt.ItemDataRole.UserRole)
        if e.button() == Qt.MouseButton.LeftButton and m is not None:
            star = e.position().x() > self.visualRect(i).right() - RowPainter.STAR
            (self.starred if star else self.toggled).emit(m.ref)

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        wide = self.viewport().width() >= WIDE
        if wide == self.head.isHidden():
            self.head.setVisible(wide)
            self.setViewportMargins(0, HEAD_H if wide else 0, 0, 0)
        self.head.setGeometry(1, 1, self.width() - 2, HEAD_H)
        self.resized.emit()


class Pick(QPushButton):
    """One Top pick: what it is best at, its name, cost and speed. The one in use has the white border and a tick."""

    def __init__(self, title: str, name: str, cost: str, speed: str, used: str) -> None:
        super().__init__()
        self.setAutoDefault(False)
        self.lines, self.used = (title, name, cost, speed), used
        self.setText("\n".join(filter(None, (*self.lines, used))))
        self.setAccessibleName(self.text().replace("\n", ", "))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QPushButton { max-height: 200px; min-height: 0; border: 0; }")

    @staticmethod
    def fonts() -> tuple[QFont, ...]:
        return looks.font(13), looks.font(15, QFont.Weight.Medium), looks.font(13), looks.font(13)

    def sizeHint(self) -> QSize:  # noqa: N802
        w = max(QFontMetrics(f).horizontalAdvance(t) + (24 if i == 0 and self.used else 0)
                for i, (f, t) in enumerate(zip(self.fonts(), self.lines, strict=True)))
        return QSize(w + 36, 124)

    minimumSizeHint = sizeHint

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = bool(self.used)
        p.setPen(QPen(QColor(th.WHITE) if on else QColor(*th.LINE), 1))
        p.setBrush(QColor(th.SELECTED if on or self.underMouse() else th.SURFACE))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        y = 15
        for f, text, h, color in zip(self.fonts(), self.lines, (22, 30, 20, 20),
                                     (th.SUPPORT, th.TEXT, th.SUPPORT, th.SUPPORT), strict=True):
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(QRect(16, y, self.width() - 32, 20), Qt.AlignmentFlag.AlignVCenter, text)
            y += h
        if on:
            looks.draw_icon(p, "check", QRectF(self.width() - 32, 17, 16, 16), th.TEXT)
        p.end()


class Roles(QWidget):
    """Who does what: the planner large, the others beside it, or under it when there is no room."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)
        self.big: QWidget | None = None
        self.small: list[QWidget] = []
        self._cols = 0

    def fill(self, big: QWidget, small: list[QWidget]) -> None:
        clear(self.grid)
        self.big, self.small, self._cols = big, small, 0
        self._place()

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._place()

    def _place(self) -> None:
        cols = 3 if self.width() >= 820 else 2 if self.width() >= 520 else 1
        if cols == self._cols or self.big is None:
            return
        self._cols = cols
        g = self.grid
        for w in (self.big, *self.small):
            g.removeWidget(w)
        for c in range(3):
            g.setColumnStretch(c, (0, 0, 0)[c] if c >= cols else (6 if cols == 3 and c == 0 else 5))
        g.addWidget(self.big, 0, 0, 2 if cols == 3 else 1, 1 if cols == 3 else cols)
        for i, w in enumerate(self.small):
            if cols == 3:
                g.addWidget(w, i // 2, 1 + i % 2)
            else:
                g.addWidget(w, 1 + i // cols, i % cols)
        self.updateGeometry()


class ModelsPage(QWidget):
    """cfg() gives the current config; saved(path) is called after a change; say(text, tone) shows a message."""

    def __init__(self, cfg: Callable[[], jconfig.Config], saved: Callable[[Any], None], say: Callable[..., None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cfg, self.saved, self.say = cfg, saved, say
        self.cat = catalogue.cached()
        self.measured = speedtest.saved()
        kept = catalogue.load_picker()
        self.favourites: set[str] = set(kept["favourites"])
        self.look: View = kept["view"]
        self.slot = ""                       # the job being chosen for; "": the whole list
        self.speech = False
        self.shown = catalogue.Shown([], {})
        self.detail_height = 0
        self.refreshing = self.testing = False
        self._then: list[Callable[[], None]] = []      # when the lists are there
        self._next: list[Callable[[], None]] = []      # when lists that begin loading after this are there
        self.has_credits = True
        self._filling = False
        self._jobs: dict[str, list[str]] = {}
        self._later = Later(self)
        self._build()
        self.reload()

    # ------------------------------------------------------------ layout

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()                # only scrolls when the window is too small for everything
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        inside = QWidget()
        inside.setObjectName("pane")
        self.scroll.setWidget(inside)
        outer.addWidget(self.scroll)
        lay = QVBoxLayout(inside)
        lay.setContentsMargins(4, 4, 10, 16)
        lay.setSpacing(12)
        head = QVBoxLayout()
        head.setSpacing(4)
        head.addWidget(label("Models", "title"))
        head.addWidget(label("Choose a preset, then review the voice models and fallbacks. Free services may have daily limits.", "dim"))
        lay.addLayout(head)

        # who does what, each with a Change button
        self.roles = Roles()
        self.preset = QComboBox()
        self.preset.setAccessibleName("Preset")
        self.preset.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.preset.setMinimumContentsLength(24)
        self.preset.activated.connect(lambda _: self._use_preset())
        self.preset_row = QWidget()
        row = self._preset_lay = QHBoxLayout(self.preset_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addWidget(label("Preset", "dim", False))
        row.addWidget(self.preset, 1)
        self.keep_btn = button("Save this mix…", self._save_preset)
        self.drop_btn = button("Delete preset", self._delete_preset)
        row.addWidget(self.keep_btn)
        row.addWidget(self.drop_btn)
        lay.addWidget(self.preset_row)
        self.routes = label("", "dim")
        self.routes.setTextFormat(Qt.TextFormat.PlainText)
        self.routes.setAccessibleName("Configured model destinations and spending limit")
        lay.addWidget(self.routes)
        lay.addWidget(self.roles)

        # one job: its order of models and its settings
        self.slot_box = QFrame()
        self.slot_box.setObjectName("card")
        self.slot_lay = QVBoxLayout(self.slot_box)
        self.slot_lay.setContentsMargins(16, 14, 16, 14)
        self.slot_lay.setSpacing(10)
        self.slot_box.hide()
        lay.addWidget(self.slot_box)

        # Top picks
        self.top = QWidget()
        t = QVBoxLayout(self.top)
        t.setContentsMargins(0, 12, 0, 8)
        t.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label("Top picks", "title", False))
        head.addStretch(1)
        self.measure_btn = button("Measure speed", self.measure)
        head.addWidget(self.measure_btn)
        t.addLayout(head)
        self.cards = QHBoxLayout()
        self.cards.setSpacing(12)
        inner = QWidget()
        inner.setObjectName("pane")
        inner.setLayout(self.cards)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.card_scroll = QScrollArea()
        self.card_scroll.setWidgetResizable(True)
        self.card_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.card_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.card_scroll.setWidget(inner)
        t.addWidget(self.card_scroll)
        lay.addWidget(self.top)

        # search and sort
        self.list_title = label("All models", "title")
        lay.addWidget(self.list_title)
        row = self._search_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        row.setSpacing(8)
        self.search = QLineEdit()
        self.search.addAction(looks.icon("search", 18, th.NAV), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setPlaceholderText("Search by name, maker or id")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search models")
        self.search.textChanged.connect(lambda _: self._wait.start())
        self.search.installEventFilter(self)
        self._wait = QTimer(self, interval=120, singleShot=True)
        self._wait.timeout.connect(self._view_changed)
        self.sort = QComboBox()
        self.sort.setAccessibleName("Sort by")
        self.sort.setToolTip("Sort by")
        self.sort.currentIndexChanged.connect(lambda _: self._view_changed())
        self.order_btn = QPushButton()
        self.order_btn.setAutoDefault(False)
        self.order_btn.setCheckable(True)
        self.order_btn.toggled.connect(lambda _: self._view_changed())
        self.refresh_btn = button("Refresh list", self.refresh)
        looks.put_icon(self.refresh_btn, "refresh-cw")
        row.addWidget(self.search, 1)
        rest = QHBoxLayout()
        rest.setSpacing(8)
        for w in (self.sort, self.order_btn, self.refresh_btn):
            rest.addWidget(w)
        rest.addStretch(0)
        row.addLayout(rest)
        lay.addLayout(row)

        # tabs and chips
        self.tab_btns: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        tabs = QWidget()
        flow = FlowLayout(tabs, 0)
        for k in catalogue.TABS:
            b = QPushButton()
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, k=k: self._pick_tab(k))
            group.addButton(b)
            flow.addWidget(b)
            self.tab_btns[k] = b
        lay.addWidget(tabs)
        self.chip_btns: dict[str, QPushButton] = {}
        chips = QWidget()
        flow = FlowLayout(chips, 8)
        for k, n in catalogue.CHIP_NAMES.items():
            b = QPushButton(n)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.toggled.connect(lambda on, b=b: looks.put_icon(b, "check" if on else ""))
            b.toggled.connect(lambda _: self._view_changed())
            flow.addWidget(b)
            self.chip_btns[k] = b
        for k, tip in (("smartest", "The best 25% of the rated models in this tab"),
                       ("fastest", "The best 25% by OpenRouter's speed ranking in this tab"),
                       ("cheapest", "The cheapest 25% in this tab"),
                       ("quiet", "Doesn't think before answering, or can be told not to"),
                       ("recommended", "The models Jester's own presets use")):
            self.chip_btns[k].setToolTip(tip)
        self.clear_btn = button("Clear filters", self.clear_filters, "link")
        flow.addWidget(self.clear_btn)
        lay.addWidget(chips)
        self.hidden = QLabel()
        self.hidden.setObjectName("dim")
        self.hidden.setTextFormat(Qt.TextFormat.RichText)
        self.hidden.linkActivated.connect(lambda _: self.chip_btns["sees"].setChecked(False))
        lay.addWidget(self.hidden)
        self.note = label("", "dim")
        lay.addWidget(self.note)
        self.add_row = QWidget()
        row = QHBoxLayout(self.add_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.add_field = QLineEdit()
        self.add_field.setPlaceholderText("Add an Ollama or Hugging Face GGUF name, e.g. hf.co/maker/Model-GGUF")
        self.add_field.returnPressed.connect(self._add_uncensored)
        row.addWidget(self.add_field, 1)
        row.addWidget(button("Add", self._add_uncensored))
        lay.addWidget(self.add_row)

        # the list
        self.view = ModelList(self)
        self.view.setMinimumHeight(320)
        self.rows = Rows(self)
        self.view.setModel(self.rows)
        self.painter = RowPainter(self)
        self.view.setItemDelegate(self.painter)
        self.view.toggled.connect(self.toggle)
        self.view.starred.connect(self.star)
        self.view.resized.connect(self._resized)
        lay.addWidget(self.view, 1)
        self.empty = QFrame()
        self.empty.setObjectName("card")
        e = QVBoxLayout(self.empty)
        e.addStretch(1)
        self.empty_text = label("")
        self.empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_btn = button("", lambda: None)
        e.addWidget(self.empty_text)
        e.addWidget(self.empty_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        e.addStretch(1)
        self.empty.hide()
        lay.addWidget(self.empty, 1)
        self.foot = label("", "dim")
        lay.addWidget(self.foot)

        for keys in ("Ctrl+F", "/"):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(self._focus_search)
        self._set_controls()

    def _focus_search(self) -> None:
        if isinstance(self.focusWidget(), QLineEdit) and self.focusWidget() is not self.search:
            self.focusWidget().insert("/")       # "/" is part of model names: type it
            return
        if self.focusWidget() is self.search:
            self.search.insert("/")
            return
        self.search.setFocus()
        self.search.selectAll()

    def eventFilter(self, obj: Any, e: QEvent) -> bool:  # noqa: N802
        if obj is self.search and e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return):
            self._wait.stop()
            self._view_changed()
            self.view.setFocus()
            if self.rows.items and not self.view.currentIndex().isValid():
                self.view.setCurrentIndex(self.rows.index(0))
            return True
        return super().eventFilter(obj, e)

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        d = QBoxLayout.Direction
        self._search_lay.setDirection(d.LeftToRight if self.width() >= 640 else d.TopToBottom)

    # ------------------------------------------------------------ what a row says

    def badges(self, m: Model) -> list[str]:
        return catalogue.badges(m, catalogue.uncensored(m, self.cfg().picker.get("uncensored") or []))

    def figures(self, m: Model) -> tuple[str, str, str]:
        """(cost, intelligence, speed)."""
        if m.kind in ("stt", "tts"):
            return catalogue.cost_text(m), "", ""
        brains = catalogue.intelligence_text(m)
        return (catalogue.cost_text(m), brains if m.intelligence is None else f"Intelligence {brains}",
                catalogue.speed_text(m, self.measured))

    def columns(self, m: Model) -> tuple[str, str, str]:
        """(speed, intelligence, cost), short enough for a column with its name above it."""
        if m.kind in ("stt", "tts"):
            return "", "", catalogue.cost_text(m)
        cost, brains, _ = self.figures(m)
        got, rank = self.measured.get(m.ref), m.ranks.get("speed")
        if got:
            speed = f"No answer, {catalogue.day(got['at'])}" if got.get("s") is None else f"{got['s']:.2f} s, {catalogue.day(got['at'])}"
        else:
            speed = f"#{rank} on OpenRouter" if rank else "Unknown"
        if m.price_in is not None or m.varies or m.local or m.free:
            cost = cost.replace(" per 20-step task", "").replace("free (daily limit)", "Free, daily limit")
        return speed, brains.replace("Intelligence ", "").capitalize(), cost[:1].upper() + cost[1:]

    def jobs(self, ref: str) -> str:
        """"✓ Clicker, Planner" for a model that is in use now."""
        got = self._jobs.get(ref)
        return "✓ " + ", ".join(got) if got else ""

    # ------------------------------------------------------------ filling

    def reload(self) -> None:
        """After the config or the lists changed."""
        cfg = self.cfg()
        self._jobs = {}
        for s in SHOWN_SLOTS:
            if ref := slots.now(cfg, s).ref:
                self._jobs.setdefault(ref, []).append(slots.TITLES[s])
        self.routes.setText(slots.data_routes(cfg))
        self._fill_roles()
        self._fill_presets()
        self._fill_slot()
        self._fill_top()
        self._fill_list()

    def _fill_roles(self) -> None:
        cfg = self.cfg()
        self.roles.fill(self._planner_card(slots.now(cfg, "planner")),
                        [self._role_card(s, slots.now(cfg, s)) for s in ("clicker", "stt", "grounder", "tts")])

    def _change(self, slot: str, now: slots.Slot, style: str = "") -> QPushButton:
        b = button("Change", lambda: self.choose_for(slot), style)
        b.setAccessibleName(f"Change the {slots.TITLES[slot].lower()}, now {now.name}")
        b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return b

    def _planner_card(self, now: slots.Slot) -> QFrame:
        card = QFrame()
        card.setObjectName("picked" if self.slot == "planner" else "planner")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(4)
        lay.addWidget(label(slots.TITLES["planner"], "dim", False))
        name = Elided(now.name, "model")
        name.setToolTip(now.ref or now.name)
        lay.addWidget(name)
        lay.addWidget(label("Plans, types, and takes the steps the clicker isn't sure of", "dim"))
        lay.addStretch(1)
        lay.addSpacing(8)
        rule = QFrame()
        rule.setObjectName("rule")
        lay.addWidget(rule)
        lay.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(20)
        m = self.cat.get(now.ref) if now.ref else None
        if m is not None:
            cost, _, what = catalogue.cost_text(m).partition(" per ")
            for figure, words in ((cost[:1].upper() + cost[1:], f"per {what}" if what else "to use"),
                                  (f"{m.intelligence:g}" if m.intelligence is not None else "", "intelligence")):
                if figure:
                    col = QVBoxLayout()
                    col.setSpacing(0)
                    col.addWidget(label(figure, "figure", False))
                    col.addWidget(label(words, "small", False))
                    row.addLayout(col)
        row.addStretch(1)
        row.addWidget(self._change("planner", now, "primary"))
        lay.addLayout(row)
        return card

    def _role_card(self, slot: str, now: slots.Slot) -> QFrame:
        card = QFrame()
        card.setObjectName("picked" if self.slot == slot else "card")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 13, 14, 13)
        row.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = Elided(now.name, "name")
        name.setToolTip(now.ref or now.name)
        for w in (label(slots.TITLES[slot], "small", False), name, Elided(DOES[slot], "small")):
            col.addWidget(w)
        row.addLayout(col, 1)
        row.addWidget(self._change(slot, now))
        return card

    def _fill_presets(self) -> None:
        cfg = self.cfg()
        cur = slots.current_preset(cfg)
        mine = slots.saved_presets()
        self.preset.blockSignals(True)
        self.preset.clear()
        for name in [*jconfig.profiles(), *mine]:
            self.preset.addItem(slots.preset_label(name), name)
        if cur == "Custom":
            self.preset.addItem("Custom: your own mix", "Custom")
        self.preset.setCurrentIndex(max(0, self.preset.findData(cur)))
        self.preset.blockSignals(False)
        self.keep_btn.setVisible(cur == "Custom")
        self.drop_btn.setVisible(cur in mine)

    def _fill_top(self) -> None:
        self.picks = catalogue.top_picks(self.cat.models, self.measured, self.has_credits)
        clear(self.cards)
        for names, m in self.picks:
            cost, _, speed = self.figures(m)
            b = Pick(" · ".join(n.capitalize() for n in names), m.name, cost, speed, self.jobs(m.ref))
            b.setToolTip(m.id)
            self.cards.addWidget(b)
            b.clicked.connect(lambda _=False, r=m.ref: self.reveal(r))
        self.card_scroll.setFixedHeight(140)              # the cards, and room for a scroll bar under them
        self.top.setVisible(bool(self.picks) and not self.slot)
        models = [m for _, m in self.picks]
        self.measure_btn.setText(f"Measure speed ({len(models)} models, {speedtest.estimate_text(models)})")
        self._busy_buttons()

    def _tabs(self) -> tuple[str, ...]:
        if self.speech:
            return SPEECH_TABS
        return tuple(t for t in catalogue.TABS if t != "decision" or self.slot in ("", "clicker"))

    def _models(self) -> list[Model]:
        extra = [self._typed(r) for r in self.cfg().picker.get("uncensored") or [] if self.cat.get(r) is None]
        if self.slot:
            got = slots.offers(self.cfg(), self.slot, self.cat)
            return got + [m for m in extra if m.kind in slots.KINDS[self.slot]]
        return self.cat.models + extra

    @staticmethod
    def _typed(ref: str) -> Model:
        pid, mid = ref.split(":", 1)
        return Model(pid, mid, mid.split("/")[-1], mid.split("/")[-2] if "/" in mid else "", local=pid == "ollama",
                     free=pid == "ollama", open=True, description="You added this name. Download it with: ollama pull " + mid)

    def _set_controls(self) -> None:
        """Put the remembered view into the buttons."""
        self._filling = True
        self.tab_btns[self.look.tab].setChecked(True)
        for k, b in self.chip_btns.items():
            b.setChecked(k in self.look.chips)
            b.setVisible(not self.speech or k in SPEECH_CHIPS)
        for k, b in self.tab_btns.items():
            b.setVisible(k in self._tabs())
        self.sort.clear()
        for k, n in catalogue.SORT_NAMES.items():
            if not self.speech or k in SPEECH_SORTS:
                self.sort.addItem("Price" if self.speech and k == "cost" else n, k)
        self.sort.setCurrentIndex(max(0, self.sort.findData(self.look.sort)))
        self.order_btn.setChecked(self.look.reverse)
        self.search.setText(self.look.query)
        self._filling = False

    def _pick_tab(self, tab: str) -> None:
        if tab != self.look.tab:      # "Sees screen" is on by default everywhere but in Uncensored
            chips = self.look.chips - {"sees"} if tab == "uncensored" else (
                self.look.chips | {"sees"} if self.look.tab == "uncensored" else self.look.chips)
            self.look = replace(self.look, tab=tab, chips=chips)
            self._set_controls()
        self._view_changed()

    def _view_changed(self) -> None:
        if self._filling:
            return
        tab = next(k for k, b in self.tab_btns.items() if b.isChecked())
        chips = frozenset(k for k, b in self.chip_btns.items() if b.isChecked() and (not self.speech or k in SPEECH_CHIPS))
        self.look = View(tab, chips, self.search.text().strip(), self.sort.currentData(), self.order_btn.isChecked())
        if not self.slot:
            catalogue.save_picker(self.favourites, self.look)
        self._fill_list()

    def clear_filters(self) -> None:
        self.look = replace(self.look, chips=frozenset(), query="")
        self._set_controls()
        self._view_changed()

    def _fill_list(self) -> None:
        cfg, keep = self.cfg(), self.view.current()
        opened = self.rows.open_ref
        kinds = slots.KINDS[self.slot] if self.slot else ("chat", "decision")
        self.shown = catalogue.show(
            self._models(), self.look, kinds=kinds, favourites=self.favourites,
            extra_uncensored=cfg.picker.get("uncensored") or [], recommended=catalogue.recommended_refs(cfg),
            frontier_top=int(cfg.picker.get("frontier_top", catalogue.FRONTIER_TOP)))
        for k, b in self.tab_btns.items():
            name = "On this computer" if self.speech and k == "local" else catalogue.TAB_NAMES[k]
            b.setText(f"{name}  {self.shown.counts.get(k, 0)}")
        first = {"newest": ("Newest first", "Oldest first"), "name": ("A to Z", "Z to A"),
                 "cost": ("Low to high", "High to low"), "intelligence": ("High to low", "Low to high"),
                 "value": ("High to low", "Low to high")}.get(self.look.sort, ("Best first", "Worst first"))
        self.order_btn.setText(("↓ " if not self.look.reverse else "↑ ") + first[self.look.reverse])
        n = self.shown.hidden_blind
        self.hidden.setText(f'{n} hidden: can\'t see the screen. {looks.link("Show all", "show")}')
        self.hidden.setVisible(n > 0)
        self.note.setText(self.shown.note)
        self.note.setVisible(bool(self.shown.note))
        self.clear_btn.setVisible(bool(self.look.chips or self.look.query))
        self.add_row.setVisible(self.look.tab == "uncensored" and not self.speech)
        self.rows.set_models(self.shown.models)
        self._fill_empty()
        self._fill_foot()
        i = self.rows.row_of(keep.ref) if keep is not None else -1
        if i >= 0:
            self.view.setCurrentIndex(self.rows.index(i))
        if opened and self.rows.row_of(opened) >= 0:
            self._open(opened, scroll=False)

    def _fill_empty(self) -> None:
        none = not self.shown.models
        self.view.setVisible(not none)
        self.empty.setVisible(none)
        if not none:
            return
        self.empty_btn.show()
        self.empty_btn.clicked.disconnect()
        if not self.cat.models:
            self.empty_text.setText("Loading the list of models…" if self.refreshing else
                                    "No list yet: OpenRouter can't be reached. Check your connection.")
            self.empty_btn.setText("Try again")
            self.empty_btn.setVisible(not self.refreshing)
            self.empty_btn.clicked.connect(lambda _=False: self.refresh())
        elif self.shown.drop:
            name = catalogue.CHIP_NAMES[self.shown.drop]
            k = self.shown.drop_gives
            self.empty_text.setText("No model matches all of these filters.")
            self.empty_btn.setText(f"Remove “{name}” to see {k} model{'s' if k != 1 else ''}")
            self.empty_btn.clicked.connect(lambda _=False, c=self.shown.drop: self.chip_btns[c].setChecked(False))
        elif self.look.query or self.look.chips:
            self.empty_text.setText(f"Nothing here matches “{self.look.query}”." if self.look.query else
                                    "No model matches these filters.")
            self.empty_btn.setText("Clear filters")
            self.empty_btn.clicked.connect(lambda _=False: self.clear_filters())
        else:
            self.empty_text.setText({"favourites": "No favourites yet. Press the star on a model, or F on the keyboard.",
                                     "local": "Ollama isn't running, or has no models. Get one with: ollama pull "
                                              "&lt;name&gt;, then press Refresh list."}.get(self.look.tab, "Nothing here."))
            self.empty_btn.hide()
            self.empty_btn.clicked.connect(lambda _=False: None)

    def _fill_foot(self) -> None:
        when = f"List from {catalogue.day(self.cat.fetched_at)}" if self.cat.fetched_at else "No list yet"
        if self.refreshing:
            when += ", refreshing…"
        bad = "; ".join(f"{catalogue.provider_name(p, self.cfg().providers.get(p))}: {why}"
                        for p, why in self.cat.problems.items())
        tail = "" if self.speech else (" Cost is an estimate at the lowest listed price. Models that only answer "
                                       "hours later (batch) aren't listed.")
        self.foot.setText(f"{len(self.shown.models)} models. {when}{f' ({bad})' if bad else ''}.{tail}")

    # ------------------------------------------------------------ one model's details

    def toggle(self, ref: str) -> None:
        if self.rows.open_ref == ref:
            i = self.rows.row_of(ref)
            self.rows.close()
            self.view.setCurrentIndex(self.rows.index(i))
            self.view.setFocus()
        else:
            self._open(ref)

    def _open(self, ref: str, scroll: bool = True) -> None:
        self.detail_height = 10
        at = self.rows.open(ref)
        if at < 0:
            return
        m = self.rows.items[at - 1]
        assert m is not None
        self.detail = self._details(m)
        self.view.setIndexWidget(self.rows.index(at), self.detail)
        self.view.setCurrentIndex(self.rows.index(at - 1))
        self._resized()
        first = next((b for b in self.detail.findChildren(QPushButton) if b.isEnabled()), None)
        if first is not None:
            QWidget.setTabOrder(self.view, first)
        if scroll:
            self.view.scrollTo(self.rows.index(at))
            self.view.scrollTo(self.rows.index(at - 1))

    def _resized(self) -> None:
        if self.rows.open_ref and getattr(self, "detail", None) is not None:
            w = self.view.viewport().width() - 8
            h = self.detail.heightForWidth(w)
            self.detail_height = max(h, self.detail.minimumSizeHint().height()) + 8
        self.view.scheduleDelayedItemsLayout()

    def _details(self, m: Model) -> QWidget:
        box = QFrame()
        box.setObjectName("details")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(8)
        text = " ".join(m.description.split())
        if len(text) > 420:
            text = text[:420].rsplit(" ", 1)[0] + "…"
        if text:
            d = label(html.escape(text))
            d.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(d)
        facts = [f"Id: {m.id}"]
        if m.context:
            facts.append(f"Context: {m.context:,} tokens")
        if m.kind in ("chat", "decision") and not m.free:
            facts.append("Price varies with the model it picks" if m.varies else "Price unknown" if m.price_in is None
                         else f"Input ${m.price_in * 1e6:.2f}, output ${(m.price_out or 0) * 1e6:.2f} per million tokens"
                         + (f", plus ${m.price_request:g} per request" if m.price_request else ""))
        elif m.kind in ("stt", "tts"):
            facts.append(catalogue.cost_text(m).capitalize())
        facts.append(f"Retires on {m.expires}" if m.expires else "No retirement date")
        if m.voices:
            facts.append(f"{len(m.voices)} voices")
        f = label(" · ".join(facts), "dim")
        f.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(f)
        if m.kind == "chat" and not m.vision:
            lay.addWidget(label("It reads the app's list of buttons and text instead of screenshots. Apps that don't "
                                "offer that list are harder for it.", "dim"))
        btns = QWidget()
        flow = FlowLayout(btns, 8)
        cfg = self.cfg()
        why = ""
        if self.slot:
            why = slots.accepts(cfg, self.slot, m)
            use = button(f"Use as {slots.TITLES[self.slot].lower()}", lambda: self.use(self.slot, m.ref), "primary")
            use.setEnabled(not why)
            flow.addWidget(use)
            add = button("Add as fallback", lambda: self._add_fallback(m.ref))
            add.setEnabled(not why and m.ref not in slots.chain(cfg, self.slot))
            flow.addWidget(add)
        else:
            for s, words in (("planner", "Use as planner"), ("clicker", "Use as clicker")):
                b = button(words, lambda s=s: self.use(s, m.ref), "primary" if s == "planner" else "")
                no = slots.accepts(cfg, s, m)
                b.setEnabled(not no)
                b.setToolTip(no)
                why = why or no
                flow.addWidget(b)
            every = button("Use for everything", lambda: self.use("", m.ref))
            every.setEnabled(m.kind == "chat")
            flow.addWidget(every)
        if m.kind in ("chat", "decision"):
            t = button(f"Test this model ({speedtest.estimate_text([m])})", lambda: self.test(m))
            t.setEnabled(not self.testing and slots.reachable(cfg, m.ref))
            t.setObjectName("test")
            flow.addWidget(t)
        if self.slot == "grounder" and why == slots.POINT_FIRST:
            t = button(f"Test where it points ({speedtest.cost_text(pointing.estimate(m))})", lambda: self.point(m), "primary")
            t.setEnabled(not self.testing and slots.reachable(cfg, m.ref))
            t.setObjectName("test")
            t.setToolTip("It is asked to point at three things in drawn pictures. Nothing of your screen is sent.")
            flow.addWidget(t)
        if m.hf_id:
            flow.addWidget(button("Licence", lambda: QDesktopServices.openUrl(QUrl(f"https://huggingface.co/{m.hf_id}"))))
        lay.addWidget(btns)
        if not slots.reachable(cfg, m.ref) and m.provider in cfg.providers:
            why = why or f"Add a {catalogue.provider_name(m.provider, cfg.providers[m.provider])} key on the Providers page to use it."
        if why:
            lay.addWidget(label(why, "dim"))
        return box

    def reveal(self, ref: str) -> None:
        """Show a Top pick in the list, open."""
        if self.rows.row_of(ref) < 0:
            self.look = replace(self.look, tab="all", chips=frozenset(), query="")
            self._set_controls()
            self._view_changed()
        if self.rows.open_ref != ref:
            self._open(ref)
        self.view.setFocus()

    def star(self, ref: str) -> None:
        self.favourites ^= {ref}
        catalogue.save_picker(self.favourites, self.look if not self.slot else catalogue.load_picker()["view"])
        if self.look.tab == "favourites":
            self._fill_list()
        else:
            self.view.viewport().update()
            pool = {m.ref for m in self._models()}
            self.tab_btns["favourites"].setText(f"{catalogue.TAB_NAMES['favourites']}  {len(self.favourites & pool)}")

    # ------------------------------------------------------------ choosing

    def _do(self, fn: Callable[[], Any], done: Callable[[Any], str]) -> None:
        try:
            got = fn()
        except (ValueError, OSError) as e:
            self.say(html.escape(str(e)), "error")
            return
        self.saved(got[0] if isinstance(got, tuple) else got)
        self.say(done(got), "ok")

    def use(self, slot: str, ref: str) -> None:
        cfg = self.cfg()
        if not slot:
            def told(got: Any) -> str:
                no = " It can't be the " + " or the ".join(slots.TITLES[s].lower() for s in got[1]) + \
                     ", so that stays as it was." if got[1] else ""
                return f"Saved. {html.escape(slots.line(self.cfg()))}.{no}"
            self._do(lambda: slots.choose_everything(cfg, ref), told)
            return
        self._do(lambda: slots.choose(cfg, slot, ref), lambda _: self._saved_text(slot))

    def _saved_text(self, slot: str) -> str:
        now = slots.now(self.cfg(), slot)
        ref = next(iter(slots.chain(self.cfg(), slot)), "")
        text = f"Saved. {slots.TITLES[slot]}: <b>{html.escape(now.name)}</b>."
        if ref and now.ref and ref != now.ref:
            pid = ref.split(":", 1)[0]
            text = (f"Saved, but {html.escape(slots.display(ref))} needs a {catalogue.provider_name(pid, self.cfg().providers.get(pid))} "
                    f"key. Until then the {slots.TITLES[slot].lower()} is <b>{html.escape(now.name)}</b>.")
        if slot == "planner" and slots.current_preset(self.cfg()) == "local-free":
            text += " Review speech and fallback destinations above."
        return text

    def _use_preset(self) -> None:
        name = self.preset.currentData()
        if name == slots.current_preset(self.cfg()) or name == "Custom":
            return
        self._do(lambda: slots.use_preset(self.cfg(), name),
                 lambda _: f"Saved. {html.escape(slots.line(self.cfg()))}.")

    def _save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Save this mix", "Name for this preset")
        if ok and name.strip():
            self.save_mix(name)

    def save_mix(self, name: str) -> None:
        try:
            slots.save_preset(self.cfg(), name)
        except ValueError as e:
            self.say(str(e), "error")
            return
        self._fill_presets()
        self.say(f"Preset <b>{html.escape(name.strip())}</b> saved.", "ok")

    def _delete_preset(self) -> None:
        slots.delete_preset(self.preset.currentData())
        self._fill_presets()
        self.say("Preset deleted. Your models stay as they are.", "ok")

    def _add_uncensored(self) -> None:
        text = self.add_field.text().strip()
        if not text:
            return
        try:
            ref = catalogue.local_ref(text)
        except ValueError as e:
            self.say(str(e), "error")
            return
        cfg = self.cfg()
        mine = list(dict.fromkeys([*(cfg.picker.get("uncensored") or []), ref]))
        self.add_field.clear()
        self._do(lambda: onboard.save_values("picker", {"uncensored": mine}, cfg.source or None),
                 lambda _: f"Added <b>{html.escape(ref.split(':', 1)[1])}</b>." + (
                     "" if self.cat.get(ref) else f" To use it, first run: ollama pull {html.escape(ref.split(':', 1)[1])}"))

    # ------------------------------------------------------------ one job: order and settings

    def choose_for(self, slot: str) -> None:
        """The picker for one job ('' goes back to the whole list)."""
        if slot == self.slot:
            slot = ""
        was = self.slot
        self.slot, self.speech = slot, slot in ("stt", "tts")
        if slot:
            if not was:
                self._kept_look = self.look
            tab = "decision" if slot == "clicker" else "all"
            chips = frozenset() if self.speech else frozenset({"sees"})
            self.look = View(tab, chips, "", "cost" if self.speech or slot == "clicker" else self._kept_look.sort)
        else:
            self.look = getattr(self, "_kept_look", self.look)
        self._set_controls()
        self.reload()
        self.search.setFocus()

    def _fill_slot(self) -> None:
        clear(self.slot_lay)
        self.slot_box.setVisible(bool(self.slot))
        self.list_title.setText(f"Models for the {slots.TITLES[self.slot].lower()}" if self.slot else "All models")
        self.preset_row.setVisible(not self.slot)
        if not self.slot:
            return
        cfg, slot = self.cfg(), self.slot
        title = slots.TITLES[slot]
        head = QHBoxLayout()
        head.addWidget(label(f"<b>{title}</b>: {slots.WHAT[slot]}"), 1)
        if slot in ("clicker", "tts"):
            head.addWidget(button("Turn off", lambda: self._set_order([])))
        head.addWidget(button("Back to all models", lambda: self.choose_for("")))
        self.slot_lay.addLayout(head)
        refs = slots.chain(cfg, slot)
        now = slots.now(cfg, slot)
        if refs:
            row = QHBoxLayout()
            self.order = QListWidget()
            self.order.setAccessibleName(f"{title}: models in the order they are tried")
            for i, r in enumerate(refs):
                state = " (in use)" if r == now.ref else "" if slots.reachable(cfg, r) else " (no key)"
                self.order.addItem(f"{i + 1}. {slots.display(r)}{state}")
            self.order.setCurrentRow(0)
            fm = QFontMetrics(self.order.font())
            self.order.setFixedHeight(min(4, len(refs)) * (fm.height() + 26) + 16)
            row.addWidget(self.order, 1)
            col = QVBoxLayout()
            for text, step in (("Up", -1), ("Down", 1), ("Remove", 0)):
                b = button(text, lambda step=step: self._reorder(step))
                b.setEnabled(len(refs) > 1 or (step == 0 and slot != "planner"))
                col.addWidget(b)
            col.addStretch(1)
            row.addLayout(col)
            self.slot_lay.addLayout(row)
            self.slot_lay.addWidget(label("Tried from the top. The next one is used when a model fails or has no key.", "dim"))
        else:
            self.slot_lay.addWidget(label(f"Now: {html.escape(now.name)}. Choose a model below.", "dim"))
        self._slot_settings(slot, now)

    def _slot_settings(self, slot: str, now: slots.Slot) -> None:
        cfg = self.cfg()
        have = cfg.slots.get(slot) or {}
        box = QWidget()
        flow = FlowLayout(box, 14)

        def field(text: str, w: QWidget, tip: str = "") -> None:
            holder = QWidget()
            r = QHBoxLayout(holder)
            r.setContentsMargins(0, 0, 0, 0)
            r.addWidget(label(text, "dim", False))
            r.addWidget(w)
            w.setAccessibleName(f"{slots.TITLES[slot]}: {text}")
            w.setToolTip(tip)
            flow.addWidget(holder)

        def combo(options: Any, value: str, save: Callable[[Any], None]) -> QComboBox:
            c = QComboBox()
            for k, n in options:
                c.addItem(n, k)
            if c.findData(value) < 0:
                c.addItem(value, value)
            c.setCurrentIndex(c.findData(value))
            c.activated.connect(lambda _: save(c.currentData()))
            return c

        def keep(key: str, default: Any) -> Callable[[Any], None]:
            return lambda v: self._save_setting(f"slots.{slot}", key, None if v == default else v)

        if slot == "clicker":
            s = QDoubleSpinBox()
            s.setRange(0.0, 1.0)
            s.setSingleStep(0.05)
            s.setValue(float(cfg.planner.get("chooser_confidence", 0.6)))
            s.editingFinished.connect(lambda: self._save_setting("planner", "chooser_confidence", round(s.value(), 2)))
            tip = "Below this, the planner decides the step instead. Higher is safer and slower."
            m = self.cat.get(now.ref)
            if m is not None and m.kind == "chat":
                tip += " A chat model only guesses how sure it is, so this is less exact than with a decision model."
            field("Confidence needed", s, tip)
        if slot in ("planner", "grounder") or (slot == "clicker" and self._is_chat(now.ref)):
            field("Thinking", combo(THINKING, str(have.get("thinking", "off")), keep("thinking", "off")),
                  "Thinking first is slower and costs more. Models that can't stop thinking use their lowest level.")
        if slot in ("clicker", "planner", "grounder"):
            field("OpenRouter host", combo(HOSTS, str(have.get("host", "auto")), keep("host", "auto")),
                  "Which company's servers run the model.")
        if slot == "planner":
            t = QDoubleSpinBox()
            t.setRange(0.0, 2.0)
            t.setSingleStep(0.1)
            t.setValue(float(have.get("temperature", TEMPERATURE)))
            t.editingFinished.connect(lambda: self._save_setting(
                "slots.planner", "temperature", None if abs(t.value() - TEMPERATURE) < 0.005 else round(t.value(), 2)))
            field("Temperature", t, "0 gives the steadiest answers.")
            n = QSpinBox()
            n.setRange(0, 32000)
            n.setSingleStep(256)
            n.setSpecialValueText("Automatic")
            n.setValue(int(have.get("max_tokens", 0)))
            n.editingFinished.connect(lambda: self._save_setting(
                "slots.planner", "max_tokens", max(16, n.value()) if n.value() else None))
            field("Longest reply (tokens)", n, "Longer replies can cost more; the spending limits count this.")
        if slot == "tts" and (m := self.cat.get(now.ref)) is not None and m.voices:
            field("Speaker", combo([(v, v) for v in m.voices], str(have.get("voice") or m.voices[0]), keep("voice", None)),
                  "The voices this model has.")
        if flow.count():
            self.slot_lay.addWidget(box)
        else:
            box.deleteLater()

    def _is_chat(self, ref: str) -> bool:
        m = self.cat.get(ref)
        return m is not None and m.kind == "chat"

    def _save_setting(self, table: str, key: str, value: Any) -> None:
        cfg = self.cfg()
        old = (cfg.planner if table == "planner" else cfg.slots.get(self.slot) or {}).get(key)
        if value == old:
            return
        self._do(lambda: onboard.save_values(table, {key: value}, cfg.source or None), lambda _: "Saved.")

    def _set_order(self, refs: list[str]) -> None:
        self._do(lambda: slots.set_chain(self.cfg(), self.slot, refs), lambda _: self._saved_text(self.slot))

    def _reorder(self, step: int) -> None:
        refs, i = slots.chain(self.cfg(), self.slot), self.order.currentRow()
        if not 0 <= i < len(refs):
            return
        if step == 0:
            del refs[i]
        elif 0 <= i + step < len(refs):
            refs[i], refs[i + step] = refs[i + step], refs[i]
        else:
            return
        self._set_order(refs)
        if refs and hasattr(self, "order"):
            self.order.setCurrentRow(max(0, min(i + step, len(refs) - 1)))

    def _add_fallback(self, ref: str) -> None:
        refs = [r for r in slots.chain(self.cfg(), self.slot) if r != ref]
        if len(refs) >= slots.MAX_CHAIN:
            self.say(f"At most {slots.MAX_CHAIN} models: remove one first.", "error")
            return
        catalogue.teach_config(self.cfg(), [ref], self.cat)
        self._set_order([*refs, ref])

    # ------------------------------------------------------------ background work

    def _bg(self, fn: Callable[[], Any], done: Callable[[Any], None]) -> None:
        def run() -> None:
            try:
                got = fn()
            except Exception as e:  # noqa: BLE001 - show it, never crash the window
                got = e
            try:
                self._later.call.emit(lambda: done(got))
            except RuntimeError:
                pass                             # the window was closed meanwhile
        threading.Thread(target=run, name="jester-models", daemon=True).start()

    def open_list(self) -> None:
        """When the page is first shown: the cache is on screen already; refresh it if it is a day old."""
        if self.cat.stale() or not self.cat.models or catalogue.missing(self.cfg(), self.cat):
            self.refresh()

    def take(self) -> None:
        """One provider's list came by itself (Test, or its window): show it."""
        self.cat = catalogue.cached()
        self.reload()

    def refresh(self, then: Callable[[], None] | None = None) -> None:
        """Load the lists again; then() runs once a list that began after this call is there."""
        if self.refreshing:
            if then is not None:
                self._next.append(then)
            return
        self._then = [then] if then is not None else []
        self.refreshing = True
        self._busy_buttons()
        self._fill_empty()
        self._fill_foot()
        cfg = self.cfg()
        self._bg(lambda: catalogue.refresh(cfg), self._refreshed)

    def _refreshed(self, got: Any) -> None:
        self.refreshing = False
        if isinstance(got, Exception):
            self.say(f"Couldn't refresh the list: {html.escape(redact(str(got)))}", "error")
        else:
            self.cat = got
        self.reload()
        for fn in self._then:
            fn()
        self._then = []
        if self._next:
            waiting, self._next = self._next, []
            self.refresh(lambda: [fn() for fn in waiting])

    def _busy_buttons(self) -> None:
        self.refresh_btn.setEnabled(not self.refreshing)
        self.measure_btn.setEnabled(not self.testing and bool(getattr(self, "picks", []))
                                    and slots.reachable(self.cfg(), "openrouter:x"))

    def measure(self) -> None:
        """One tiny request to each pinned Top pick."""
        self._measure([m for _, m in self.picks][:speedtest.MAX_MODELS])

    def test(self, m: Model) -> None:
        self._measure([m])

    def point(self, m: Model) -> None:
        """Can it be the pixel finder? Your press sends three drawn pictures, twice at most."""
        if self.testing:
            return
        self.testing = True
        self._busy_buttons()
        for b in self.view.findChildren(QPushButton, "test"):
            b.setEnabled(False)
        self.say(f"Asking <b>{html.escape(m.name)}</b> to point at three things…", "info")
        cfg = self.cfg()
        catalogue.teach_config(cfg, [m.ref], self.cat)
        self._bg(lambda: pointing.run(cfg, m.ref), lambda got: self._pointed(got, m))

    def _pointed(self, got: Any, m: Model) -> None:
        self.testing = False
        name = f"<b>{html.escape(m.name)}</b>"
        if isinstance(got, Exception):
            self.say(f"The test failed: {html.escape(redact(str(got)))}", "error")
        else:
            text = f"{name} hit {got.hits} of 3 spots. You can use it as the pixel finder now." if got.coords else f"{name}: {html.escape(got.why)}"
            self.say(text + (f" Cost: ${got.cost_usd:.5f}." if got.cost_usd else ""), "ok" if got.coords else "warn")
        self.reload()

    def _measure(self, models: list[Model]) -> None:
        if self.testing or not models:
            return
        self.testing = True
        self._busy_buttons()
        for b in self.view.findChildren(QPushButton, "test"):
            b.setEnabled(False)
        self.say(f"Testing {len(models)} model{'s' if len(models) != 1 else ''} with one tiny request each…", "info")
        cfg = self.cfg()
        catalogue.teach_config(cfg, [m.ref for m in models], self.cat)
        self._bg(lambda: speedtest.run(cfg, [m.ref for m in models]), lambda got: self._tested(got, models))

    def _tested(self, got: Any, models: list[Model]) -> None:
        self.testing = False
        if isinstance(got, Exception):
            self.say(f"The speed test failed: {html.escape(redact(str(got)))}", "error")
        else:
            self.measured = speedtest.saved()
            names = {m.ref: m.name for m in models}
            ok = [r for r in got if r.seconds is not None]
            spent = sum(r.cost_usd or 0 for r in got)
            if len(got) == 1:
                r = got[0]
                text = (f"<b>{html.escape(names[r.ref])}</b> answered in {r.seconds:.2f} s"
                        + (f" from {html.escape(r.host)}" if r.host else "") if ok else
                        f"<b>{html.escape(names[r.ref])}</b> didn't answer: {html.escape(r.error)}")
                text += f", {r.reasoning_tokens} thinking tokens." if ok and r.reasoning_tokens else "."
            elif ok:
                best = min(ok, key=lambda r: r.seconds)
                text = f"Fastest on your connection: <b>{html.escape(names[best.ref])}</b> ({best.seconds:.2f} s)."
                if len(ok) < len(got):
                    text += f" {len(got) - len(ok)} didn't answer."
            else:
                text = f"No model answered: {html.escape(got[0].error)}"
            self.say(text + (f" Cost: ${spent:.5f}." if spent else ""), "ok" if ok else "warn")
        self.reload()
