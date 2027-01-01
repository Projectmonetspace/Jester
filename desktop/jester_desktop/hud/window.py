"""The live HUD windows.

HudWindow: frameless, always on top, never takes focus (except while you type in the
steering box), excluded from screen capture where the OS allows, click-through
everywhere except the pill/panel, draggable by the pill.
CursorOverlay: a click-through layer over the screen for the ghost cursor, ripples,
typing box and point-mode marker. Shown only while there is something to draw.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QElapsedTimer, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QKeyEvent, QPainter
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from . import platform as plat
from . import theme as th
from .cursor import CursorView
from .view import MARGIN, MAX_PILL, STEER_HINT, HudView, font

FRAME_MS = 16
TOP_GAP = 6
LOW = 650            # when it moves out of the way: how far above the bottom edge the window starts


def _flags(extra: Qt.WindowType = Qt.WindowType(0)) -> Qt.WindowType:
    return (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint | extra)


def _set_later(ms: int, done: Any) -> None:
    """Set an event the agent's thread waits for. Never `singleShot(ms, done.set)`: PySide holds `done` only weakly then,
    and when the agent's thread wakes up and drops it, the timer's connection is torn down on both threads: a crash."""
    QTimer.singleShot(ms, lambda: done.set())


class CursorOverlay(QWidget):
    def __init__(self, view: CursorView, above: QWidget | None = None) -> None:
        # Some X11 window managers (openbox) put a frame around it that takes clicks, though the window itself lets
        # them through: a click under the drawn pointer was lost. Without the window manager there is no frame.
        super().__init__(None, _flags(Qt.WindowType.WindowTransparentForInput
                                      | Qt.WindowType.X11BypassWindowManagerHint))
        self.view = view
        self.above = above  # kept on top of the overlay
        for a in (Qt.WidgetAttribute.WA_TranslucentBackground, Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                  Qt.WidgetAttribute.WA_ShowWithoutActivating, Qt.WidgetAttribute.WA_NoSystemBackground):
            self.setAttribute(a)
        self._excluded = False
        self._drawn: tuple[Any, ...] | None = None       # what the last picture showed
        self._cut = plat.CutOut(self)

    def place(self, geo: QRect) -> None:
        self.setGeometry(geo)

    def sync(self) -> None:
        if self.view.visible:
            now = self.view.scene()
            if not self.isVisible():
                self._drawn = None
                self._cut.check()
                plat.refuse_focus(int(self.winId()))
                self.show()
                if not self._excluded:
                    self._excluded = plat.exclude_from_capture(int(self.winId()))
                if self.above is not None and self.above.isVisible():
                    plat.to_top(self.above)
            if now != self._drawn:                       # it covers the whole screen: painting it again costs the most of all
                self._drawn = now
                self.update()
        elif self.isVisible():
            self.hide()

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        self._cut.paint(p, self.view.paint)
        p.end()


class HudWindow(QWidget):
    first_paint_at: float | None = None
    docReceived = Signal(dict)  # thread-safe entry point for the agent loop
    _mapReceived = Signal(object)
    _dodgeRequested = Signal(bool, object)
    _passThrough = Signal(bool, object)
    _captureHide = Signal(bool, object)

    def __init__(self, dark: bool | None = None, reduce_motion: bool | None = None) -> None:
        """dark is there for older callers: Jester has one look."""
        super().__init__(None, _flags())
        self.app = QApplication.instance()
        if reduce_motion is None:
            reduce_motion = plat.reduce_motion()
        self.view = HudView(reduce_motion)
        self.cursor_view = CursorView(reduce_motion)
        self.overlay = CursorOverlay(self.cursor_view, self)
        self.on_steer: Callable[[str], None] = lambda text: None
        self.on_pill: Callable[[], bool] = lambda: False   # a click on the pill; True if handled
        for a in (Qt.WidgetAttribute.WA_TranslucentBackground, Qt.WidgetAttribute.WA_ShowWithoutActivating,
                  Qt.WidgetAttribute.WA_NoSystemBackground):
            self.setAttribute(a)
        self.setMouseTracking(True)
        w, h = self.view.size()
        self.setFixedSize(int(w), int(h))

        self.editor = QLineEdit(self)
        self.editor.setPlaceholderText(STEER_HINT)
        self.editor.setFrame(False)
        self.editor.hide()
        self.editor.returnPressed.connect(self._steer)
        self.editor.installEventFilter(self)
        self.editor.setFont(font(14))
        self.editor.setStyleSheet(f"QLineEdit {{ background: transparent; color: {th.TEXT}; border: none;"
                                  f" selection-background-color: {th.NAV}; selection-color: {th.BG}; }}")

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._frame)
        self._clock = QElapsedTimer()
        self._driver: Callable[[float], None] | None = None
        self._drag: QPoint | None = None
        self._press: str | None = None
        self._moved = False
        self._user_offset: QPoint | None = None   # where you dragged the HUD
        self._position = "top"
        self._size = 1.0
        self._region_key: tuple | None = None
        self._excluded = False
        self._cut = plat.CutOut(self)
        self._focus_mode = False
        self.docReceived.connect(self.show_state)
        self._mapReceived.connect(self.set_screen_map)
        self._dodgeRequested.connect(self.dodge)
        self._passThrough.connect(self._pass_through)
        self._captureHide.connect(self._capture_hide)
        self._last_doc: dict[str, Any] = {"state": "hidden"}
        self._smap: Any = None                     # capture.ScreenMap of the monitor Jester works on
        self._qscreen: Any = None
        self._dodged = False
        self._link: Any = None
        self._capturing = False
        self._quiet = False
        self.place()

    # ------------------------------------------------------------ public

    def post(self, doc: dict[str, Any]) -> None:
        """Call from any thread."""
        self.docReceived.emit(dict(doc))

    def show_state(self, doc: dict[str, Any]) -> None:
        if doc.get("_toggle_panel"):
            if self.view.model.state != "hidden":
                self.view.toggle_panel()
                self._wake()
            return
        if "_mic" in doc:
            self.view.set_mic(str(doc["_mic"] or ""))
            self._wake()
            return
        if doc.get("_keep"):
            # an update on top of what is showing (a toast, the queue): keep the rest as it is
            base = {k: v for k, v in self._last_doc.items() if k not in ("note", "clear_notes", "cursor", "reply")}
            doc = {**base, **{k: v for k, v in doc.items() if k != "state" or not base}}
        else:
            self._last_doc = dict(doc)
        if doc.get("state") != "hidden" and self.view.model.state == "hidden":
            self.place()  # a new task appears on the monitor you're working on
        self.view.update(doc)
        if doc.get("ask"):
            self.view.expanded = True  # the answer goes in the steering box
        self.cursor_view.update(doc, self._to_local)
        if doc.get("state") != "hidden" and not self.isVisible() and not self._capturing:
            self.show()
        self._wake()

    def drive(self, fn: Callable[[float], None]) -> None:
        """Hand the clock to ``fn(dt)`` (the demo player ticks the views itself)."""
        self._driver = fn
        self._wake()

    def cursor_changed(self) -> None:
        self.overlay.sync()

    def style(self, a: dict[str, Any], place: bool = True) -> None:
        """How it looks and where it sits: [appearance] in config.toml. Takes effect at once."""
        moved = str(a.get("position") or "top") != self._position
        self._position = str(a.get("position") or "top")
        self.view.style(a)
        self.cursor_view.style(a)
        self._size = self.view.scale
        self._fit(self._active_screen().availableGeometry())
        if moved:                                    # choosing a place wins over where you dragged it
            self._user_offset = None
            _keep_offset(None)
        self._region_key = None
        if place:
            self.place()
        self._wake()

    def _fit(self, avail: QRect) -> None:
        """The size you chose, or as much of it as this screen has room for: Approve and Stop are never off its edge."""
        k = max(0.6, min(self._size, (avail.width() - 24) / MAX_PILL))
        self.view.scale = self.cursor_view.scale = k
        w, h = self.view.size()
        if (int(w), int(h)) != (self.width(), self.height()):
            self.setFixedSize(int(w), int(h))
            self.editor.setFont(font(14 * k))
            self._region_key = None

    def set_reduce_motion(self, on: bool) -> None:
        self.view.set_reduce_motion(on)
        self.cursor_view.set_reduce_motion(on)

    def remember_place(self) -> None:
        """Where you dragged it last time."""
        self._user_offset = _kept_offset()

    def _spot(self, avail: QRect) -> QPoint:
        """The window's corner for the chosen place on this screen."""
        k, side = self.view.scale, self._position.partition("-")[2]
        edge = round(MARGIN * k) - 12
        x = {"left": avail.left() - edge, "right": avail.right() - self.width() + edge}.get(
            side, avail.center().x() - self.width() // 2)
        if side:                                     # the pill is centred in the window, which is wider than it
            room = (self.width() - round(MAX_PILL * k)) // 2 - edge
            x += -room if side == "left" else room
        y = avail.bottom() - self.height() + round(MARGIN * k) - 8 if self.view.up else avail.top() + TOP_GAP - round(20 * k)
        return QPoint(x, y)

    def screen_geometry(self) -> QRect:
        return self._active_screen().geometry()

    def place(self) -> None:
        scr = self._active_screen()
        avail = scr.availableGeometry()
        self.overlay.place(scr.geometry())
        self._fit(avail)
        self._dodged = False
        self.view.up = self._position.startswith("bottom")
        if self._user_offset is not None:
            self.move(self._inside(avail, avail.topLeft() + self._user_offset))
        else:
            self.move(self._spot(avail))

    def _inside(self, avail: QRect, at: QPoint) -> QPoint:
        """A place from another day or another screen: never where the pill can't be seen."""
        k = self.view.scale
        top = round((self.view.size()[1] / k - MARGIN - 48 if self.view.up else MARGIN) * k)
        x = min(max(at.x(), avail.left() - self.width() // 2 + 60), avail.right() - self.width() // 2 - 60)
        y = min(max(at.y(), avail.top() - top), avail.bottom() - top - 48)
        return QPoint(x, y)

    # ------------------------------------------------------------ link to the device

    def attach_link(self, link: Any) -> None:
        """Connect to a ScreenLink; every callback hops to the GUI thread."""
        self._link = link
        link.on_map = self._mapReceived.emit
        link.on_dodge = lambda bottom, ev: self._dodgeRequested.emit(bottom, ev)
        link.on_pass_through = lambda on, ev: self._passThrough.emit(on, ev)
        if not plat.capture_exclusion_supported():
            link.on_capture_hide = lambda hide, ev: self._captureHide.emit(hide, ev)

    def _match_screen(self, mon: Any) -> Any:
        best, score = None, None
        for scr in QGuiApplication.screens():
            g, d = scr.geometry(), scr.devicePixelRatio()
            # mss uses points on macOS and physical pixels elsewhere; Qt keeps the native origin
            cands = [(g.x(), g.y(), g.width(), g.height()), (g.x() * d, g.y() * d, g.width() * d, g.height() * d),
                     (g.x(), g.y(), g.width() * d, g.height() * d)]
            for c in cands:
                sc = abs(c[0] - mon.left) + abs(c[1] - mon.top) + abs(c[2] - mon.width) + abs(c[3] - mon.height)
                if score is None or sc < score:
                    best, score = scr, sc
        return best or QGuiApplication.primaryScreen()

    def set_screen_map(self, smap: Any) -> None:
        moved = self._smap is None or self._smap.monitor != smap.monitor
        self._smap = smap
        self._qscreen = self._match_screen(smap.monitor)
        if moved:
            g, avail = self._qscreen.geometry(), self._qscreen.availableGeometry()
            self.overlay.place(g)
            self._fit(avail)
            if self._user_offset is None and not self._dodged:
                self.move(self._spot(avail))

    def _to_local(self, x: float, y: float) -> tuple[float, float]:
        """Screenshot pixels → overlay coordinates."""
        if self._smap is None or self._qscreen is None:
            dpr = self.screen().devicePixelRatio() if self.screen() else 1.0
            return x / dpr, y / dpr
        g = self._qscreen.geometry()
        return x * g.width() / self._smap.img_w, y * g.height() / self._smap.img_h

    def _to_input(self, gx: float, gy: float, gw: float, gh: float) -> tuple[float, float, float, float]:
        """Qt global logical rect → OS input coordinates of the monitor Jester works on."""
        if self._smap is None or self._qscreen is None:
            return gx, gy, gw, gh
        g, mon = self._qscreen.geometry(), self._smap.monitor
        kx, ky = mon.width / g.width(), mon.height / g.height()
        return mon.left + (gx - g.x()) * kx, mon.top + (gy - g.y()) * ky, gw * kx, gh * ky

    def _publish_rects(self) -> None:
        if self._link is None:
            return
        o = self.geometry().topLeft()
        clicks = [self._to_input(o.x() + r.x(), o.y() + r.y(), r.width(), r.height()) for r in self.view.input_rects()]
        paint = [self._to_input(o.x() + r.x() - 14, o.y() + r.y() - 14, r.width() + 28, r.height() + 28)
                 for r in self.view.input_rects()]
        og = self.overlay.geometry()
        if self.cursor_view.alpha.value > 0.01:
            cx, cy = self.cursor_view.pos.value
            paint.append(self._to_input(og.x() + cx - 6, og.y() + cy - 6, 90, 56))
        for r in self.cursor_view.card_rects():  # the reply card is Jester's words, never the model's input
            paint.append(self._to_input(og.x() + r.x() - 8, og.y() + r.y() - 8, r.width() + 16, r.height() + 16))
        self._link.set_hud_rects(clicks, paint)

    def dodge(self, bottom: bool = True, done: Any = None) -> None:
        """A target is under the pill: move to the edge away from it, for the rest of the task.

        `done` (a threading.Event) is set once the move is on screen and the new rects are published, so the
        agent clicks only after the pill is out of the way."""
        scr = self._qscreen or self._active_screen()
        avail = scr.availableGeometry()
        k = self.view.scale
        self.view.up = False                         # until the next task: then it is back in its place
        y = avail.bottom() - round(LOW * k) if bottom else avail.top() + TOP_GAP - round(20 * k)
        self._dodged = bottom or self._position.startswith("bottom")
        self.move(avail.center().x() - self.width() // 2, y)
        QApplication.processEvents()
        self._publish_rects()
        if done is not None:
            _set_later(40, done)  # one more frame for the window manager to place it

    def _pass_through(self, on: bool, done: Any) -> None:
        """Still in the way after moving: hide the pill for one click (its Stop is the Esc key meanwhile)."""
        if on:
            self._through_visible = self.isVisible()
            if self._through_visible:
                self.hide()
                QApplication.processEvents()
            self._link_rects_cleared()
            _set_later(40, done)
        else:
            if getattr(self, "_through_visible", False):
                self.show()
                self._publish_rects()
            self._through_visible = False
            done.set()

    def _link_rects_cleared(self) -> None:
        if self._link is not None:
            self._link.set_hud_rects([], self._link.paint_rects)

    def _capture_hide(self, hide: bool, ev: Any) -> None:
        self._capturing = hide
        if hide:
            self._was_visible = (self.isVisible(), self.overlay.isVisible())
            self.hide()
            self.overlay.hide()
            QApplication.processEvents()
            _set_later(60, ev)  # let the windows below repaint the exposed area
        else:
            vis, ovis = getattr(self, "_was_visible", (False, False))
            if vis:
                self.show()
            if ovis:
                self.overlay.show()
                plat.to_top(self)

    # ------------------------------------------------------------ Qt

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        self._cut.check()
        # Xfce's window manager wraps a window anew each time it appears, and that wrapping takes every click over the whole
        # window, not only the pill: a click meant for the page under it was lost. Said again, it lets them through.
        self._region_key = None
        QTimer.singleShot(60, self, self._say_region_again)
        plat.refuse_focus(int(self.winId()))
        if not self._excluded:
            self._excluded = plat.exclude_from_capture(int(self.winId()))
        self._wake()

    def paintEvent(self, e: Any) -> None:  # noqa: N802
        orb = not self._cut.on and self.view.only_orb and self.view.orb_rect().contains(e.rect())
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if orb:
            self.view.paint(p, orb=True)
        else:
            self._cut.paint(p, self.view.paint)
        p.end()
        if self.first_paint_at is None and self.view.appear.value >= 0.01 and self.view.model.state != "hidden":
            self.first_paint_at = time.monotonic()
        self._sync_input_region()
        self._sync_editor()
        self._publish_rects()

    def mouseMoveEvent(self, e: Any) -> None:  # noqa: N802
        pos = e.position()
        if self._drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            delta = e.globalPosition().toPoint() - self._drag
            if delta.manhattanLength() > 4 or self._moved:
                self._moved = True
                self.move(self.pos() + delta)
                self._drag = e.globalPosition().toPoint()
                self._user_offset = self.pos() - self._active_screen().availableGeometry().topLeft()
            return
        hit = self.view.hit(pos.x(), pos.y())
        if hit != self.view.hover:
            self.view.hover = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit and hit != "panel"
                           else Qt.CursorShape.ArrowCursor)
            self._wake()

    def mousePressEvent(self, e: Any) -> None:  # noqa: N802
        if e.button() != Qt.MouseButton.LeftButton:
            return
        hit = self.view.hit(e.position().x(), e.position().y())
        self._press, self._moved = hit, False
        if hit and hit.startswith("btn:"):
            self.view.pressed = hit
        elif hit in ("pill", "panel"):
            self._drag = e.globalPosition().toPoint()
        elif hit == "field":
            self._start_typing()
        self._wake()

    def mouseReleaseEvent(self, e: Any) -> None:  # noqa: N802
        hit = self.view.hit(e.position().x(), e.position().y())
        if self._press and self._press.startswith("btn:") and hit == self._press:
            self.view.on_button(self._press[4:], False)
        elif self._press == "send" and hit == "send":
            self._steer()
        elif self._press == "pill" and not self._moved and hit == "pill":
            if not self.on_pill():
                self.view.toggle_panel()
        if self._moved and self._user_offset is not None:
            _keep_offset(self._user_offset)
        self.view.pressed = None
        self._drag, self._press = None, None
        self._wake()

    def leaveEvent(self, _e: Any) -> None:  # noqa: N802
        self.view.hover = None
        self._wake()

    def eventFilter(self, obj: Any, ev: Any) -> bool:  # noqa: N802
        if obj is self.editor and isinstance(ev, QKeyEvent) and ev.type() == QKeyEvent.Type.KeyPress \
                and ev.key() == Qt.Key.Key_Escape:
            self.editor.clear()
            self._stop_typing()
            return True
        if obj is self.editor and ev.type() == ev.Type.MouseButtonPress:
            self._start_typing()  # the box itself gets the click, not the window
        if obj is self.editor and ev.type() == ev.Type.FocusOut:
            self._stop_typing()
        return False

    # ------------------------------------------------------------ internals

    def _active_screen(self) -> Any:
        return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    def _wake(self) -> None:
        if not self._timer.isActive():
            self._clock.restart()
            self._timer.start(FRAME_MS)
        self.update()

    def _frame(self) -> None:
        dt = self._clock.restart() / 1000.0
        if self._driver:
            self._driver(dt)
        else:
            self.view.tick(dt)
            self.cursor_view.tick(dt)
        if not self._driver and not self._cut.on and self._quiet and self.view.only_orb:
            self.update(self.view.orb_rect())
        else:
            self.update()
        self._quiet = self.view.only_orb             # the frame in which the rest came to a stop is painted whole
        self._sync_anchor()
        if not self._capturing:
            self.overlay.sync()
        if not self._driver and not self.view.animating and not self.cursor_view.animating:
            self._timer.stop()  # idle: no CPU between updates
        if self.view.model.state == "hidden" and self.view.appear.value < 0.01 and not self._driver \
                and not self._capturing:
            self.hide()

    def _sync_anchor(self) -> None:
        """Tell the overlay where the pill is, so the reply card hangs right under it."""
        og = self.overlay.geometry()
        o = self.geometry().topLeft()
        cv = self.cursor_view
        cv.anchor = self.view.card_anchor(o.x() - og.x(), o.y() - og.y())
        cv.anchor_alpha = self.view.appear.value if self.isVisible() else 0.0
        cv.screen_h = float(og.height())

    def _say_region_again(self) -> None:
        self._region_key = None
        if self.isVisible():
            self._sync_input_region()

    def _sync_input_region(self) -> None:
        rects = [(r.x(), r.y(), r.width(), r.height()) for r in self.view.input_rects()]
        key = tuple(rects)
        if key == self._region_key:
            return
        self._region_key = key
        if QGuiApplication.platformName() == "xcb":
            dpr = self.devicePixelRatioF()
            if not plat.set_input_region_x11(int(self.winId()), rects, dpr):
                self.setMask(self.view.input_region() if rects else QRegion_empty())
        # Windows and macOS pass clicks through fully transparent pixels already.

    def _sync_editor(self) -> None:
        rect = self.view.field_rect()
        show = rect is not None
        if show:
            self.editor.setGeometry(rect.adjusted(12, 4, -8, -4).toRect())
        if show != self.editor.isVisible():
            self.editor.setVisible(show)
            self.view.live_field = show
            if not show:
                self._stop_typing()

    def _start_typing(self) -> None:
        if not self.editor.isVisible():
            return
        self._focus_mode = self.view.typing = True
        handle = self.windowHandle()
        if handle is not None:
            handle.setFlag(Qt.WindowType.WindowDoesNotAcceptFocus, False)
        self.activateWindow()
        self.editor.setFocus(Qt.FocusReason.MouseFocusReason)

    def _stop_typing(self) -> None:
        if not self._focus_mode:
            return
        self._focus_mode = self.view.typing = False
        handle = self.windowHandle()
        if handle is not None:
            handle.setFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
        self.editor.clearFocus()

    def _steer(self) -> None:
        text = self.editor.text().strip()
        self.editor.clear()
        self._stop_typing()
        if text:
            self.on_steer(text)



def _keep_offset(at: QPoint | None) -> None:
    """Remember where you dragged it, for the next start."""
    from PySide6.QtCore import QSettings
    try:
        s = QSettings("Jester", "jester")
        s.remove("pill_at") if at is None else s.setValue("pill_at", f"{at.x()},{at.y()}")
    except Exception:
        pass


def _kept_offset() -> QPoint | None:
    from PySide6.QtCore import QSettings
    try:
        x, y = str(QSettings("Jester", "jester").value("pill_at") or "").split(",")
        return QPoint(int(x), int(y))
    except (TypeError, ValueError):
        return None


def QRegion_empty() -> Any:  # noqa: N802
    from PySide6.QtGui import QRegion
    return QRegion(0, 0, 1, 1)

