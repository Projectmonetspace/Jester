"""CursorView: Jester's ghost cursor, click ripples, typing box and point-mode marker.

Paints onto a click-through overlay that covers one screen. Coordinates are logical
pixels of that screen.
"""
from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QRadialGradient

from .spring import Spring, Spring2D, Tween
from .theme import BALLS, STATE_COLORS, theme
from .view import _c, font

RIPPLE_S = 0.55


class CursorView:
    def __init__(self, dark: bool = True, reduce_motion: bool = False) -> None:
        self.theme = theme(dark)
        self.reduce_motion = reduce_motion
        self.pos = Spring2D(0, 0, 150, 21)
        self.alpha = Spring(0.0, 200, 24)
        self.color = QColor(STATE_COLORS["acting"])
        self.ripples: list[list[float]] = []      # [x, y, age]
        self.typing_box: tuple[float, float, float, float] | None = None
        self.box_alpha = Spring(0.0, 220, 24)
        self.point: dict[str, Any] | None = None
        self.point_in = Tween(0.35)
        self.t = 0.0
        self._click_pending: tuple[float, float] | None = None
        self._shown = False
        self.set_reduce_motion(reduce_motion)

    def set_theme(self, dark: bool) -> None:
        self.theme = theme(dark)

    def set_reduce_motion(self, on: bool) -> None:
        self.reduce_motion = on
        self.pos.snap = on
        self.alpha.snap = on
        self.box_alpha.snap = on

    # ------------------------------------------------------------ input

    def update(self, doc: dict[str, Any], to_local=lambda x, y: (x, y)) -> None:
        state = doc.get("state", "hidden")
        self.color = QColor(STATE_COLORS.get(state, STATE_COLORS["acting"]))
        cur = doc.get("cursor") if state == "acting" else None
        if cur and "x" in cur:
            x, y = to_local(cur["x"], cur["y"])
            if not self._shown:
                # enter from a little up-left so the move reads as Jester's, not yours
                self.pos.set(x - 120, y - 80, now=True)
                self._shown = True
            self.pos.set(x, y)
            self.alpha.set(1.0)
            if cur.get("click"):
                self._click_pending = (x, y)
        elif state not in ("acting",):
            self.alpha.set(0.0)
            self._shown = False if state in ("hidden", "done", "error") else self._shown
        box = (cur or {}).get("typing_box")
        if box:
            x1, y1 = to_local(box[0], box[1])
            x2, y2 = to_local(box[2], box[3])
            self.typing_box = (x1, y1, x2, y2)
            self.box_alpha.set(1.0)
        else:
            self.box_alpha.set(0.0)
        pt = doc.get("point") if state == "pointing" else None
        if pt:
            x, y = to_local(pt["x"], pt["y"])
            new = dict(pt, x=x, y=y)
            if "box" in pt and pt["box"]:
                bx1, by1 = to_local(pt["box"][0], pt["box"][1])
                bx2, by2 = to_local(pt["box"][2], pt["box"][3])
                new["box"] = [bx1, by1, bx2, by2]
            if not self.point or (self.point["x"], self.point["y"]) != (x, y):
                self.point_in.restart()
            self.point = new
        else:
            self.point = None

    @property
    def visible(self) -> bool:
        return (self.alpha.value > 0.01 or self.alpha.target > 0 or bool(self.ripples) or self.point is not None
                or self.box_alpha.value > 0.01)

    # ------------------------------------------------------------ time

    def tick(self, dt: float) -> None:
        self.t += dt
        self.pos.tick(dt)
        self.alpha.tick(dt)
        self.box_alpha.tick(dt)
        self.point_in.tick(dt)
        if self._click_pending:
            tx, ty = self._click_pending
            x, y = self.pos.value
            if math.hypot(tx - x, ty - y) < 3 or self.reduce_motion:
                self.ripples.append([tx, ty, 0.0])
                self._click_pending = None
        for r in self.ripples:
            r[2] += dt
        self.ripples = [r for r in self.ripples if r[2] < RIPPLE_S]

    # ------------------------------------------------------------ paint

    def paint(self, p: QPainter) -> None:
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        if self.typing_box and self.box_alpha.value > 0.01:
            self._paint_box(p)
        for x, y, age in self.ripples:
            self._paint_ripple(p, x, y, age)
        if self.point:
            self._paint_point(p, self.point)
        if self.alpha.value > 0.01:
            self._paint_cursor(p, *self.pos.value)
        p.restore()

    def _paint_cursor(self, p: QPainter, x: float, y: float) -> None:
        a = self.alpha.value
        col = self.color
        p.save()
        p.setOpacity(a)
        p.translate(x, y)
        # Jester's pointer: a rounded dart, tip at (0, 0)
        dart = QPainterPath(QPointF(0, 0))
        dart.cubicTo(QPointF(5, 8), QPointF(12, 15), QPointF(19, 19))
        dart.cubicTo(QPointF(14, 18.5), QPointF(10.5, 19), QPointF(8.2, 23.5))
        dart.cubicTo(QPointF(6.5, 16), QPointF(3, 8), QPointF(0, 0))
        dart.closeSubpath()
        for i in range(4):
            p.save()
            p.translate(0.8, 1.6 + i * 0.6)
            p.fillPath(dart, QColor(0, 0, 0, 36 - i * 8))
            p.restore()
        g = QRadialGradient(QPointF(6, 6), 22)
        g.setColorAt(0, col.lighter(135))
        g.setColorAt(1, col.darker(115))
        pen = QPen(QColor(255, 255, 255), 1.8)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(g)
        p.drawPath(dart)
        # name tag with the three-ball mark
        f = font(11, QFont.Weight.DemiBold)
        fm = QFontMetricsF(f)
        tw = fm.horizontalAdvance("Jester")
        tag = QRectF(16, 22, tw + 30, 20)
        tp = QPainterPath()
        tp.addRoundedRect(tag, 10, 10)
        p.fillPath(tp, col.darker(110))
        p.setPen(QPen(QColor(255, 255, 255, 140), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(tp)
        for i, hexc in enumerate(BALLS):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(hexc))
            p.drawEllipse(QPointF(tag.left() + 8 + i * 4.2, tag.center().y() + (1.5 if i == 1 else -0.5) * (-1)), 2.1, 2.1)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        p.drawText(QRectF(tag.left() + 22, tag.top(), tw + 4, tag.height()), Qt.AlignmentFlag.AlignVCenter, "Jester")
        p.restore()

    def _paint_ripple(self, p: QPainter, x: float, y: float, age: float) -> None:
        k = age / RIPPLE_S
        col = self.color
        if self.reduce_motion:
            p.setPen(QPen(_c(col, 1 - k), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), 14, 14)
            return
        ease = 1 - (1 - k) ** 3
        for i, (r0, r1) in enumerate(((4, 30), (2, 16))):
            r = r0 + (r1 - r0) * ease
            p.setPen(QPen(_c(col, (1 - k) * (0.9 if i == 0 else 0.6)), 2.2 if i == 0 else 1.5))
            p.setBrush(_c(col, 0.18 * (1 - k)) if i == 1 else Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), r, r)

    def _paint_box(self, p: QPainter) -> None:
        x1, y1, x2, y2 = self.typing_box  # type: ignore[misc]
        a = self.box_alpha.value
        col = self.color
        rect = QRectF(x1, y1, x2 - x1, y2 - y1).adjusted(-4, -4, 4, 4)
        path = QPainterPath()
        path.addRoundedRect(rect, 8, 8)
        p.save()
        p.setOpacity(a)
        p.fillPath(path, _c(col, 0.10))
        p.setPen(QPen(_c(col, 0.95), 2.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        # caret blink inside the box (steady when reduce-motion is on)
        on = self.reduce_motion or (self.t * 2) % 2 < 1.3
        if on:
            p.setPen(QPen(_c(col, 0.95), 2.0))
            cx = rect.right() - 12
            p.drawLine(QPointF(cx, rect.top() + 8), QPointF(cx, rect.bottom() - 8))
        f = font(10.5, QFont.Weight.Bold, 0.4)
        fm = QFontMetricsF(f)
        lab = QRectF(rect.left(), rect.top() - 20, fm.horizontalAdvance("TYPING") + 16, 18)
        lp = QPainterPath()
        lp.addRoundedRect(lab, 9, 9)
        p.fillPath(lp, col)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        p.drawText(lab, Qt.AlignmentFlag.AlignCenter, "TYPING")
        p.restore()

    def _paint_point(self, p: QPainter, pt: dict[str, Any]) -> None:
        col = self.color
        x, y = pt["x"], pt["y"]
        k = self.point_in.eased
        pulse = 0.0 if self.reduce_motion else (math.sin(self.t * 4) * 0.5 + 0.5)
        shape = pt.get("shape") or "circle"
        p.save()
        p.setOpacity(k)
        if shape == "box" and pt.get("box"):
            bx1, by1, bx2, by2 = pt["box"]
            r = QRectF(bx1, by1, bx2 - bx1, by2 - by1).adjusted(-5 - 3 * pulse, -5 - 3 * pulse, 5 + 3 * pulse, 5 + 3 * pulse)
            path = QPainterPath()
            path.addRoundedRect(r, 10, 10)
            p.fillPath(path, _c(col, 0.12))
            p.setPen(QPen(col, 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            anchor = QPointF(r.center().x(), r.bottom())
        elif shape == "arrow":
            tip = QPointF(x, y)
            back = QPointF(x - 46 - 6 * pulse, y + 46 + 6 * pulse)
            pen = QPen(col, 4.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(back, QPointF(x - 8, y + 8))
            head = QPainterPath(tip)
            head.lineTo(x - 16, y + 3)
            head.lineTo(x - 3, y + 16)
            head.closeSubpath()
            p.fillPath(head, col)
            anchor = QPointF(back.x(), back.y() + 6)
        else:
            rr = 20 + 5 * pulse
            g = QRadialGradient(QPointF(x, y), rr * 1.8)
            g.setColorAt(0, _c(col, 0.30))
            g.setColorAt(1, _c(col, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawEllipse(QPointF(x, y), rr * 1.8, rr * 1.8)
            p.setPen(QPen(col, 3.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), rr, rr)
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.setBrush(col)
            p.drawEllipse(QPointF(x, y), 5, 5)
            anchor = QPointF(x, y + rr + 4)
        label = pt.get("label") or ""
        if label:
            self._paint_label(p, anchor, label)
        p.restore()

    def _paint_label(self, p: QPainter, anchor: QPointF, text: str) -> None:
        th = self.theme
        f = font(13, QFont.Weight.DemiBold)
        fm = QFontMetricsF(f)
        text = fm.elidedText(text, Qt.TextElideMode.ElideRight, 320)
        w = fm.horizontalAdvance(text) + 26
        r = QRectF(anchor.x() - w / 2, anchor.y() + 10, w, 30)
        path = QPainterPath()
        path.addRoundedRect(r, 15, 15)
        tail = QPainterPath(QPointF(anchor.x() - 7, r.top() + 0.5))
        tail.lineTo(anchor.x(), r.top() - 7)
        tail.lineTo(anchor.x() + 7, r.top() + 0.5)
        tail.closeSubpath()
        bg = QColor(20, 20, 28, 235) if th.dark else QColor(255, 255, 255, 245)
        for i in range(5):
            sp = QPainterPath()
            sp.addRoundedRect(r.adjusted(-i, -i + 2, i, i + 3), 15 + i, 15 + i)
            p.fillPath(sp, QColor(0, 0, 0, 22 - i * 4))
        p.fillPath(path.united(tail), bg)
        p.setPen(QPen(_c(self.color, 0.8), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path.united(tail))
        p.setFont(f)
        p.setPen(QColor(th.text))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
