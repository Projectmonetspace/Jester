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
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen

from .spring import Spring, Spring2D, Tween
from ..look import draw_balls
from . import theme as th
from .view import _c, font

RIPPLE_S = 0.55
CARD_W = 420.0        # widest the reply card gets
NOTE_W = 280.0        # widest a note next to a mark gets
MAX_MARKS = 8
WRAP = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop)


class CursorView:
    def __init__(self, reduce_motion: bool = False) -> None:
        self.reduce_motion = reduce_motion
        self.pos = Spring2D(0, 0, 150, 21)
        self.alpha = Spring(0.0, 200, 24)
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
        self.scale, self.speed, self.show_cursor = 1.0, 1.0, True       # Settings, Appearance
        self.set_reduce_motion(reduce_motion)

    def style(self, a: dict[str, Any]) -> None:
        """[appearance] in config.toml."""
        self.scale = min(2.0, max(0.8, float(a.get("size") or 100) / 100))
        self.speed = min(2.0, max(0.5, float(a.get("speed") or 100) / 100))
        self.show_cursor = bool(a.get("cursor", True))

    def set_reduce_motion(self, on: bool) -> None:
        self.reduce_motion = on
        self.pos.snap = on
        self.alpha.snap = on
        self.box_alpha.snap = on

    # ------------------------------------------------------------ input

    def update(self, doc: dict[str, Any], to_local=lambda x, y: (x, y)) -> None:
        state = doc.get("state", "hidden")
        self._update_words(doc, state, to_local)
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

    def scene(self) -> tuple[Any, ...]:
        """Everything the picture is made of. The same as last time: the same picture."""
        moving = not self.reduce_motion
        point = None if self.point is None else (sorted((k, str(v)) for k, v in self.point.items()), self.point_in.t, moving and self.t)
        words = (self.reply, self.models, self.reply_in.t, self.anchor, self.anchor_alpha, self.screen_h) if self.reply or self.toasts else None
        return (self.scale, self.show_cursor, self.reduce_motion, self.pos.value, self.alpha.value, self.ripples and [tuple(r) for r in self.ripples],
                self.typing_box, self.box_alpha.value, moving and (self.t * 2) % 2 < 1.3 and self.box_alpha.value > 0.01, point, words,
                [(m["x"], m["y"], m["shape"], m["text"], min(m["age"], 0.35)) for m in self.marks],
                [(t["text"], min(1.0, t["age"] / 0.2, (t["ttl"] - t["age"]) / 0.4)) for t in self.toasts])

    def card_rects(self) -> list[QRectF]:
        """Where the reply card and toasts were drawn last frame (overlay coordinates)."""
        return list(self._card_rects)

    # ------------------------------------------------------------ time

    def tick(self, dt: float) -> None:
        real, dt = dt, dt * self.speed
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
            t["age"] += real
        self.toasts = [t for t in self.toasts if t["age"] < t["ttl"]]

    # ------------------------------------------------------------ paint

    def paint(self, p: QPainter) -> None:
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        if self.show_cursor and self.typing_box and self.box_alpha.value > 0.01:
            self._paint_box(p)
        for x, y, age in self.ripples if self.show_cursor else ():
            self._paint_ripple(p, x, y, age)
        if self.point:
            self._paint_point(p, self.point)
        for m in self.marks:
            self._paint_mark(p, m)
        self._paint_cards(p)
        if self.show_cursor and self.alpha.value > 0.01:
            self._paint_cursor(p, *self.pos.value)
        p.restore()

    # ------------------------------------------------------------ black with a white edge: it shows on any screen

    @staticmethod
    def _stroke(p: QPainter, path: QPainterPath, width: float) -> None:
        """A line of near-black with white on both sides."""
        for w, c in ((width + 4, th.WHITE), (width, th.BG)):
            pen = QPen(QColor(c), w)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

    @staticmethod
    def _bubble(p: QPainter, path: QPainterPath) -> None:
        p.fillPath(path, QColor(th.BG))
        p.setPen(QPen(QColor(th.WHITE), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    @staticmethod
    def _arrow(x: float, y: float, back: QPointF) -> QPainterPath:
        """One outline for the shaft and the head, tip at (x, y)."""
        line = QPainterPath(back)
        line.lineTo(x - 8, y + 8)
        pen = QPainterPathStroker()
        pen.setWidth(4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        head = QPainterPath(QPointF(x, y))
        head.lineTo(x - 16, y + 3)
        head.lineTo(x - 3, y + 16)
        head.closeSubpath()
        return pen.createStroke(line).united(head)

    def _paint_arrow(self, p: QPainter, x: float, y: float, back: QPointF) -> None:
        path = self._arrow(x, y, back)
        p.setPen(QPen(QColor(th.WHITE), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QColor(th.WHITE))
        p.drawPath(path)
        p.fillPath(path, QColor(th.BG))

    # ------------------------------------------------------------ words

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
        k = self.scale                               # drawn in the pill's own size
        cx, below, above = (v / k for v in self.anchor)
        screen_h = (self.screen_h or 0) / k
        p.save()
        p.scale(k, k)
        y = below
        items: list[tuple[str, float, bool]] = []
        if self.reply and self.anchor_alpha > 0.01:
            items.append((self.reply, self.anchor_alpha * self.reply_in.eased, True))
        for t in self.toasts:
            fade = min(1.0, t["age"] / 0.2, (t["ttl"] - t["age"]) / 0.4)
            items.append((t["text"], max(0.0, fade), False))
        f_body = font(14)
        limit_h = max(120.0, (screen_h or 900) * 0.45)
        rects: list[tuple[QRectF, str, float, bool]] = []
        for text, a, main in items:
            tw, th_ = self._wrapped(text, f_body, CARD_W - 32, limit_h)
            head = 20.0 if main else 0.0
            small = self._wrapped(self.models, font(12), CARD_W - 32) if main and self.models else (0.0, 0.0)
            w = max(160.0 if main else 0.0, tw, small[0]) + 32
            h = th_ + head + 22 + (small[1] + 8 if small[1] else 0)
            rects.append((QRectF(cx - w / 2, y, w, h), text, a, main))
            y += h + 8
        if rects and screen_h and y > screen_h - 8 and above > 0:
            # the pill sits low (it dodged a target): stack the cards upwards instead
            shift = above - y  # the last card ends just above the pill
            rects = [(r.translated(0, shift), t, a, m) for r, t, a, m in rects]
        for r, text, a, main in rects:
            self._paint_card(p, r, text, a, main, f_body)
            self._card_rects.append(QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k))
        p.restore()

    def _paint_card(self, p: QPainter, r: QRectF, text: str, a: float, main: bool, f_body: QFont) -> None:
        if a <= 0.01:
            return
        p.save()
        p.setOpacity(a)
        lift = (1 - a) * -6
        r = r.translated(0, lift)
        self._shadow(p, r, 14)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.fillPath(path, QColor(th.SURFACE))
        p.setPen(QPen(_c(th.BORDER), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        top = r.top() + 11
        if main:
            # Jester's mark and name: whose words these are
            draw_balls(p, QRectF(r.left() + 15, top - 1, 16, 16))
            p.setFont(font(13, QFont.Weight.Medium))
            p.setPen(QColor(th.SUPPORT))
            p.drawText(QRectF(r.left() + 37, top, 120, 15), Qt.AlignmentFlag.AlignVCenter, "Jester")
            top += 20
        p.setFont(f_body)
        p.setPen(QColor(th.TEXT))
        foot = 0.0
        if main and self.models:
            f_small = font(12)
            foot = self._wrapped(self.models, f_small, r.width() - 32)[1] + 8
            p.setFont(f_small)
            p.setPen(QColor(th.SUPPORT))
            p.drawText(QRectF(r.left() + 16, r.bottom() - foot - 3, r.width() - 32, foot), WRAP, self.models)
            p.setFont(f_body)
            p.setPen(QColor(th.TEXT))
        p.drawText(QRectF(r.left() + 16, top, r.width() - 32, r.bottom() - foot - top - 9), WRAP, text)
        p.restore()

    def _paint_mark(self, p: QPainter, m: dict[str, Any]) -> None:
        x, y = m["x"], m["y"]
        k = 1.0 if self.reduce_motion else min(1.0, m["age"] / 0.35)
        ease = 1 - (1 - k) ** 3
        p.save()
        p.setOpacity(ease)
        shape = m["shape"]
        path = QPainterPath()
        if shape == "arrow":
            back = QPointF(x - 52, y + 52)
            self._paint_arrow(p, x, y, back)
            anchor = QPointF(back.x(), back.y() + 4)
        elif shape == "box":
            r = QRectF(x - 60, y - 22, 120, 44)
            path.addRoundedRect(r, 10, 10)
            anchor = QPointF(x, r.bottom())
        elif shape == "underline":
            # a hand-drawn swoosh under the spot
            path.moveTo(x - 60, y + 14)
            path.cubicTo(QPointF(x - 20, y + 20), QPointF(x + 20, y + 10), QPointF(x + 60 * ease, y + 15))
            anchor = QPointF(x, y + 20)
        else:
            # a slightly open, hand-drawn ring (drawn on as it appears)
            ring = QRectF(x - 28, y - 22, 56, 44)
            path.arcMoveTo(ring, 100)
            path.arcTo(ring, 100, -350 * ease)
            anchor = QPointF(x, ring.bottom())
        if not path.isEmpty():
            self._stroke(p, path, 3.0)
        p.restore()
        if m["text"]:
            self._paint_note(p, anchor, m["text"], ease)

    def _paint_note(self, p: QPainter, anchor: QPointF, text: str, a: float) -> None:
        f = font(14, QFont.Weight.Medium)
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
        self._bubble(p, path)
        p.setFont(f)
        p.setPen(QColor(th.TEXT))
        p.drawText(r.adjusted(12, 8, -12, -8), WRAP, text)
        p.restore()

    def _paint_cursor(self, p: QPainter, x: float, y: float) -> None:
        p.save()
        p.setOpacity(self.alpha.value)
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
        pen = QPen(QColor(th.BG), 2.2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(QColor(th.WHITE))
        p.drawPath(dart)
        # name tag with the three-ball mark
        f = font(13, QFont.Weight.Medium)
        tw = QFontMetricsF(f).horizontalAdvance("Jester")
        tag = QRectF(16, 24, tw + 38, 26)
        tp = QPainterPath()
        tp.addRoundedRect(tag, 13, 13)
        self._bubble(p, tp)
        draw_balls(p, QRectF(tag.left() + 8, tag.center().y() - 8, 16, 16))
        p.setFont(f)
        p.setPen(QColor(th.TEXT))
        p.drawText(QRectF(tag.left() + 28, tag.top(), tw + 6, tag.height()), Qt.AlignmentFlag.AlignVCenter, "Jester")
        p.restore()

    def _paint_ripple(self, p: QPainter, x: float, y: float, age: float) -> None:
        k = age / RIPPLE_S
        ease = 1.0 if self.reduce_motion else 1 - (1 - k) ** 3
        p.save()
        p.setOpacity(1 - k)
        for r0, r1 in ((14, 14),) if self.reduce_motion else ((4, 30), (2, 16)):
            path = QPainterPath()
            r = r0 + (r1 - r0) * ease
            path.addEllipse(QPointF(x, y), r, r)
            self._stroke(p, path, 1.6)
        p.restore()

    def _paint_box(self, p: QPainter) -> None:
        x1, y1, x2, y2 = self.typing_box  # type: ignore[misc]
        rect = QRectF(x1, y1, x2 - x1, y2 - y1).adjusted(-4, -4, 4, 4)
        path = QPainterPath()
        path.addRoundedRect(rect, 8, 8)
        # caret blink inside the box (steady when reduce-motion is on)
        if self.reduce_motion or (self.t * 2) % 2 < 1.3:
            cx = rect.right() - 12
            path.moveTo(cx, rect.top() + 8)
            path.lineTo(cx, rect.bottom() - 8)
        p.save()
        p.setOpacity(self.box_alpha.value)
        self._stroke(p, path, 2.0)
        f = font(12, QFont.Weight.Medium)
        lab = QRectF(rect.left(), rect.top() - 26, QFontMetricsF(f).horizontalAdvance("Typing") + 20, 22)
        lp = QPainterPath()
        lp.addRoundedRect(lab, 11, 11)
        self._bubble(p, lp)
        p.setFont(f)
        p.setPen(QColor(th.TEXT))
        p.drawText(lab, Qt.AlignmentFlag.AlignCenter, "Typing")
        p.restore()

    def _paint_point(self, p: QPainter, pt: dict[str, Any]) -> None:
        x, y = pt["x"], pt["y"]
        pulse = 0.0 if self.reduce_motion else (math.sin(self.t * 4) * 0.5 + 0.5)
        shape = pt.get("shape") or "circle"
        p.save()
        p.setOpacity(self.point_in.eased)
        path = QPainterPath()
        if shape == "box" and pt.get("box"):
            bx1, by1, bx2, by2 = pt["box"]
            r = QRectF(bx1, by1, bx2 - bx1, by2 - by1).adjusted(-5 - 3 * pulse, -5 - 3 * pulse, 5 + 3 * pulse, 5 + 3 * pulse)
            path.addRoundedRect(r, 10, 10)
            self._stroke(p, path, 2.5)
            anchor = QPointF(r.center().x(), r.bottom())
        elif shape == "arrow":
            back = QPointF(x - 46 - 6 * pulse, y + 46 + 6 * pulse)
            self._paint_arrow(p, x, y, back)
            anchor = QPointF(back.x(), back.y() + 6)
        else:
            rr = 20 + 5 * pulse
            path.addEllipse(QPointF(x, y), rr, rr)
            self._stroke(p, path, 3.0)
            p.setPen(QPen(QColor(th.WHITE), 2))
            p.setBrush(QColor(th.BG))
            p.drawEllipse(QPointF(x, y), 5, 5)
            anchor = QPointF(x, y + rr + 4)
        label = pt.get("label") or ""
        if label:
            self._paint_label(p, anchor, label)
        p.restore()

    def _paint_label(self, p: QPainter, anchor: QPointF, text: str) -> None:
        f = font(14, QFont.Weight.Medium)
        fm = QFontMetricsF(f)
        text = fm.elidedText(text, Qt.TextElideMode.ElideRight, 320)
        w = fm.horizontalAdvance(text) + 28
        r = QRectF(anchor.x() - w / 2, anchor.y() + 10, w, 32)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        tail = QPainterPath(QPointF(anchor.x() - 7, r.top() + 0.5))
        tail.lineTo(anchor.x(), r.top() - 7)
        tail.lineTo(anchor.x() + 7, r.top() + 0.5)
        tail.closeSubpath()
        self._shadow(p, r, 12)
        self._bubble(p, path.united(tail))
        p.setFont(f)
        p.setPen(QColor(th.TEXT))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
