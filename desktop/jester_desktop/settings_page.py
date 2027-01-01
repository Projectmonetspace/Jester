"""Settings → Behaviour, Appearance, Shortcuts, Privacy, Safety, Advanced, and the lower half of Voice.

The rows are built from spec/settings.json: a name, one line about it, the control, and a way back to the default. What
you change waits in the bar at the bottom until you press Save, which writes all of it or, if one value is wrong, nothing.
"""
from __future__ import annotations

import copy
import html
import sys
from collections.abc import Callable
from typing import Any

from jester_core import config as jconfig
from jester_core import prompts, settings
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from . import look
from .commandbar import hotkey_label
from .hud import theme as t
from .widgets import FlowLayout, button, label

SIDE_BY_SIDE = 620      # narrower than this, a control goes under its name


def plain(text: str, name: str) -> QLabel:
    w = label("", name)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setText(text)
    return w


class Edits(QObject):
    """What you changed and haven't saved, for all pages together."""

    changed = Signal()

    def __init__(self, get_cfg: Callable[[], jconfig.Config]) -> None:
        super().__init__()
        self.get_cfg = get_cfg
        self.pending: dict[str, Any] = {}
        self.rows: dict[str, Row] = {}

    def value(self, key: str) -> Any:
        return self.pending[key] if key in self.pending else settings.value(self.get_cfg(), key)

    def set(self, key: str, v: Any) -> None:
        try:
            same = settings.check(key, v) == settings.value(self.get_cfg(), key)
        except settings.SettingError:
            same = False
        if same:
            self.pending.pop(key, None)
        else:
            self.pending[key] = v
        if key in self.rows:
            self.rows[key].mark()
        self.changed.emit()

    def discard(self) -> None:
        keys, self.pending = list(self.pending), {}
        for k in keys:
            if k in self.rows:
                self.rows[k].show_value()
        self.changed.emit()

    def reload(self) -> None:
        """The config was read again: show it, and keep what you haven't saved."""
        for k, row in self.rows.items():
            if k not in self.pending:
                row.show_value()


# ---------------------------------------------------------------- controls

class Switch(QAbstractButton):
    """On or off, with the word beside it."""

    def __init__(self, name: str, on: str = "On", off: str = "Off") -> None:
        super().__init__()
        self.words = (off, on)
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(lambda _on: self.updateGeometry())

    def _word_w(self) -> int:
        self.setFont(look.font(look.sized(14)))
        return max(self.fontMetrics().horizontalAdvance(w) for w in self.words)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._word_w() + 12 + 42, max(t.TARGET, look.sized(24)))

    minimumSizeHint = sizeHint

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        r = QRectF(self.width() - 41, self.height() / 2 - 12, 40, 24)
        p.setFont(look.font(look.sized(14)))
        p.setPen(QColor(t.TEXT if self.isEnabled() else t.MUTED))
        p.drawText(QRectF(0, 0, r.left() - 12, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   self.words[on])
        p.setPen(QPen(QColor(t.WHITE if on else t.MUTED), 1))
        p.setBrush(QColor(t.WHITE if on else t.SURFACE))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.BG if on else t.NAV))
        p.drawEllipse(QRectF(r.right() - 20 if on else r.left() + 4, r.top() + 4, 16, 16))
        p.end()


class Stepper(QFrame):
    """A number: type it, or take a step with − and +."""

    edited = Signal(str)

    def __init__(self, s: dict[str, Any]) -> None:
        super().__init__()
        self.s, self.k = s, s.get("scale", 1)
        self.setObjectName("stepper")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.box = QLineEdit()
        self.box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.box.setAccessibleName(s["label"])
        self.box.setAccessibleDescription(s.get("unit", ""))
        self.box.setMinimumWidth(look.sized(76))
        self.box.setMaximumWidth(look.sized(110))
        self.box.textEdited.connect(self.edited.emit)
        self.box.editingFinished.connect(self._tidy)
        self.less, self.more = QPushButton(), QPushButton()
        for b, icon, way, word in ((self.less, "minus", -1, "Less"), (self.more, "plus", 1, "More")):
            b.setObjectName("step")
            look.put_icon(b, icon, t.NAV)
            b.setAutoDefault(False)
            b.setAutoRepeat(True)
            b.setAccessibleName(f"{word}: {s['label']}")
            b.setToolTip(word)
            b.clicked.connect(lambda _=False, w=way: self._step(w))
        for w in (self.less, self.box, self.more):
            lay.addWidget(w)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def text(self, v: Any) -> str:
        x = f"{float(v) / self.k:g}"
        u = self.s.get("unit", "")
        return f"${x}" if u == "$" else f"{x}%" if u == "%" else f"{x} {u}".strip()

    def raw(self) -> str:
        """What is in the box, in the unit it is kept in, without the unit's letters."""
        text = self.box.text().strip()
        u = self.s.get("unit", "")
        for part in (u, "$"):
            if part:
                text = text.replace(part, "")
        text = text.strip().replace(",", ".")
        try:
            return f"{float(text) * self.k:g}" if self.k != 1 else text
        except ValueError:
            return text

    def put(self, v: Any) -> None:
        self.box.setText(self.text(v) if isinstance(v, (int, float)) else str(v))

    def _step(self, way: int) -> None:
        s = self.s
        try:
            x = float(self.raw())
        except ValueError:
            x = float(s["default"])
        step = float(s.get("step", 1))
        n = round(x / step + way * 1e-6)              # the next multiple of the step in that direction
        x = (n + way if abs(n * step - x) < 1e-6 else (int(x // step) + (1 if way > 0 else 0))) * step
        self.put(min(s["max"], max(s["min"], round(x, 6))))
        self.edited.emit(self.box.text())

    def _tidy(self) -> None:
        try:
            self.put(settings.check(self.s["key"], self.raw()))
        except settings.SettingError:
            pass                                      # stays as you typed it; Save says what is wrong


class Combo(QComboBox):
    """The mouse wheel scrolls the page, not the choice."""

    def wheelEvent(self, e: Any) -> None:  # noqa: N802
        e.ignore()


class Segments(QWidget):
    """A few choices side by side: the chosen one brighter, with a white border and a tick."""

    picked = Signal(object)

    def __init__(self, options: list[list[Any]], name: str, many: bool = False) -> None:
        super().__init__()
        self.many, self.value = many, [] if many else None
        lay = FlowLayout(self, 8)
        self.chips: dict[Any, QPushButton] = {}
        for v, text in options:
            b = QPushButton(text)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setAccessibleName(f"{name}: {text}")
            b.clicked.connect(lambda _=False, x=v: self._click(x))
            self.chips[v] = b
            lay.addWidget(b)

    def put(self, v: Any) -> None:
        self.value = list(v) if self.many else v
        for x, b in self.chips.items():
            on = x in self.value if self.many else x == v
            b.setChecked(on)
            look.put_icon(b, "check" if on else "", t.TEXT)

    def _click(self, x: Any) -> None:
        if self.many:
            self.put([v for v in self.chips if (v in self.value) != (v == x)])
        else:
            self.put(x)
        self.picked.emit(self.value)


_KEY_NAMES = {Qt.Key.Key_Space: "<space>", Qt.Key.Key_Tab: "<tab>", Qt.Key.Key_Return: "<enter>", Qt.Key.Key_Enter: "<enter>",
              Qt.Key.Key_Backspace: "<backspace>", Qt.Key.Key_Delete: "<delete>", Qt.Key.Key_Insert: "<insert>",
              Qt.Key.Key_Home: "<home>", Qt.Key.Key_End: "<end>", Qt.Key.Key_PageUp: "<page_up>",
              Qt.Key.Key_PageDown: "<page_down>", Qt.Key.Key_Up: "<up>", Qt.Key.Key_Down: "<down>", Qt.Key.Key_Left: "<left>",
              Qt.Key.Key_Right: "<right>", Qt.Key.Key_Pause: "<pause>", Qt.Key.Key_ScrollLock: "<scroll_lock>"}


def keys_of(e: QKeyEvent) -> str:
    """A key press as config.toml writes it ("<ctrl>+<alt>+j"); "" while only Ctrl, Alt or Shift is down."""
    k, mods = e.key(), e.modifiers()
    M = Qt.KeyboardModifier
    ctrl, meta = (M.MetaModifier, M.ControlModifier) if sys.platform == "darwin" else (M.ControlModifier, M.MetaModifier)
    if Qt.Key.Key_F1 <= k <= Qt.Key.Key_F24:
        name = f"<f{k - Qt.Key.Key_F1 + 1}>"
    elif k in _KEY_NAMES:
        name = _KEY_NAMES[Qt.Key(k)]
    elif 0x21 <= k <= 0x7E:
        name = chr(k).lower()
    else:
        return ""
    parts = [n for m, n in ((ctrl, "<ctrl>"), (M.AltModifier, "<alt>"), (M.ShiftModifier, "<shift>"), (meta, "<cmd>")) if mods & m]
    return "+".join([*parts, name])


class KeysButton(QPushButton):
    """A shortcut: press it, then the keys."""

    picked = Signal(str)

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name, self.keys, self.waiting = name, "", False
        self.setObjectName("keys")
        self.setAutoDefault(False)
        self.setMinimumWidth(look.sized(190))
        self.clicked.connect(lambda: self._wait(True))

    def put(self, keys: str) -> None:
        self.keys = keys
        self._wait(False)

    def _wait(self, on: bool) -> None:
        self.waiting = on
        self.setText("Press the keys…" if on else hotkey_label(self.keys) if self.keys else "None")
        self.setAccessibleName(f"{self.name}: {self.text()}")

    def event(self, e: Any) -> bool:
        if self.waiting and e.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            if e.type() == QEvent.Type.ShortcutOverride:
                e.accept()
                return True
            if e.key() == Qt.Key.Key_Escape:
                self._wait(False)                     # Esc is the emergency stop's: here it means never mind
                return True
            if got := keys_of(e):
                self.put(got)
                self.picked.emit(got)
            return True
        return super().event(e)

    def focusOutEvent(self, e: Any) -> None:  # noqa: N802
        super().focusOutEvent(e)
        if self.waiting:
            self._wait(False)


# ---------------------------------------------------------------- one setting

def choices(s: dict[str, Any], now: Any) -> list[tuple[Any, str]]:
    """The options, with this computer's own microphones, speakers, voices or screens."""
    out = [(v, n) for v, n in s["options"]]
    what = s.get("dynamic")
    if what in ("microphones", "speakers"):
        from .ptt import devices
        out += [(d, d) for d in devices("input" if what == "microphones" else "output")]
    elif what == "voices":
        from .speak import voices
        out += [(v, v) for v in voices()]
    elif what == "monitors":
        from PySide6.QtGui import QGuiApplication
        out = [out[0]] + [(i + 1, f"Screen {i + 1}") for i in range(len(QGuiApplication.screens()))]
    if all(v != now for v, _ in out):
        from jester_core import catalogue
        out.append((now, f"Only {catalogue.provider_name(now, None)}" if what == "provider" else f"{now} (not connected)" if what in ("microphones", "speakers") else str(now)))
    return out


class Row(QFrame):
    """One setting: its name and one line about it, the control, and a button back to the default."""

    WIDE = ("multiline", "lines", "prompt", "multi", "map")

    def __init__(self, s: dict[str, Any], edits: Edits) -> None:
        super().__init__()
        self.s, self.edits, self.key = s, edits, s["key"]
        self.setObjectName("row")
        self._quiet = False
        self._side: bool | None = None
        self.name = QLabel()                          # with "Changed" behind it: words, not only a colour
        self.name.setObjectName("name")
        self.name.setWordWrap(True)
        self.name.setTextFormat(Qt.TextFormat.RichText)
        self.sign = ""
        self.help = plain(s["help"], "dim")
        if not s["help"]:                             # never setVisible(True) here: without a parent it is a window of its own
            self.help.hide()
        self.wrong = plain("", "error")
        self.wrong.hide()
        self.back = QPushButton()
        self.back.setObjectName("back")
        look.put_icon(self.back, "rotate-ccw", t.NAV)
        self.back.setAutoDefault(False)
        self.back.setToolTip("Back to the default")
        self.back.setAccessibleName(f"{s['label']}: back to the default")
        self.back.clicked.connect(self.reset)
        policy = self.back.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.back.setSizePolicy(policy)
        self.words = QVBoxLayout()
        self.words.setSpacing(2)
        self.words.addWidget(self.name)
        self.words.addWidget(self.help)
        self.words.addWidget(self.wrong)
        self.control = self._make()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 14, 0, 14)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(0, 1)
        self._place(True)
        edits.rows[self.key] = self
        self.show_value()

    # ---- the control

    def _make(self) -> QWidget:
        s, name = self.s, self.s["label"]
        kind = s["type"]
        if kind == "bool":
            w: QWidget = Switch(name)
            w.toggled.connect(self._changed)
        elif kind in ("int", "number"):
            w = QWidget()
            lay = QHBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(16)
            self.number = Stepper(s)
            self.number.edited.connect(lambda _t: self._changed(self.number.raw()))
            self.free = Switch(f"{name}: no limit", "No limit", "No limit") if s.get("no_limit") else None
            if self.free is not None:
                self.free.toggled.connect(self._no_limit)
                lay.addWidget(self.free)
            lay.addWidget(self.number)
        elif kind == "choice":
            w = Combo()
            w.setAccessibleName(name)
            w.setMinimumWidth(look.sized(220))
            w.setMaximumWidth(look.sized(320))
            w.activated.connect(lambda _i: self._changed(w.currentData()))
        elif kind in ("multiline", "lines", "prompt"):
            w = QPlainTextEdit()
            w.setAccessibleName(name)
            w.setTabChangesFocus(True)
            w.setFixedHeight(look.sized(220 if kind == "prompt" and self.key.endswith("planner") else 96))
            w.textChanged.connect(lambda: self._changed(w.toPlainText()))
            if kind == "prompt":
                w.setPlaceholderText("Jester's own prompt is used")
                box = QWidget()
                lay2 = QVBoxLayout(box)
                lay2.setContentsMargins(0, 0, 0, 0)
                lay2.setSpacing(8)
                lay2.addWidget(w)
                if self.key == "prompts.planner":
                    lay2.addWidget(button("Start from Jester's own text", lambda: w.setPlainText(prompts.planner_text())), 0,
                                   Qt.AlignmentFlag.AlignLeft)
                self.text = w
                return box
            self.text = w
        elif kind == "multi":
            w = Segments(s["options"], name, many=True)
            w.picked.connect(self._changed)
        elif kind == "map":
            w = QWidget()
            grid = QVBoxLayout(w)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(6)
            self.parts: dict[str, Segments] = {}
            for v, text in s["options"]:
                line = QHBoxLayout()
                seg = Segments(s["values"], f"{name}, {text}")
                seg.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
                seg.setMinimumWidth(look.sized(158))
                seg.picked.connect(lambda x, k=v: self._changed({**settings.find(self.key)["default"], **self.edits.value(self.key), k: x}))
                line.addWidget(QLabel(text))
                line.addStretch(1)
                line.addWidget(seg)
                grid.addLayout(line)
                self.parts[v] = seg
        elif kind == "hotkey":
            w = KeysButton(name)
            w.picked.connect(self._changed)
            if not s.get("required"):
                box = QWidget()
                lay3 = QHBoxLayout(box)
                lay3.setContentsMargins(0, 0, 0, 0)
                lay3.setSpacing(8)
                self.none = button("None", lambda: (w.put(""), self._changed("")), "link")
                self.none.setAccessibleName(f"{name}: no shortcut")
                lay3.addWidget(self.none)
                lay3.addWidget(w)
                self.keys = w
                return box
            self.keys = w
        else:
            w = QLineEdit()
            w.setAccessibleName(name)
            w.setMinimumWidth(look.sized(110 if kind == "time" else 220))
            w.setMaximumWidth(look.sized(110 if kind == "time" else 320))
            if kind == "list":
                w.setPlaceholderText("Add your own, with commas" if self.s["page"] != "safety" else "For example Publish, Transfer")
            w.textEdited.connect(self._changed)
            if kind == "folder":
                box = QWidget()
                lay4 = QHBoxLayout(box)
                lay4.setContentsMargins(0, 0, 0, 0)
                lay4.addWidget(w)
                lay4.addWidget(button("Choose…", self._folder))
                self.line = w
                return box
            self.line = w
        return w

    def _folder(self) -> None:
        got = QFileDialog.getExistingDirectory(self, self.s["label"], self.line.text())
        if got:
            self.line.setText(got)
            self._changed(got)

    def _no_limit(self, on: bool) -> None:
        self.number.setEnabled(not on)
        if not self._quiet:
            self.edits.set(self.key, None if on else self.number.raw())

    def _changed(self, v: Any) -> None:
        if not self._quiet:
            self.edits.set(self.key, v)

    def reset(self) -> None:
        self.edits.set(self.key, copy.deepcopy(self.s["default"]))
        self.show_value()

    # ---- what it shows

    def show_value(self) -> None:
        v, kind = self.edits.value(self.key), self.s["type"]
        self._quiet = True
        try:
            if kind == "bool":
                self.control.setChecked(bool(v))
            elif kind in ("int", "number"):
                if self.free is not None:
                    self.free.setChecked(v is None)
                self.number.setEnabled(v is not None)
                self.number.put(self.s["default"] if v is None else v)
            elif kind == "choice":
                self.control.clear()
                for x, text in choices(self.s, v):
                    self.control.addItem(text, x)
                self.control.setCurrentIndex(max(0, next((i for i in range(self.control.count()) if self.control.itemData(i) == v), 0)))
            elif kind in ("multiline", "lines", "prompt"):
                self.text.setPlainText("\n".join(v) if isinstance(v, list) else str(v))
            elif kind == "multi":
                self.control.put(v)
            elif kind == "map":
                for k, seg in self.parts.items():
                    seg.put(v[k])
            elif kind == "hotkey":
                self.keys.put(str(v))
            else:
                self.line.setText(", ".join(v) if isinstance(v, list) else str(v))
        finally:
            self._quiet = False
        self.mark()

    def mark(self) -> None:
        v = self.edits.value(self.key)
        try:
            v = settings.check(self.key, v)
            self.problem("")
        except settings.SettingError:
            pass
        other = v != self.s["default"]
        self.back.setVisible(other)
        self.sign = "Not saved" if self.key in self.edits.pending else "Changed" if other else ""
        self.name.setText(html.escape(self.s["label"]) + (
            f' &nbsp;<span style="color:{t.SUPPORT}; font-size:{look.sized(13)}px; font-weight:400"><span style="color:{t.WHITE}">●</span>'
            f'&nbsp; {self.sign}</span>' if self.sign else ""))

    def problem(self, text: str) -> None:
        self.wrong.setText(text)
        self.wrong.setVisible(bool(text))

    # ---- wide or narrow

    def resizeEvent(self, e: Any) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._place(self.width() >= SIDE_BY_SIDE * max(1.0, look.sized(100) / 100))

    def _place(self, side: bool) -> None:
        if side == self._side:
            return
        self._side = side
        if self.grid.count():
            self.grid.removeItem(self.words)
            self.grid.removeWidget(self.control)
            self.grid.removeWidget(self.back)
        wide = self.s["type"] in self.WIDE
        mid = Qt.AlignmentFlag.AlignVCenter
        if wide:
            self.grid.addLayout(self.words, 0, 0)
            self.grid.addWidget(self.back, 0, 1, mid)
            self.grid.addWidget(self.control, 1, 0, 1, 2)
        elif side:
            self.grid.addLayout(self.words, 0, 0, mid)
            self.grid.addWidget(self.control, 0, 1, Qt.AlignmentFlag.AlignRight | mid)
            self.grid.addWidget(self.back, 0, 2, mid)
        else:
            self.grid.addLayout(self.words, 0, 0, 1, 2)
            self.grid.addWidget(self.control, 1, 0, Qt.AlignmentFlag.AlignLeft)
            self.grid.addWidget(self.back, 1, 1, Qt.AlignmentFlag.AlignRight)


# ---------------------------------------------------------------- a page

def locked_card(rules: list[dict[str, str]]) -> QFrame:
    """The safety rules nobody can switch off: shown with a lock, without a control."""
    box = QFrame()
    box.setObjectName("card")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(20, 6, 20, 6)
    lay.setSpacing(0)
    for i, rule in enumerate(rules):
        row = QFrame()
        row.setObjectName("row" if i < len(rules) - 1 else "")
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 12, 0, 12)
        h.setSpacing(16)
        sign = QLabel()
        sign.setPixmap(look.pixmap("lock", 18, t.NAV, 3.0))
        sign.setAccessibleName("Always on")
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(plain(rule["label"], "name"))
        words.addWidget(plain(rule["help"], "dim"))
        h.addWidget(sign, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addLayout(words, 1)
        lay.addWidget(row)
    return box


class SettingsPane(QWidget):
    """One page. `head` False: only the rows, under something else (the Voice page)."""

    def __init__(self, page: str, edits: Edits, head: bool = True, above: list[QWidget] | None = None,
                 below: list[QWidget] | None = None) -> None:
        super().__init__()
        self.setObjectName("pane")
        self.page, self.edits = page, edits
        info = next(p for p in settings.pages() if p["id"] == page)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4 if head else 24, 16, 28)
        lay.setSpacing(0)
        if head:
            lay.addWidget(plain(info["title"], "big"))
            lay.addSpacing(4)
            lay.addWidget(plain(info["line"], "dim"))
        for w in above or []:
            lay.addSpacing(24)
            lay.addWidget(w)
        mine = [s for s in settings.all_settings() if s["page"] == page]
        self.rows: list[Row] = []
        self._groups(lay, [s for s in mine if not s.get("advanced")])
        self.more: QWidget | None = None
        adv = [s for s in mine if s.get("advanced")]
        if adv:
            self.toggle = button("Show advanced settings", self._show_more, "link")
            look.put_icon(self.toggle, "chevron-down", t.NAV)
            lay.addSpacing(12)
            lay.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
            self.more = QWidget()
            self.more.setObjectName("pane")
            inner = QVBoxLayout(self.more)
            inner.setContentsMargins(0, 0, 0, 0)
            inner.setSpacing(0)
            self._groups(inner, adv)
            self.more.hide()
            lay.addWidget(self.more)
        for w in below or []:
            lay.addSpacing(28)
            lay.addWidget(w)
        lay.addStretch(1)

    def _groups(self, lay: QVBoxLayout, items: list[dict[str, Any]]) -> None:
        for g in dict.fromkeys(s["group"] for s in items):
            lay.addSpacing(28 if g else 16)
            if g:
                lay.addWidget(label(g, "title"))
            for s in (s for s in items if s["group"] == g):
                row = Row(s, self.edits)
                self.rows.append(row)
                lay.addWidget(row)

    def _show_more(self) -> None:
        on = self.more.isHidden()
        self.more.setVisible(on)
        self.toggle.setText("Hide advanced settings" if on else "Show advanced settings")
        look.put_icon(self.toggle, "chevron-up" if on else "chevron-down", t.NAV)

    def row(self, key: str) -> Row:
        """The row, unfolded if it was among the advanced ones."""
        r = self.edits.rows[key]
        if self.more is not None and self.more.isAncestorOf(r) and self.more.isHidden():
            self._show_more()
        return r


# ---------------------------------------------------------------- Privacy: where things go, and removing them

def where_it_goes(cfg: jconfig.Config) -> list[tuple[str, str]]:
    """(what, to whom), from the models in force."""
    from jester_core import catalogue, slots
    from jester_core.voice import clouds

    def to(slot: str) -> str:
        ref = slots.now(cfg, slot).ref
        if not ref:
            return ""
        pid = ref.split(":", 1)[0]
        return "stays on this computer" if pid in ("local", "system") or jconfig.here(cfg.providers.get(pid)) else \
            catalogue.provider_name(pid, cfg.providers.get(pid))

    look_at = {"never": "never sent", "always": "with every step", "on_change": "when the screen changed"}.get(
        str(cfg.observation.get("send_image")), "only when the words aren't enough")
    models = list(dict.fromkeys(filter(None, (to("planner"), to("clicker"), to("grounder")))))
    who = " and ".join(models) or "nobody: no model is chosen"
    heard = clouds(cfg)
    hands = bool((cfg.voice or {}).get("hands_free"))
    word = str((cfg.voice or {}).get("wake_word") or "jester").capitalize()
    speech = " or ".join(heard) if heard else "stays on this computer"
    if heard and hands:
        speech += f", after this computer heard “{word}”"
    out = [("Your task, and the words on your screen", who), ("Screenshots", who if look_at == "never sent" else f"{who}, {look_at}"),
           ("What you say", speech)]
    if look_at == "never sent":
        out[1] = ("Screenshots", "never sent")
    from jester_core import vault

    here = "encrypted, with a key in this computer's keychain" if vault.is_on() else \
        "not encrypted, as you chose" if not cfg.log.get("encrypt", True) else f"not encrypted. {vault.problem()}".strip()
    out.append(("What stays on this computer", here))
    if cfg.roles.get("tts"):
        out.insert(3, ("Replies read aloud", to("tts") or "the system's voice"))
    from jester_core import one

    def names(slots_: tuple[str, ...]) -> list[str]:
        ids = [r.split(":", 1)[0] for s in slots_ for r in slots.chain(cfg, s) if slots.reachable(cfg, r)]
        return [p for p in dict.fromkeys(ids) if p not in ("local", "system") and not jconfig.here(cfg.providers.get(p))]
    asked = names(("planner", "clicker", "grounder"))
    first = {slots.now(cfg, s).ref.split(":", 1)[0] for s in ("planner", "clicker", "grounder")}
    others = " or ".join(catalogue.provider_name(p, cfg.providers.get(p)) for p in asked if p not in first)
    rule = cfg.safety.get("other_company", "ask")
    out.insert(len(out) - 1, ("If that company can't answer",
               f"nobody else: you chose {catalogue.provider_name(only, cfg.providers.get(only))} for everything" if (only := one.active(cfg)) else
               "nobody else" if not others or rule == "never" else f"{others}, without asking, as you chose" if rule == "always" else f"{others}, only after you say yes"))
    paid = dict.fromkeys(one.charges(cfg, p) for p in [*asked, *names(("stt", "tts"))])
    out.insert(len(out) - 1, ("What it may cost", " ".join(paid) or "Nothing."))
    out.insert(len(out) - 1, ("Websites you or Jester open", "they get your connection's address, as with any browser. Connected programs get what you allow them under Tools, External agents"))
    return out


class SureButton(QPushButton):
    """Removes something, but only on the second click."""

    def __init__(self, text: str, fn: Callable[[], str], say: Callable[[str, str], None]) -> None:
        super().__init__(text)
        self.words, self.fn, self.say, self.asked = text, fn, say, False
        self.setAutoDefault(False)
        look.put_icon(self, "trash-2", t.NAV)
        self.clicked.connect(self._go)

    def _go(self) -> None:
        if not self.asked:
            self.asked = True
            self.setText("Click again to remove")
            return
        self._calm()
        self.say(self.fn(), "ok")

    def _calm(self) -> None:
        self.asked = False
        self.setText(self.words)

    def focusOutEvent(self, e: Any) -> None:  # noqa: N802
        super().focusOutEvent(e)
        self._calm()


class PrivacyTop(QFrame):
    """Who gets what, as things are set now."""

    def __init__(self, get_cfg: Callable[[], jconfig.Config]) -> None:
        super().__init__()
        self.setObjectName("card")
        self.get_cfg = get_cfg
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(20, 16, 20, 16)
        self.grid.setHorizontalSpacing(24)
        self.grid.setColumnMinimumWidth(0, look.sized(300))
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(1, 1)
        self.lines: list[tuple[QLabel, QLabel]] = []
        self.reload()

    def reload(self) -> None:
        for a, b in self.lines:
            a.deleteLater()
            b.deleteLater()
        self.lines = []
        for i, (what, who) in enumerate(where_it_goes(self.get_cfg())):
            a, b = plain(what, "name"), plain(who, "dim")
            self.grid.addWidget(a, i, 0)
            self.grid.addWidget(b, i, 1)
            self.lines.append((a, b))


def remove_box(get_cfg: Callable[[], jconfig.Config], say: Callable[[str, str], None], forget_history: Callable[[], None]) -> QWidget:
    """Remove what Jester keeps on this computer."""
    from jester_core import log
    from jester_core.history import History
    from jester_core.memory import Memory

    def logs() -> str:
        n = log.prune((get_cfg().log or {}).get("dir") or None, keep_days=60 / 86400)     # not the task that runs now
        return f"{n} {'log' if n == 1 else 'logs'} removed."

    def facts() -> str:
        n = Memory().clear()
        return f"Jester forgot {n} {'thing' if n == 1 else 'things'}."

    def history() -> str:
        forget_history()
        return "The command bar's list is empty now."

    def said() -> str:
        return "What you asked and the answers are deleted, here and on a paired phone." if History(0).clear() else "Couldn't delete it."

    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(label("Remove", "title"))
    lay.addWidget(label("From this computer, for good. Your settings and keys stay", "dim"))
    lay.addSpacing(8)
    row = QWidget()
    flow = FlowLayout(row, 8)
    for text, fn in (("Tasks in the command bar", history), ("History and answers", said), ("Logs", logs), ("Everything it remembers", facts)):
        flow.addWidget(SureButton(text, fn, say))
    lay.addWidget(row)
    return box


# ---------------------------------------------------------------- Advanced: take your settings along

def share_box(get_cfg: Callable[[], jconfig.Config], edits: Edits, saved: Callable[[Any], None],
              say: Callable[[str, str], None]) -> QWidget:
    import json
    from pathlib import Path

    box = QWidget()

    def export() -> None:
        path, _ = QFileDialog.getSaveFileName(box, "Export settings", "jester-settings.json", "Settings (*.json)")
        if path:
            Path(path).write_text(json.dumps(settings.export(get_cfg()), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            say("Your settings are in that file. Keys, folders and devices are not.", "ok")

    def import_() -> None:
        path, _ = QFileDialog.getOpenFileName(box, "Import settings", "", "Settings (*.json)")
        if path:
            take(Path(path).read_text(encoding="utf-8", errors="replace"))

    def take(text: str) -> None:
        """Into the rows, not into the config: you see what changes, and Save is still yours."""
        try:
            good, left = settings.read_export(text)
        except settings.SettingError as e:
            say(html.escape(str(e)), "error")
            return
        for k, v in good.items():
            edits.set(k, v)
            if k in edits.rows:
                edits.rows[k].show_value()
        n = len(edits.pending)
        say((f"{n} {'setting is' if n == 1 else 'settings are'} different. Look through the pages, then press Save." if n else
             "Nothing in that file is different.") + (f" Left out: {html.escape('; '.join(left)[:300])}" if left else ""), "warn" if left else "ok")

    def reset() -> str:
        saved(settings.reset(get_cfg(), [s["key"] for s in settings.all_settings() if not s.get("external")]))
        edits.discard()
        return "All settings on these pages are back to the defaults. Models, keys and hands-free stay as they were."

    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(label("All settings", "title"))
    lay.addWidget(label("Take them to another computer, or start over. A file never holds keys", "dim"))
    lay.addSpacing(8)
    row = QWidget()
    flow = FlowLayout(row, 8)
    for text, icon, fn in (("Export…", "upload", export), ("Import…", "download", import_)):
        b = button(text, fn)
        look.put_icon(b, icon, t.NAV)
        flow.addWidget(b)
    back = SureButton("Reset all settings", reset, say)
    look.put_icon(back, "rotate-ccw", t.NAV)
    flow.addWidget(back)
    lay.addWidget(row)
    box.take = take  # type: ignore[attr-defined]     # tests skip the file window
    return box
