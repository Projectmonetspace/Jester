"""CursorView: Jester's ghost cursor, click ripples, typing box, point-mode marker, and the
words Jester writes on your screen: the reply card under the pill, notes that mark a spot,
and short toasts ("Queued: …").

Paints onto a click-through overlay that covers one screen. Coordinates are logical
pixels of that screen. Text is wrapped, never cut to the pill's width.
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
CARD_W = 420.0        # widest the reply card gets
NOTE_W = 280.0        # widest a note next to a mark gets
MAX_MARKS = 8
WRAP = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop)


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
        # words on the screen
        self.reply = ""
        self.models = ""                           # which models did the task, in small print under the reply
        self.reply_in = Tween(0.3)
        self.marks: list[dict[str, Any]] = []      # {x, y, shape, text, age}
        self.toasts: list[dict[str, Any]] = []     # {text, ttl, age}
        self.anchor = (0.0, 60.0, 0.0)             # (centre x, top below the pill, bottom above the pill)
        self.anchor_alpha = 1.0                    # the pill's own fade: the reply card follows it
        self.screen_h = 0.0
        self._card_rects: list[QRectF] = []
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
        self._update_words(doc, state, to_local)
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
            self._shown = False if state in ("hidden", "done", "ready", "error") else self._shown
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

    def _update_words(self, doc: dict[str, Any], state: str, to_local: Any) -> None:
        if (state == "hidden" and not doc.get("_keep")) or doc.get("clear_notes"):
            self.reply, self.models, self.marks, self.toasts = "", "", [], []
        if "reply" in doc:
            self.models = "\n".join(str(x) for x in doc.get("models") or [])
            self._set_reply(str(doc["reply"] or ""))  # "" takes the card away
        note = doc.get("note")
        if isinstance(note, dict) and note.get("text") is not None:
            text = " ".join(str(note.get("text") or "").split())[:300]
            if "x" in note and "y" in note:
                x, y = to_local(note["x"], note["y"])
                self.marks = [m for m in self.marks if math.hypot(m["x"] - x, m["y"] - y) > 12]
                self.marks.append({"x": x, "y": y, "shape": note.get("shape") or "circle", "text": text, "age": 0.0})
                self.marks = self.marks[-MAX_MARKS:]
            elif note.get("ttl_ms"):
                if text:
                    self.toasts = [t for t in self.toasts if t["text"] != text][-2:]
                    self.toasts.append({"text": text, "ttl": note["ttl_ms"] / 1000, "age": 0.0})
            elif text:
                self._set_reply(text)

    def _set_reply(self, text: str) -> None:
        text = "\n".join(" ".join(line.split()) for line in text.strip().splitlines())[:600]
        if text != self.reply:
            self.reply = text
            self.reply_in.restart()

    @property
    def has_words(self) -> bool:
        return bool(self.marks or self.toasts or (self.reply and self.anchor_alpha > 0.01))

    @property
    def visible(self) -> bool:
        return (self.alpha.value > 0.01 or self.alpha.target > 0 or bool(self.ripples) or self.point is not None
                or self.box_alpha.value > 0.01 or self.has_words)

    @property
    def animating(self) -> bool:
        """Needs frames (the overlay may stay up without them while words sit still)."""
        return (self.alpha.value > 0.01 or self.alpha.target > 0 or bool(self.ripples) or self.point is not None
                or self.box_alpha.value > 0.01 or bool(self.toasts) or not self.reply_in.done
                or any(m["age"] < 0.4 for m in self.marks))

    def card_rects(self) -> list[QRectF]:
        """Where the reply card and toasts were drawn last frame (overlay coordinates)."""
        return list(self._card_rects)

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
        self.reply_in.tick(dt)
        for m in self.marks:
            m["age"] += dt
        for t in self.toasts:
            t["age"] += dt
        self.toasts = [t for t in self.toasts if t["age"] < t["ttl"]]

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
        for m in self.marks:
            self._paint_mark(p, m)
        self._paint_cards(p)
        if self.alpha.value > 0.01:
            self._paint_cursor(p, *self.pos.value)
        p.restore()

    # ------------------------------------------------------------ words

    def _bubble_bg(self) -> QColor:
        return QColor(20, 20, 28, 238) if self.theme.dark else QColor(255, 255, 255, 248)

    def _shadow(self, p: QPainter, r: QRectF, radius: float) -> None:
        for i in range(5):
            sp = QPainterPath()
            sp.addRoundedRect(r.adjusted(-i, -i + 2, i, i + 3), radius + i, radius + i)
            p.fillPath(sp, QColor(0, 0, 0, 22 - i * 4))

    def _wrapped(self, text: str, f: QFont, max_w: float, max_h: float = 1e5) -> tuple[float, float]:
        fm = QFontMetricsF(f)
        br = fm.boundingRect(QRectF(0, 0, max_w, max_h), WRAP, text)
        return min(max_w, br.width()), min(max_h, br.height())

    def _paint_cards(self, p: QPainter) -> None:
        """The reply card under the pill, then any toasts under it."""
        self._card_rects = []
        cx, below, above = self.anchor
        y = below
        items: list[tuple[str, float, bool]] = []
        if self.reply and self.anchor_alpha > 0.01:
            items.append((self.reply, self.anchor_alpha * self.reply_in.eased, True))
        for t in self.toasts:
            fade = min(1.0, t["age"] / 0.2, (t["ttl"] - t["age"]) / 0.4)
            items.append((t["text"], max(0.0, fade), False))
        f_body = font(13.5)
        limit_h = max(120.0, (self.screen_h or 900) * 0.45)
        rects: list[tuple[QRectF, str, float, bool]] = []
        for text, a, main in items:
            tw, th_ = self._wrapped(text, f_body, CARD_W - 32, limit_h)
            head = 20.0 if main else 0.0
            small = self._wrapped(self.models, font(11), CARD_W - 32) if main and self.models else (0.0, 0.0)
            w = max(160.0 if main else 0.0, tw, small[0]) + 32
            h = th_ + head + 22 + (small[1] + 8 if small[1] else 0)
            rects.append((QRectF(cx - w / 2, y, w, h), text, a, main))
            y += h + 8
        if rects and self.screen_h and y > self.screen_h - 8 and above > 0:
            # the pill sits low (it dodged a target): stack the cards upwards instead
            shift = above - y  # the last card ends just above the pill
            rects = [(r.translated(0, shift), t, a, m) for r, t, a, m in rects]
        for r, text, a, main in rects:
            self._paint_card(p, r, text, a, main, f_body)
            self._card_rects.append(r)

    def _paint_card(self, p: QPainter, r: QRectF, text: str, a: float, main: bool, f_body: QFont) -> None:
        if a <= 0.01:
            return
        th = self.theme
        p.save()
        p.setOpacity(a)
        lift = (1 - a) * -6
        r = r.translated(0, lift)
        self._shadow(p, r, 14)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.fillPath(path, self._bubble_bg())
        p.setPen(QPen(_c(QColor(BALLS[0]), 0.55), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        top = r.top() + 11
        if main:
            # Jester's mark and name: whose words these are
            for i, hexc in enumerate(BALLS):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(hexc))
                p.drawEllipse(QPointF(r.left() + 20 + i * 7, top + 7), 3.0, 3.0)
            p.setFont(font(10.5, QFont.Weight.Bold, 0.6))
            p.setPen(_c(QColor(th.text), 0.6))
            p.drawText(QRectF(r.left() + 46, top, 120, 15), Qt.AlignmentFlag.AlignVCenter, "JESTER")
            top += 20
        p.setFont(f_body)
        p.setPen(QColor(th.text))
        foot = 0.0
        if main and self.models:
            f_small = font(11)
            foot = self._wrapped(self.models, f_small, r.width() - 32)[1] + 8
            p.setFont(f_small)
            p.setPen(_c(QColor(th.text), 0.68))
            p.drawText(QRectF(r.left() + 16, r.bottom() - foot - 3, r.width() - 32, foot), WRAP, self.models)
            p.setFont(f_body)
            p.setPen(QColor(th.text))
        p.drawText(QRectF(r.left() + 16, top, r.width() - 32, r.bottom() - foot - top - 9), WRAP, text)
        p.restore()

    def _paint_mark(self, p: QPainter, m: dict[str, Any]) -> None:
        col = QColor(BALLS[1])
        x, y = m["x"], m["y"]
        k = 1.0 if self.reduce_motion else min(1.0, m["age"] / 0.35)
        ease = 1 - (1 - k) ** 3
        p.save()
        p.setOpacity(ease)
        pen = QPen(col, 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        shape = m["shape"]
        if shape == "arrow":
            back = QPointF(x - 52, y + 52)
            p.drawLine(back, QPointF(x - 8, y + 8))
            head = QPainterPath(QPointF(x, y))
            head.lineTo(x - 16, y + 3)
            head.lineTo(x - 3, y + 16)
            head.closeSubpath()
            p.fillPath(head, col)
            anchor = QPointF(back.x(), back.y() + 4)
        elif shape == "box":
            r = QRectF(x - 60, y - 22, 120, 44)
            p.drawRoundedRect(r, 10, 10)
            anchor = QPointF(x, r.bottom())
        elif shape == "underline":
            # a hand-drawn swoosh under the spot
            path = QPainterPath(QPointF(x - 60, y + 14))
            path.cubicTo(QPointF(x - 20, y + 20), QPointF(x + 20, y + 10), QPointF(x + 60 * ease, y + 15))
            p.drawPath(path)
            anchor = QPointF(x, y + 20)
        else:
            # a slightly open, hand-drawn ring (drawn on as it appears)
            ring = QRectF(x - 28, y - 22, 56, 44)
            p.drawArc(ring, 100 * 16, int(-350 * 16 * ease))
            anchor = QPointF(x, ring.bottom())
        p.restore()
        if m["text"]:
            self._paint_note(p, anchor, m["text"], ease, col)

    def _paint_note(self, p: QPainter, anchor: QPointF, text: str, a: float, col: QColor) -> None:
        f = font(13, QFont.Weight.Medium)
        tw, th_ = self._wrapped(text, f, NOTE_W - 24)
        w, h = tw + 24, th_ + 16
        r = QRectF(anchor.x() - w / 2, anchor.y() + 12, w, h)
        dev = p.device()
        if dev is not None and dev.width() > 0:
            r.moveLeft(max(6.0, min(r.left(), dev.width() - w - 6)))
            if r.bottom() > dev.height() - 6:
                r.moveBottom(anchor.y() - 60)
        p.save()
        p.setOpacity(a)
        self._shadow(p, r, 12)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        p.fillPath(path, self._bubble_bg())
        p.setPen(QPen(_c(col, 0.85), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setFont(f)
        p.setPen(QColor(self.theme.text))
        p.drawText(r.adjusted(12, 8, -12, -8), WRAP, text)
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
