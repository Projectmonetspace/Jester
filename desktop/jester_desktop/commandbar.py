"""The floating command bar: type a task, pick "Do it" or "Show me", press Enter.

It is the only Jester window that takes keyboard focus, and only while it is open. It is
painted on the HUD's own surface (hud.view.paint_surface) so the two read as one product.

Keys: Enter runs · Tab switches Do it / Show me · ↑/↓ recent tasks · Esc closes.
The mic button (or holding the talk hotkey) dictates into the field.
"""
from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from typing import Any

from jester_core import memory, vault
from PySide6.QtCore import QPointF, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from .hud import platform as plat
from .hud import theme as th
from .hud.spring import Spring
from .hud.view import _c, font, paint_surface
from .look import draw_icon

W, H = 660, 118
BAR = QRectF(18, 14, W - 36, 58)
RADIUS = 29
MIC_D = 40
SEG_W = (76, 100)         # "Do it", "Show me"
HISTORY_MAX = 50
MODES = ("do", "point")
HINT = "Enter to run · Tab: Do it / Show me · ↑ recent · Esc to close"


class CommandBar(QWidget):
    first_paint_ms: float | None = None
    warm_paint_ms: float | None = None
    _opening: float | None = None
    submitted = Signal(str, str)        # text, mode ("do" or "point")
    micToggled = Signal(bool)           # True: start dictating, False: stop
    closed = Signal()
    _levelReceived = Signal(float)
    _textReceived = Signal(str, bool)   # text, final

    def __init__(self, dark: bool | None = None, reduce_motion: bool | None = None, talk_hint: str = "") -> None:
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                 | Qt.WindowType.NoDropShadowWindowHint)
        super().__init__(None, flags)      # dark is there for older callers: Jester has one look
        self.app = QApplication.instance()
        self.reduce_motion = plat.reduce_motion() if reduce_motion is None else reduce_motion
        self.mode = "do"
        self.listening = False
        self.hint = HINT + (f" · hold {talk_hint} to talk" if talk_hint else "")
        self._hover: str | None = None
        self._was_active = False
        self.history: list[str] = _load_history()
        self.keep = HISTORY_MAX
        self._hist_i: int | None = None
        self._draft = ""
        self._cut = plat.CutOut(self)
        for a in (Qt.WidgetAttribute.WA_TranslucentBackground, Qt.WidgetAttribute.WA_NoSystemBackground):
            self.setAttribute(a)
        self.setFixedSize(W, H)
        self.setMouseTracking(True)

        self.appear = Spring(0.0, 420, 30)
        self.seg = Spring(0.0, 520, 34)      # 0 = Do it, 1 = Show me
        self.level = Spring(0.0, 500, 30)
        for sp in (self.appear, self.seg, self.level):
            sp.snap = self.reduce_motion
        self.t = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._frame)

        self.editor = QLineEdit(self)
        self.editor.setFrame(False)
        self.editor.setPlaceholderText("What should I do?  e.g. “rename these photos”")
        self.editor.returnPressed.connect(self._submit)
        self.editor.installEventFilter(self)
        self.editor.textEdited.connect(lambda _t: setattr(self, "_hist_i", None))
        self._style()
        self._levelReceived.connect(self._set_level)
        self._textReceived.connect(self._set_text)

    # ------------------------------------------------------------ public (any thread for set_*)

    def open(self, text: str = "", mode: str | None = None) -> None:
        if not self.isVisible():
            self._opening = time.monotonic()
        if mode in MODES:
            self.mode = mode
        self.seg.set(1.0 if self.mode == "point" else 0.0, now=True)
        self._place()
        if text:
            self.editor.setText(text)
        self.editor.selectAll()
        self._hist_i, self._was_active = None, False
        self.appear.set(1.0, now=True)
        self.show()
        self.raise_()
        self.activateWindow()
        self.editor.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        plat.exclude_from_capture(int(self.winId()))
        self._wake()

    def close_bar(self) -> None:
        if self.listening:
            self.set_listening(False)
            self.micToggled.emit(False)
        self.hide()
        self.appear.set(0.0, now=True)
        self.closed.emit()

    def set_history_size(self, n: int) -> None:
        """How many of your tasks it remembers (Settings, Privacy). Fewer: the older ones are removed now."""
        self.keep = max(0, n)
        if len(self.history) > self.keep:
            self.history = self.history[-self.keep:] if self.keep else []
            _save_history(self.history)

    def forget_history(self) -> None:
        self.history = []
        clear_history()

    def set_talk_hint(self, keys: str) -> None:
        self.hint = HINT + (f" · hold {keys} to talk" if keys else "")
        self.update()

    def set_listening(self, on: bool) -> None:
        self.listening = on
        if not on:
            self.level.set(0.0)
        self.update()
        self._wake()

    def set_level(self, level: float) -> None:
        self._levelReceived.emit(float(level))

    def set_text(self, text: str, final: bool = False) -> None:
        """Dictation: live partial transcripts replace the field (the app runs the final one unless voice.auto_send is off)."""
        self._textReceived.emit(text, final)

    def submit_now(self, text: str | None = None) -> None:
        """Run what is in the field (or ``text``) as if you pressed Enter: spoken tasks run at once."""
        if text is not None:
            self.editor.setText(text)
        self._submit()

    # ------------------------------------------------------------ internals

    def _set_level(self, level: float) -> None:
        self.level.set(max(0.0, min(1.0, level)))
        self._wake()

    def _set_text(self, text: str, final: bool) -> None:
        self.editor.setText(text)
        self.editor.setCursorPosition(len(text))
        if final:
            self.set_listening(False)

    def _place(self) -> None:
        scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        a = scr.availableGeometry()
        self.move(a.center().x() - W // 2, a.top() + int(a.height() * 0.26))

    def _submit(self) -> None:
        text = self.editor.text().strip()
        if not text:
            return
        if not memory.reminder_command(text):
            if text in self.history:
                self.history.remove(text)
            self.history.append(text)
            self.history = self.history[-self.keep:] if self.keep else []
            _save_history(self.history)
        if self.listening:
            self.set_listening(False)
            self.micToggled.emit(False)
        self.editor.clear()
        self.hide()
        self.appear.set(0.0, now=True)
        self.submitted.emit(text, self.mode)

    def toggle_mode(self) -> None:
        self.mode = "point" if self.mode == "do" else "do"
        target = 1.0 if self.mode == "point" else 0.0
        self.seg.set(target)
        self._wake()

    def _recall(self, step: int) -> None:
        if not self.history:
            return
        if self._hist_i is None:
            self._draft = self.editor.text()
            i = len(self.history) if step < 0 else -1
        else:
            i = self._hist_i
        i += step
        if i >= len(self.history):
            self._hist_i = None
            self.editor.setText(self._draft)
            return
        self._hist_i = max(0, i)
        self.editor.setText(self.history[self._hist_i])

    def eventFilter(self, obj: Any, ev: Any) -> bool:  # noqa: N802
        if obj is self.editor and ev.type() == ev.Type.KeyPress:
            k = ev.key()
            if k == Qt.Key.Key_Escape:
                self.close_bar()
                return True
            if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                self.toggle_mode()
                return True
            if k == Qt.Key.Key_Up:
                self._recall(-1)
                return True
            if k == Qt.Key.Key_Down:
                self._recall(1)
                return True
        return super().eventFilter(obj, ev)

    def changeEvent(self, e: Any) -> None:  # noqa: N802
        if e.type() == e.Type.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active and self.isVisible() and not self.listening:
                self.close_bar()  # clicked elsewhere
        super().changeEvent(e)

    # ---- geometry

    def _rects(self) -> dict[str, QRectF]:
        b = BAR
        mic = QRectF(b.right() - 10 - MIC_D, b.center().y() - MIC_D / 2, MIC_D, MIC_D)
        seg_w = SEG_W[0] + SEG_W[1]
        seg = QRectF(mic.left() - 10 - seg_w, b.center().y() - 20, seg_w, 40)
        return {
            "bar": b, "mark": QRectF(b.left() + 14, b.center().y() - 14, 28, 28),
            "edit": QRectF(b.left() + 52, b.top() + 9, seg.left() - b.left() - 60, b.height() - 18),
            "seg": seg, "do": QRectF(seg.left(), seg.top(), SEG_W[0], seg.height()),
            "point": QRectF(seg.left() + SEG_W[0], seg.top(), SEG_W[1], seg.height()),
            "mic": mic, "hint": QRectF(b.left() + 24, b.bottom() + 10, b.width() - 48, 26),
        }

    def resizeEvent(self, _e: Any) -> None:  # noqa: N802
        self.editor.setGeometry(self._rects()["edit"].toRect())

    def showEvent(self, e: Any) -> None:  # noqa: N802
        self.editor.setGeometry(self._rects()["edit"].toRect())
        super().showEvent(e)
        self._cut.check()

    def _hit(self, pos: QPointF) -> str | None:
        r = self._rects()
        for name in ("mic", "do", "point"):
            if r[name].contains(pos):
                return name
        return None

    def mouseMoveEvent(self, e: Any) -> None:  # noqa: N802
        h = self._hit(e.position())
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h else Qt.CursorShape.ArrowCursor)
            self.update()

    def mousePressEvent(self, e: Any) -> None:  # noqa: N802
        h = self._hit(e.position())
        if h == "mic":
            self.set_listening(not self.listening)
            self.micToggled.emit(self.listening)
        elif h in MODES and h != self.mode:
            self.toggle_mode()
        self.editor.setFocus()

    # ---- animation + paint

    def _wake(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def _frame(self) -> None:
        dt = 1 / 60
        self.t += dt
        for s in (self.appear, self.seg, self.level):
            s.tick(dt)
        self.update()
        if all(s.settled for s in (self.appear, self.seg, self.level)) and not self.listening:
            self._timer.stop()

    def _style(self) -> None:
        self.editor.setStyleSheet(f"QLineEdit {{ background: transparent; color: {th.TEXT}; border: none;"
                                  f" selection-background-color: {th.NAV}; selection-color: {th.BG}; }}")
        self.editor.setFont(font(17))

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        self._cut.paint(p, self._paint)
        p.end()
        if self._opening is not None:
            elapsed = round((time.monotonic() - self._opening) * 1000, 2)
            self._opening = None
            if self.first_paint_ms is None:
                self.first_paint_ms = elapsed
            else:
                self.warm_paint_ms = elapsed

    def _paint(self, p: QPainter) -> None:
        r = self._rects()
        a = max(0.0, min(1.0, self.appear.value))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(a)
        s = 0.96 + 0.04 * a
        p.translate(W / 2, BAR.center().y())
        p.scale(s, s)
        p.translate(-W / 2, -BAR.center().y())
        paint_surface(p, r["bar"], RADIUS)
        self._paint_mark(p, r["mark"])
        self._paint_segments(p, r)
        self._paint_mic(p, r["mic"])
        # hint chip under the bar
        fm = QFontMetricsF(font(13))
        hw = min(r["hint"].width(), fm.horizontalAdvance(self.hint) + 28)
        chip = QRectF(W / 2 - hw / 2, r["hint"].top(), hw, r["hint"].height())
        paint_surface(p, chip, chip.height() / 2)
        p.setFont(font(13))
        p.setPen(QColor(th.SUPPORT))
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, fm.elidedText(self.hint, Qt.TextElideMode.ElideRight, hw - 20))

    def _paint_mark(self, p: QPainter, rect: QRectF) -> None:
        """Three juggled balls: Jester's mark, gently orbiting while dictating."""
        c = rect.center()
        spin = self.t * 2.4 if self.listening and not self.reduce_motion else 0.0
        for i, col in enumerate(th.BALLS):
            ang = spin + i * (2 * math.pi / 3) - math.pi / 2
            pt = QPointF(c.x() + 7.5 * math.cos(ang), c.y() + 7.5 * math.sin(ang))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawEllipse(pt, 4.6, 4.6)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_segments(self, p: QPainter, r: dict[str, QRectF]) -> None:
        seg = r["seg"]
        track = QPainterPath()
        track.addRoundedRect(seg, seg.height() / 2, seg.height() / 2)
        p.fillPath(track, QColor(th.BG))
        k = max(0.0, min(1.0, self.seg.value))
        do_r, pt_r = r["do"], r["point"]
        thumb = QRectF(do_r.left() + (pt_r.left() - do_r.left()) * k, seg.top(),
                       do_r.width() + (pt_r.width() - do_r.width()) * k, seg.height()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(th.WHITE), 1))
        p.setBrush(QColor(th.SELECTED))
        p.drawRoundedRect(thumb, thumb.height() / 2, thumb.height() / 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        f = font(13, QFont.Weight.Medium)
        p.setFont(f)
        for name, label in (("do", "Do it"), ("point", "Show me")):
            rect = r[name]
            on = self.mode == name
            if on:
                tw = QFontMetricsF(f).horizontalAdvance(label)
                draw_icon(p, "check", QRectF(rect.center().x() - tw / 2 - 10, rect.center().y() - 7, 14, 14), th.TEXT)
            p.setFont(f)
            p.setPen(QColor(th.TEXT if on or self._hover == name else th.NAV))
            p.drawText(rect.adjusted(18 if on else 0, 0, 0, 0), Qt.AlignmentFlag.AlignCenter, label)

    def _paint_mic(self, p: QPainter, rect: QRectF) -> None:
        """White with a ring that grows with your voice while it listens."""
        c = rect.center()
        p.setPen(Qt.PenStyle.NoPen)
        if self.listening:
            lv = self.level.value
            p.setBrush(_c(th.WHITE, 0.2 + 0.3 * lv))
            p.drawEllipse(c, rect.width() / 2 + 1.5 + 4 * lv, rect.height() / 2 + 1.5 + 4 * lv)
        p.setBrush(QColor(th.WHITE if self.listening else th.HOVER if self._hover == "mic" else th.CHIP))
        p.drawEllipse(c, rect.width() / 2, rect.height() / 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        draw_icon(p, "mic", QRectF(c.x() - 10, c.y() - 10, 20, 20), th.BG if self.listening else th.TEXT)


def clear_history() -> None:
    _save_history([])


def _settings() -> QSettings:
    return QSettings("Jester", "jester")


def _load_history() -> list[str]:
    try:
        v = _settings().value("history", [])
        if isinstance(v, str) and v.startswith(vault.LINE):
            v = json.loads(vault.open_line(v, "history"))
        if isinstance(v, str):
            v = [v]
        return [str(x) for x in (v or [])][-200:]
    except Exception:
        return []


def _save_history(items: list[str]) -> None:
    try:
        _settings().setValue("history", vault.seal_line(json.dumps(items, ensure_ascii=False), "history") if vault.is_on() else list(items))
    except Exception:
        pass


def hotkey_label(spec: str) -> str:
    """'<ctrl>+<alt>+v' → 'Ctrl+Alt+V' for hints."""
    parts = [x.strip("<>") for x in spec.split("+") if x]
    names = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "cmd": "⌘", "space": "Space"}
    return "+".join(names.get(x.lower(), x.upper() if len(x) == 1 else x.title()) for x in parts)


def run_standalone(on_submit: Callable[[str, str], None]) -> CommandBar:
    bar = CommandBar()
    bar.submitted.connect(on_submit)
    bar.open()
    return bar
