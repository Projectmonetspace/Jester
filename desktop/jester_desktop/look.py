"""How Jester's windows look: the bundled font and icons, one style sheet, and the ring around what has the keyboard.

Everything here is made from the tokens in hud/theme.py.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPen, QPixmap, QRegion
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from .hud import theme as t

ASSETS = Path(__file__).resolve().parent / "assets"
_loaded: list[int] = []


def load_font() -> bool:
    """Make Manrope available to Qt. Safe to call often; False when it couldn't be read (the system font is used then)."""
    if not _loaded:
        _loaded.extend(QFontDatabase.addApplicationFont(str(ASSETS / f"Manrope-{w}.ttf"))
                       for w in ("Regular", "Medium", "SemiBold"))
    return min(_loaded) >= 0


def font(px: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    load_font()
    f = QFont()
    f.setFamilies(t.FONT_FAMILIES)
    f.setPixelSize(max(1, round(px)))
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


# ---------------------------------------------------------------- icons

@lru_cache(maxsize=None)
def _svg(name: str, color: str, filled: bool) -> QSvgRenderer:
    text = (ASSETS / "icons" / f"{name}.svg").read_text(encoding="utf-8").replace("currentColor", color)
    text = re.sub(r'stroke-width="2"', 'stroke-width="1.6"', text, count=1)
    if filled:
        text = text.replace('fill="none"', f'fill="{color}"', 1)
    return QSvgRenderer(QByteArray(text.encode()))


def draw_icon(p: QPainter, name: str, box: QRectF, color: str = t.NAV, filled: bool = False) -> None:
    _svg(name, color, filled).render(p, box)


def pixmap(name: str, size: int = 18, color: str = t.NAV, scale: float = 2.0) -> QPixmap:
    pm = QPixmap(round(size * scale), round(size * scale))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_icon(p, name, QRectF(0, 0, size, size), color)
    p.end()
    return pm


def icon(name: str, size: int = 18, color: str = t.TEXT) -> QIcon:
    return QIcon(pixmap(name, size, color, 3.0))


def put_icon(button: Any, name: str, color: str = t.TEXT, size: int = 16) -> None:
    """An icon before a button's words ('' takes it away). The gap is in the picture: style sheets can't set it."""
    if not name:
        button.setIcon(QIcon())
        return
    gap = 6
    pm = QPixmap((size + gap) * 3, size * 3)
    pm.setDevicePixelRatio(3)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    draw_icon(p, name, QRectF(0, 0, size, size), color)
    p.end()
    button.setIcon(QIcon(pm))
    button.setIconSize(QSize(size + gap, size))


def draw_balls(p: QPainter, box: QRectF, colors: tuple[str, str, str] = t.BALLS) -> None:
    """Jester's own mark: three balls in the air."""
    k = box.width() / 24
    p.setPen(Qt.PenStyle.NoPen)
    for (x, y), c in zip(t.BALL_AT, colors, strict=True):
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(box.x() + x * k, box.y() + y * k), t.BALL_R * k, t.BALL_R * k)


def balls_pixmap(size: int = 24, scale: float = 3.0, colors: tuple[str, str, str] = t.BALLS) -> QPixmap:
    pm = QPixmap(round(size * scale), round(size * scale))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_balls(p, QRectF(0, 0, size, size), colors)
    p.end()
    return pm


def app_icon() -> QIcon:
    """The windows' and the task bar's icon: the balls on their dark tile, which shows on light and dark bars alike."""
    ic = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(*t.BORDER), max(1.0, size / 64)))
        p.setBrush(QColor(t.BG))
        r = size * 0.225
        p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), r, r)
        g = size * (0.62 if size > 24 else 0.76)
        draw_balls(p, QRectF((size - g) / 2, (size - g) / 2 + size * 0.01, g, g))
        p.end()
        ic.addPixmap(pm)
    return ic


def monet_mark(size: int, scale: float = 3.0) -> QPixmap:
    """The Project Monet mark, exactly as it is in its file: never redrawn, recoloured or decorated."""
    pm = QPixmap(str(ASSETS / "project-monet-mark-white.png")).scaled(
        round(size * scale), round(size * scale), Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation)
    pm.setDevicePixelRatio(scale)
    return pm


# ---------------------------------------------------------------- the keyboard ring

class FocusRing(QWidget):
    """A white ring around what has the keyboard, two pixels off it, so it also shows around a white button.

    Qt's style sheets can't draw outside a widget, so one ring per window follows the focus. A click with the mouse
    doesn't show it."""

    GAP, WIDTH = 2, 2

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        for a in (Qt.WidgetAttribute.WA_TransparentForMouseEvents, Qt.WidgetAttribute.WA_NoSystemBackground):
            self.setAttribute(a)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._on: QWidget | None = None
        self._watched: list[QWidget] = []
        self.hide()
        QApplication.instance().focusChanged.connect(self._changed)

    def _changed(self, _old: Any, new: Any) -> None:
        try:
            mine = isinstance(new, QWidget) and new.window() is self.window()
            by_mouse = QApplication.mouseButtons() != Qt.MouseButton.NoButton
            self._follow(new if mine and not by_mouse and not new.property("ownFocus") else None)
        except RuntimeError:
            pass                 # the window is being taken apart

    def _follow(self, w: QWidget | None) -> None:
        for x in self._watched:
            try:
                x.removeEventFilter(self)
            except RuntimeError:
                pass             # it was deleted
        self._on, self._watched = w, []
        while w is not None and w is not self.window():
            w.installEventFilter(self)
            self._watched.append(w)
            w = w.parentWidget()
        self._place()

    def eventFilter(self, obj: QObject, e: QEvent) -> bool:  # noqa: N802
        if e.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self._place()
        return False

    def _place(self) -> None:
        w = self._on
        try:
            if w is None or not w.isVisible():
                self.hide()
                return
            m = self.GAP + self.WIDTH
            r = QRect(w.mapTo(self.window(), w.rect().topLeft()), w.size()).adjusted(-m, -m, m, m)
            seen = QRegion(self.window().rect())
            for x in self._watched:
                if isinstance(x.parentWidget(), QScrollArea) and x.parentWidget().viewport() is x:
                    seen &= QRegion(QRect(x.mapTo(self.window(), x.rect().topLeft()), x.size()))
            seen &= QRegion(r)
        except RuntimeError:
            self._on = None
            self.hide()
            return
        self.setGeometry(r)
        self.setMask(seen.translated(-r.topLeft()))
        self.setVisible(not seen.isEmpty())
        self.raise_()
        self.update()

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(t.WHITE), self.WIDTH))
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        pill = self._on is not None and self._on.height() <= t.TARGET + 4 and self._on.inherits("QPushButton") \
            and not self._on.inherits("NavRow")
        k = r.height() / 2 if pill else 12
        p.drawRoundedRect(r, k, k)
        p.end()


# ---------------------------------------------------------------- the style sheet

def _file(name: str) -> str:
    return (ASSETS / "icons" / name).as_posix()


STYLE = f"""
* {{ font-family: "{t.FONT}", "Segoe UI", "SF Pro Text", "Noto Sans", sans-serif; outline: 0; }}
QDialog, QWidget#shell {{ background: {t.BG}; }}
QWidget#side {{ background: {t.BG}; border: 0; border-right: 1px solid {t.css(t.LINE)}; }}
QWidget#topbar {{ background: {t.BG}; border: 0; border-bottom: 1px solid {t.css(t.LINE)}; }}
QWidget#bar {{ background: {t.SURFACE}; border: 0; border-top: 1px solid {t.css(t.LINE)}; }}
QWidget#pane {{ background: transparent; }}
QScrollArea {{ background: transparent; border: 0; }}

QLabel {{ color: {t.TEXT}; font-size: 14px; background: transparent; }}
QLabel#title {{ font-size: 18px; font-weight: 500; }}
QLabel#big {{ font-size: 28px; font-weight: 500; }}
QLabel#name {{ font-size: 15px; font-weight: 500; }}
QLabel#model {{ font-size: 22px; font-weight: 500; }}
QLabel#figure {{ font-size: 18px; font-weight: 500; }}
QLabel#dim, QLabel#status {{ color: {t.SUPPORT}; }}
QLabel#small {{ color: {t.SUPPORT}; font-size: 13px; }}
QLabel#warn {{ color: {t.WARN}; }}
QLabel#error {{ color: {t.BAD}; }}
QLabel#code {{ font-size: 32px; font-weight: 500; letter-spacing: 6px; }}

QPushButton {{ background: transparent; color: {t.TEXT}; border: 1px solid {t.css(t.BORDER)}; border-radius: 19px;
               min-height: 38px; max-height: 38px; padding: 0 16px; font-size: 14px; font-weight: 500; }}
QPushButton:hover {{ background: {t.SELECTED}; }}
QPushButton:pressed {{ background: {t.CHIP}; }}
QPushButton:disabled {{ color: {t.MUTED}; border-color: {t.css(t.LINE)}; }}
QPushButton#primary {{ background: {t.WHITE}; color: {t.BG}; border-color: {t.WHITE}; font-weight: 600; }}
QPushButton#primary:hover {{ background: #e6e6e6; border-color: #e6e6e6; }}
QPushButton#primary:disabled {{ background: {t.CHIP}; border-color: {t.CHIP}; color: {t.SUPPORT}; }}
QPushButton#found {{ border-color: transparent; text-align: left; font-size: 15px; }}
QPushButton#step {{ border-color: transparent; border-radius: 9px; min-width: 38px; max-width: 38px; padding: 0; }}
QPushButton#back {{ border-color: transparent; min-width: 38px; max-width: 38px; padding: 0; }}
QPushButton#keys {{ background: {t.SURFACE}; border-radius: 10px; }}
QFrame#stepper {{ background: {t.SURFACE}; border: 1px solid {t.css(t.BORDER)}; border-radius: 10px; }}
QFrame#stepper QLineEdit {{ background: transparent; border: 0; padding: 0; }}
QFrame#stepper QLineEdit:disabled {{ color: {t.MUTED}; }}
QPushButton#link {{ border-color: transparent; color: {t.NAV}; }}
QPushButton#link:hover {{ color: {t.TEXT}; }}
QPushButton#tab {{ border: 0; border-bottom: 2px solid transparent; border-radius: 0; color: {t.NAV}; padding: 0 2px;
                   margin-right: 20px; background: transparent; }}
QPushButton#tab:hover {{ color: {t.TEXT}; }}
QPushButton#tab:checked {{ color: {t.TEXT}; border-bottom: 2px solid {t.WHITE}; }}
QPushButton#chip {{ color: {t.NAV}; padding: 0 14px; }}
QPushButton#chip:checked {{ background: {t.SELECTED}; color: {t.TEXT}; border-color: {t.WHITE}; }}
QPushButton#choice {{ border-radius: 12px; min-height: 48px; max-height: 48px; font-size: 15px; font-weight: 600; color: {t.NAV}; }}
QPushButton#choice:checked {{ background: {t.WHITE}; color: {t.BG}; border-color: {t.WHITE}; }}
QPushButton#danger {{ color: {t.BAD}; border-color: {t.BAD}; font-weight: 600; }}
QPushButton#danger:disabled {{ color: {t.MUTED}; border-color: {t.css(t.LINE)}; }}
QDialogButtonBox QPushButton:focus, QInputDialog QPushButton:focus {{ border-color: {t.WHITE}; }}

QLineEdit, QDateTimeEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {t.SURFACE}; color: {t.TEXT}; border: 1px solid {t.css(t.BORDER)}; border-radius: 10px;
    font-size: 14px; selection-background-color: {t.NAV}; selection-color: {t.BG}; }}
QLineEdit, QDateTimeEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ min-height: 38px; max-height: 38px; padding: 0 12px; }}
QPlainTextEdit {{ padding: 8px 10px; }}
QLineEdit:focus, QDateTimeEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {t.WHITE}; }}
QComboBox::drop-down {{ border: 0; width: 34px; }}
QComboBox::down-arrow {{ image: url("{_file('_chevron.svg')}"); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{ background: {t.SURFACE}; color: {t.TEXT}; border: 1px solid {t.css(t.BORDER)}; outline: 0;
    padding: 4px; selection-background-color: {t.CHIP}; selection-color: {t.TEXT}; }}
QComboBox QAbstractItemView::item {{ min-height: 40px; padding: 0 8px; }}

QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 28px; border: 0; background: transparent; }}
QAbstractSpinBox::up-arrow {{ image: url("{_file('_chevron_up.svg')}"); width: 14px; height: 14px; }}
QAbstractSpinBox::down-arrow {{ image: url("{_file('_chevron.svg')}"); width: 14px; height: 14px; }}

QCheckBox, QRadioButton {{ color: {t.TEXT}; font-size: 14px; spacing: 10px; min-height: 40px; background: transparent; }}
QRadioButton {{ font-size: 15px; font-weight: 500; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.MUTED}; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid {t.MUTED}; border-radius: 5px; background: {t.SURFACE}; }}
QCheckBox::indicator:checked {{ background: {t.WHITE}; border-color: {t.WHITE}; image: url("{_file('_tick.svg')}"); }}
QRadioButton::indicator {{ width: 18px; height: 18px; border: 1px solid {t.MUTED}; border-radius: 10px; background: {t.SURFACE}; }}
QRadioButton::indicator:checked {{ background: {t.WHITE}; border-color: {t.WHITE}; image: url("{_file('_tick.svg')}"); }}
QRadioButton::indicator:disabled, QCheckBox::indicator:disabled {{ border-color: {t.CHIP}; }}

QListWidget {{ background: {t.SURFACE}; color: {t.TEXT}; border: 1px solid {t.css(t.LINE)}; border-radius: 14px;
               padding: 6px; font-size: 14px; outline: 0; }}
QListWidget::item {{ padding: 10px 12px; border: 1px solid transparent; border-radius: 10px; margin: 1px; }}
QListWidget::item:hover:!selected {{ background: {t.SELECTED}; }}
QListWidget::item:selected {{ background: {t.SELECTED}; color: {t.TEXT}; border: 1px solid {t.WHITE}; }}
QListView#models {{ background: {t.SURFACE}; border: 1px solid {t.css(t.LINE)}; border-radius: 14px; outline: 0; font-size: 14px; }}

QFrame#details {{ background: {t.BG}; border: 1px solid {t.css(t.LINE)}; border-radius: 10px; }}
QFrame#card {{ background: {t.SURFACE}; border: 1px solid {t.css(t.LINE)}; border-radius: 14px; }}
QFrame#planner {{ background: {t.SELECTED}; border: 1px solid {t.css(t.BORDER)}; border-radius: 16px; }}
QFrame#picked {{ background: {t.SELECTED}; border: 1px solid {t.WHITE}; border-radius: 14px; }}
QFrame#row {{ background: transparent; border: 0; border-bottom: 1px solid {t.css(t.LINE)}; }}
QFrame#rule {{ background: {t.css(t.LINE)}; border: 0; min-height: 1px; max-height: 1px; }}

QProgressBar {{ background: {t.CHIP}; border: 0; border-radius: 3px; min-height: 6px; max-height: 6px; }}
QProgressBar::chunk {{ background: {t.WHITE}; border-radius: 3px; }}
QToolTip {{ background: {t.CHIP}; color: {t.TEXT}; border: 1px solid {t.css(t.BORDER)}; padding: 6px 8px; font-size: 13px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle {{ background: #48484b; border-radius: 4px; min-height: 32px; min-width: 32px; }}
QScrollBar::handle:hover {{ background: {t.MUTED}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; height: 0; width: 0; }}
"""


_text = 1.0


def set_text_size(percent: Any) -> None:
    """Text size in windows (Settings, Appearance). Windows opened from now on have it."""
    global _text
    _text = min(2.0, max(0.9, float(percent or 100) / 100))


def sized(px: float) -> int:
    return max(1, round(px * _text))


def style() -> str:
    """STYLE at your text size. What holds one line of text grows with it."""
    if _text == 1.0:
        return STYLE
    s = re.sub(r"font-size: (\d+)px", lambda m: f"font-size: {sized(int(m[1]))}px", STYLE)
    if _text > 1:
        s = re.sub(r"(min|max)-height: (38|40)px", lambda m: f"{m[1]}-height: {sized(int(m[2]))}px", s)
        s = s.replace("border-radius: 19px", f"border-radius: {sized(38) // 2}px")
    return s


def dress(window: QWidget) -> None:
    """Give a window Jester's look."""
    load_font()
    window.setStyleSheet(style())
    window.ring = FocusRing(window)  # type: ignore[attr-defined]


def rich(text: str) -> str:
    """<b> at the look's own weight: there is no bold cut of the font, and Qt would smear one."""
    return text.replace("<b>", '<span style="font-weight:600">').replace("</b>", "</span>")


def link(text: str, href: str) -> str:
    return f'<a style="color:{t.TEXT}" href="{href}">{text}</a>'
