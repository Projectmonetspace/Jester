"""HudView: lays out and paints the orb, status pill, warning chip and step panel.

It draws onto any QPainter and is advanced by ``tick(dt)``, so the live window and
the offline demo recorder share every pixel. Coordinates are logical pixels in the
view's own box (``size()``); the pill cluster is centred at the top.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QRadialGradient, QRegion

from .model import BUTTON_LABELS, HudModel
from .spring import Spring, Tween, lerp
from . import theme as th

MARGIN = 26          # room for the shadow around everything
PILL_H = 48.0
ORB_D = 48.0         # the orb and the ring around it
ORB_R = 17.5
CHIP_H = 40.0
MIN_PILL, MAX_PILL = 210.0, 600.0
PANEL_W = 392.0
PAD = 20.0           # inside the panel
WARN_H = 28.0
GAP = 8.0
STEP_H = 28.0
FIELD_H = 40.0
STEER_HINT = "Steer Jester, like “use the cheaper one”"
BOX_W = MAX_PILL + 2 * MARGIN
BOX_H = MARGIN + PILL_H + GAP + 2 * (WARN_H + 6) + 610 + MARGIN


def _c(hex_or_rgba: Any, alpha: float | None = None) -> QColor:
    c = QColor(*hex_or_rgba) if isinstance(hex_or_rgba, tuple) else QColor(hex_or_rgba)
    if alpha is not None:
        c.setAlphaF(max(0.0, min(1.0, c.alphaF() * alpha)))
    return c


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor.fromRgbF(lerp(a.redF(), b.redF(), t), lerp(a.greenF(), b.greenF(), t),
                           lerp(a.blueF(), b.blueF(), t), lerp(a.alphaF(), b.alphaF(), t))


def font(px: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    from ..look import font as made
    return made(px, weight)


def surface(solid: float = 1.0) -> QColor:
    c = QColor(th.SURFACE)
    c.setAlphaF(solid)
    return c


def paint_surface(p: QPainter, rect: QRectF, radius: float, solid: float = 1.0) -> None:
    """The pill's and the panel's surface: near-black, a thin light border and a soft shadow, so it stands on any screen."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    for i in range(7):
        g = rect.adjusted(-i * 1.6, -i * 1.2 + 3, i * 1.6, i * 1.6 + 4)
        sp = QPainterPath()
        sp.addRoundedRect(g, radius + i * 1.6, radius + i * 1.6)
        p.fillPath(sp if solid >= 1 else sp.subtracted(path), QColor(0, 0, 0, round(15 * (1 - i / 7))))
    p.fillPath(path, surface(solid))
    p.setPen(QPen(_c(th.BORDER), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


class HudView:
    def __init__(self, reduce_motion: bool = False) -> None:
        self.model = HudModel()
        self.reduce_motion = reduce_motion
        self.on_button: Callable[[str, bool], None] = lambda name, auto: None
        self.on_hidden: Callable[[], None] = lambda: None
        self.hover: str | None = None            # hit-test key under the mouse
        self.pressed: str | None = None
        self.task_count = 0
        self.expanded = False
        self.live_field = False                  # a real QLineEdit draws the steering text
        self.steer_text = ""
        self.typing = False                      # the keyboard is in the steering box
        self.t = 0.0

        self.appear = Spring(0.0, 220, 22)
        self.pill_w = Spring(MIN_PILL, 300, 28)
        self.orb_scale = Spring(1.0, 420, 16)
        self.panel = Spring(0.0, 260, 26)
        self.warn = Spring(0.0, 260, 24)
        self.mic = Spring(0.0, 260, 24)
        self.mic_text = self._mic_shown = ""
        self.level = Spring(0.0, 500, 30)
        self.text_fade = Tween(0.09)
        self.color_fade = Tween(0.28)
        self.check = Tween(0.45)
        self.ring_t = 0.0                        # seconds spent in approval
        self.done_t = 0.0
        self.old_text = ""
        self.color_from = _c(th.STATE_COLORS["hidden"])
        self.color_to = _c(th.STATE_COLORS["hidden"])
        self._rects: dict[str, QRectF] = {}
        self.scale, self.solid, self.orb, self.speed = 1.0, 1.0, "orb", 1.0     # Settings, Appearance
        self.up = False                          # the pill sits low: its panel opens upwards
        self._approval_fired = False
        self._hidden_fired = True
        self._f_text = font(15, QFont.Weight.Medium)
        self._f_chip = font(14, QFont.Weight.Medium)
        self._f_white = font(14, QFont.Weight.DemiBold)
        self._f_small = font(13, QFont.Weight.Medium)
        self._f_label = font(13)
        self._f_body = font(14)
        self._f_strong = font(14, QFont.Weight.Medium)
        self._apply_motion()

    # ------------------------------------------------------------ state in

    def set_reduce_motion(self, on: bool) -> None:
        self.reduce_motion = on
        self._apply_motion()

    def _apply_motion(self) -> None:
        for s in (self.appear, self.pill_w, self.orb_scale, self.panel, self.warn):
            s.snap = self.reduce_motion

    def size(self) -> tuple[float, float]:
        return BOX_W * self.scale, BOX_H * self.scale

    def style(self, a: dict[str, Any]) -> None:
        """[appearance] in config.toml."""
        self.scale = min(2.0, max(0.8, float(a.get("size") or 100) / 100))
        self.solid = min(1.0, max(0.85, float(a.get("opacity") or 100) / 100))
        self.speed = min(2.0, max(0.5, float(a.get("speed") or 100) / 100))
        self.orb = str(a.get("orb") or "orb")
        self.up = str(a.get("position") or "top").startswith("bottom")

    def update(self, doc: dict[str, Any]) -> None:
        prev = self.model
        m = HudModel.from_doc(doc, prev)
        if m.state != prev.state:
            self.color_from = self._color()
            self.color_to = _c(th.STATE_COLORS[m.state])
            self.color_fade.restart()
            self.orb_scale.kick(2.2)
            if m.state == "done":
                self.check.restart()
            if m.state == "approval":
                self.ring_t, self._approval_fired = 0.0, False
        elif m.state == "approval" and (m.approval or {}).get("request_id") != (prev.approval or {}).get("request_id"):
            self.ring_t, self._approval_fired = 0.0, False
        if m.state != prev.state or m.auto_hide_ms != prev.auto_hide_ms:
            self.done_t = 0.0
        first = prev.state == "hidden" and m.state != "hidden"
        if m.pill_text != prev.pill_text:
            self.old_text = prev.pill_text if prev.state != "hidden" else ""
            self.text_fade.restart()
        self.model = m
        if m.state == "hidden":
            self.appear.set(0.0)
            self.expanded = False
        else:
            self.appear.set(1.0, now=first)
            self._hidden_fired = False
        self.warn.set(1.0 if m.warning else 0.0)
        self.mic.set(1.0 if self.mic_text else 0.0)
        self.level.set(m.level)
        if first or self.reduce_motion:
            self.text_fade.tick(self.text_fade.duration)
            self.color_fade.tick(self.color_fade.duration)
        if first or m.pill_text != prev.pill_text or m.buttons != prev.buttons or m.state != prev.state:
            self.pill_w.set(self._pill_width(m), now=first)

    def set_mic(self, text: str) -> None:
        """The line that says who gets what you say, for as long as that is so ("" = nobody)."""
        self.mic_text = text
        if text:
            self._mic_shown = text       # stays readable while the line fades out
        self.mic.set(1.0 if text else 0.0)

    def toggle_panel(self) -> None:
        self.expanded = not self.expanded

    @property
    def animating(self) -> bool:
        m = self.model.state
        springs = (self.appear, self.pill_w, self.orb_scale, self.panel, self.warn, self.mic, self.level)
        if any(not s.settled for s in springs):
            return True
        if not (self.text_fade.done and self.color_fade.done and self.check.done):
            return True
        if m in ("listening", "thinking", "acting", "pointing", "approval") or (m != "hidden" and self.model.auto_hide_ms):
            return True
        return self.expanded and any(s.get("status") == "running" for s in self.model.steps)

    @property
    def only_orb(self) -> bool:
        """Nothing moves but the orb (thinking, acting, listening): the rest of the last picture is still right."""
        return (self.model.state in ("listening", "thinking", "acting", "pointing") and "orb" in self._rects
                and self.panel.value == self.panel.target == 0 and self.text_fade.done and self.color_fade.done
                and all(s.settled for s in (self.appear, self.pill_w, self.orb_scale, self.warn, self.mic)))

    def orb_rect(self) -> QRect:
        """All that the orb, its ring and the number on it can touch. The words start further to the right."""
        return self._scaled(self._rects["orb"].adjusted(-4, -4, 4, 4)).toAlignedRect()

    # ------------------------------------------------------------ time

    def tick(self, dt: float) -> None:
        real, dt = dt, dt * self.speed               # your time to answer never runs faster
        self.t += dt
        self.panel.set(1.0 if self.expanded and self.model.state != "hidden" else 0.0)
        for s in (self.appear, self.pill_w, self.orb_scale, self.panel, self.warn, self.mic, self.level):
            s.tick(dt)
        self.text_fade.tick(dt)
        self.color_fade.tick(dt)
        self.check.tick(dt)
        m = self.model
        if m.state == "approval":
            self.ring_t += real
            if self.ring_t >= m.approval_timeout_s and not self._approval_fired:
                self._approval_fired = True
                self.on_button("cancel", True)       # silence means no
        if m.state != "hidden" and m.auto_hide_ms:
            self.done_t += real
            if self.done_t * 1000 >= m.auto_hide_ms and self.appear.target > 0:
                self.appear.set(0.0)
                self.expanded = False
        if self.appear.target == 0 and self.appear.value < 0.02 and not self._hidden_fired:
            self._hidden_fired = True
            self.on_hidden()

    # ------------------------------------------------------------ layout

    def _color(self) -> QColor:
        return _mix(self.color_from, self.color_to, self.color_fade.eased)

    def _buttons_w(self, m: HudModel) -> float:
        fm = QFontMetricsF(self._f_chip)
        w = 0.0
        for b in m.buttons:
            w += self._chip_w(b, fm) + 6
        return w

    def _chip_w(self, name: str, fm: QFontMetricsF) -> float:
        extra = 18 if name == "stop" else 0
        return fm.horizontalAdvance(BUTTON_LABELS[name]) + 32 + extra

    def _left_text(self) -> str:
        """The seconds left to answer, next to the question."""
        if self.model.state != "approval":
            return ""
        return f"{max(0, math.ceil(self.model.approval_timeout_s - self.ring_t))} s"

    def _left_w(self) -> float:
        return QFontMetricsF(self._f_chip).horizontalAdvance("00 s") + 8 if self.model.state == "approval" else 0.0

    def _pill_width(self, m: HudModel) -> float:
        text_w = QFontMetricsF(self._f_text).horizontalAdvance(m.pill_text)
        left = QFontMetricsF(self._f_chip).horizontalAdvance("00 s") + 8 if m.state == "approval" else 0.0
        w = ORB_D + 10 + text_w + 30 + left + self._buttons_w(m) + 6
        return max(MIN_PILL, min(MAX_PILL, w))

    def _layout(self) -> dict[str, QRectF]:
        a = self.appear.value
        cx = BOX_W / 2
        up = self.up
        top = BOX_H - MARGIN - PILL_H + (1 - a) * 14 if up else MARGIN + (1 - a) * -14
        w = self.pill_w.value
        pill = QRectF(cx - w / 2, top, w, PILL_H)
        r: dict[str, QRectF] = {"pill": pill}
        r["orb"] = QRectF(pill.left(), pill.center().y() - ORB_D / 2, ORB_D, ORB_D)
        fm = QFontMetricsF(self._f_chip)
        x = pill.right() - 4
        for b in reversed(self.model.buttons):
            cw = self._chip_w(b, fm)
            x -= cw
            r["btn:" + b] = QRectF(x, pill.center().y() - CHIP_H / 2, cw, CHIP_H)
            x -= 4
        x -= 6 + self._left_w()
        r["left"] = QRectF(x, pill.top(), self._left_w(), PILL_H)
        r["text"] = QRectF(pill.left() + ORB_D + 6, pill.top(), max(0.0, x - pill.left() - ORB_D - 6 - 20), PILL_H)
        r["chevron"] = QRectF(r["text"].right() + 2, pill.center().y() - 8, 16, 16)
        y = pill.top() - GAP if up else pill.bottom() + GAP      # the next edge, going away from the pill
        side = -1 if up else 1
        wv = self.warn.value
        if wv > 0.01:
            ww = QFontMetricsF(self._f_small).horizontalAdvance(self.model.warning or " ") + 46
            r["warning"] = QRectF(cx - ww / 2, y - (WARN_H if up else 0), ww, WARN_H)
            y += side * (WARN_H + 6) * wv
        mv = self.mic.value
        if mv > 0.01:
            mw = QFontMetricsF(self._f_small).horizontalAdvance(self._mic_shown) + 46
            r["mic"] = QRectF(cx - mw / 2, y - (WARN_H if up else 0), mw, WARN_H)
            y += side * (WARN_H + 6) * mv
        pw = max(PANEL_W, w)
        ph = self._panel_content_h() * self.panel.value
        r["panel"] = QRectF(cx - pw / 2, y - (ph if up else 0), pw, ph)
        return r

    def _panel_content_h(self) -> float:
        n = max(1, len(self.model.steps))
        ran = self._models_h()
        return (PAD + 20 + self._task_h() + 16 + 20 + n * STEP_H + 12 + (20 + ran + 12 if ran else 0)
                + 1 + 14 + 20 + 8 + 4 + 8 + 20 + 18 + FIELD_H + PAD)

    def _task_h(self) -> float:
        fm = QFontMetricsF(self._f_strong)
        w = max(PANEL_W, self.pill_w.value) - 2 * PAD
        return 20.0 if fm.horizontalAdvance(self.model.task or "—") <= w else 40.0

    def _models_h(self) -> float:
        """Height of the "models used" lines (0 while a task runs)."""
        if not self.model.models:
            return 0.0
        fm = QFontMetricsF(self._f_small)
        w = max(PANEL_W, self.pill_w.value) - 2 * PAD
        return min(150.0, fm.boundingRect(QRectF(0, 0, w, 1e4), Qt.TextFlag.TextWordWrap,
                                          "\n".join(self.model.models)).height() + 2)

    def hit(self, x: float, y: float) -> str | None:
        if self.model.state == "hidden" or self.appear.value < 0.5:
            return None
        pt = QPointF(x / self.scale, y / self.scale)
        r = self._rects or self._layout()
        for k, rect in r.items():
            if k.startswith("btn:") and rect.contains(pt):
                return k
        for k in ("field", "send"):
            if k in r and self.panel.value > 0.9 and r[k].contains(pt):
                return k
        if self.task_count and r["orb"].contains(pt):
            return "btn:tasks"
        if r["orb"].contains(pt) or r["pill"].contains(pt):
            return "pill"
        if r.get("panel") and r["panel"].height() > 4 and r["panel"].contains(pt):
            return "panel"
        if any(k in r and r[k].contains(pt) for k in ("warning", "mic")):
            return "pill"
        return None

    def input_rects(self) -> list[QRect]:
        """Where the HUD takes clicks; everywhere else clicks fall through."""
        if self.appear.value <= 0.05:
            return []
        r = self._rects or self._layout()
        return [self._scaled(r[k].adjusted(-2, -2, 2, 2)).toAlignedRect() for k in ("pill", "orb", "warning", "mic", "panel")
                if k in r and r[k].height() > 1]

    def _scaled(self, r: QRectF) -> QRectF:
        k = self.scale
        return QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k)

    def input_region(self) -> QRegion:
        reg = QRegion()
        for rect in self.input_rects():
            reg = reg.united(QRegion(rect))
        return reg

    def card_anchor(self, ox: float, oy: float) -> tuple[float, float, float]:
        """Where the reply card hangs, for a view drawn at (ox, oy): (centre x, top below, bottom above)."""
        r = self._rects or self._layout()
        parts = [r[k] for k in ("pill", "warning", "mic", "panel") if k in r and r[k].height() > 1]
        k = self.scale
        bottom, top = max(q.bottom() for q in parts), min(q.top() for q in parts)
        return ox + r["pill"].center().x() * k, oy + bottom * k + 10, oy + top * k - 10

    def field_rect(self) -> QRectF | None:
        r = self._rects
        return self._scaled(r["field"]) if "field" in r and self.panel.value > 0.98 else None

    # ------------------------------------------------------------ paint

    def paint(self, p: QPainter, orb: bool = False) -> None:
        """`orb`: only that part is painted anew (see only_orb)."""
        a = self.appear.value
        if not orb:
            self._rects = self._layout()
        if a < 0.01:
            return
        p.save()
        p.scale(self.scale, self.scale)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(min(1.0, a))
        r = self._rects
        if orb:
            paint_surface(p, r["pill"], PILL_H / 2, self.solid)
            self._paint_orb(p, r["orb"])
            p.restore()
            return
        if r["panel"].height() > 2:
            self._paint_panel(p, r["panel"])
        if "warning" in r:
            self._paint_warning(p, r["warning"])
        if "mic" in r:
            self._paint_mic(p, r["mic"])
        self._paint_pill(p, r)
        p.restore()

    # ---- pill

    def _paint_pill(self, p: QPainter, r: dict[str, QRectF]) -> None:
        paint_surface(p, r["pill"], PILL_H / 2, self.solid)
        self._paint_text(p, r["text"])
        self._paint_chevron(p, r["chevron"])
        if left := self._left_text():
            p.setFont(self._f_chip)
            p.setPen(QColor(th.WARN))
            p.drawText(r["left"], Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, left)
        for k, rect in r.items():
            if k.startswith("btn:"):
                self._paint_chip(p, k[4:], rect)
        self._paint_orb(p, r["orb"])

    def _paint_text(self, p: QPainter, rect: QRectF) -> None:
        p.save()
        p.setClipRect(rect.adjusted(-2, 0, 0, 0))
        p.setFont(self._f_text)
        fm = QFontMetricsF(self._f_text)
        f = self.text_fade.eased
        slide = 0.0 if self.reduce_motion else 7.0
        if self.old_text and f < 1:
            p.setPen(_c(th.TEXT, 1 - f))
            p.drawText(rect.translated(0, -slide * f), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(self.old_text, Qt.TextElideMode.ElideRight, rect.width()))
        p.setPen(_c(th.TEXT, f))
        p.drawText(rect.translated(0, slide * (1 - f)), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(self.model.pill_text, Qt.TextElideMode.ElideRight, rect.width()))
        p.restore()

    def _paint_chevron(self, p: QPainter, rect: QRectF) -> None:
        c = rect.center()
        o = self.panel.value
        p.save()
        p.translate(c)
        p.rotate(180 * o)
        pen = QPen(QColor(th.TEXT if self.hover == "pill" else th.NAV), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        path = QPainterPath(QPointF(-4, -2))
        path.lineTo(0, 2)
        path.lineTo(4, -2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.restore()

    def _paint_chip(self, p: QPainter, name: str, rect: QRectF) -> None:
        key = "btn:" + name
        hover = self.hover == key
        path = QPainterPath()
        path.addRoundedRect(rect, CHIP_H / 2, CHIP_H / 2)
        white = name == "approve"
        fill = QColor(th.WHITE if white else th.HOVER if hover else th.CHIP)
        if white and hover:
            fill = QColor("#e6e6e6")
        if self.pressed == key:
            fill = fill.darker(115)
        p.fillPath(path, fill)
        p.setFont(self._f_white if white else self._f_chip)
        x = rect.left() + 16
        if name == "stop":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(th.BAD))
            p.drawRoundedRect(QRectF(x, rect.center().y() - 5, 10, 10), 2, 2)
            x += 18
        p.setPen(QColor(th.BG if white else th.TEXT))
        p.drawText(QRectF(x, rect.top(), rect.right() - x - 4, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, BUTTON_LABELS[name])

    # ---- orb

    def _paint_orb(self, p: QPainter, rect: QRectF) -> None:
        """One orb: silver while Jester works, amber when it needs you, green when done, red when something is wrong.
        What it is doing is the dark sign on it, how that moves, and the ring around it."""
        m = self.model
        col = self._color()
        s = self.orb_scale.value
        if m.state == "listening" and not self.reduce_motion:
            s *= 1 + 0.05 * self.level.value
        c = rect.center()
        rad = ORB_R * s * (0.72 if self.orb == "dot" else 1.0)
        p.save()
        if m.state in ("approval", "paused", "done", "error"):
            body: Any = col
        else:
            body = QRadialGradient(QPointF(c.x() - rad * 0.28, c.y() - rad * 0.44), rad * 1.7)
            body.setColorAt(0, QColor(th.SILVER[0]))
            body.setColorAt(1, _mix(col, QColor(th.SILVER[1]), self.color_fade.eased))
        self._ink_color = th.BG
        if self.orb == "ring":                       # the same signs, light on dark, inside a ring
            self._ink_color = col.name() if m.state in ("approval", "paused", "done", "error") else th.TEXT
            p.setPen(QPen(QColor(self._ink_color), 1.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, rad - 0.9, rad - 0.9)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(body)
            p.drawEllipse(c, rad, rad)
        getattr(self, "_glyph_" + m.state, lambda *a: None)(p, c, rad / ORB_R)
        if self.task_count:
            self._paint_queue_badge(p, QPointF(c.x() + 15, c.y() + 15), self.task_count)
        if m.queue and m.state != "hidden":
            self._paint_queue_badge(p, QPointF(c.x() + 15, c.y() - 15), len(m.queue))
        p.restore()

    def _paint_queue_badge(self, p: QPainter, c: QPointF, n: int) -> None:
        """How many tasks are waiting their turn."""
        p.setPen(QPen(_c(th.WHITE), 1.2))
        p.setBrush(QColor(th.BG))
        p.drawEllipse(c, 9, 9)
        p.setFont(font(11, QFont.Weight.DemiBold))
        p.setPen(QColor(th.TEXT))
        p.drawText(QRectF(c.x() - 9, c.y() - 9, 18, 18), Qt.AlignmentFlag.AlignCenter, str(n) if n < 10 else "9+")

    _ink_color = th.BG

    def _ink(self, width: float, color: str = "") -> QPen:
        pen = QPen(QColor(color or self._ink_color), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def _dot(self, p: QPainter, x: float, y: float, r: float) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._ink_color))
        p.drawEllipse(QPointF(x, y), r, r)

    @staticmethod
    def _ring(p: QPainter, c: QPointF, color: str, start: float, part: float) -> None:
        """A thin ring around the orb: `part` of it bright, from `start` degrees clockwise from the top."""
        box = QRectF(c.x() - 21, c.y() - 21, 42, 42)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_c(color, 0.22), 2.0))
        p.drawEllipse(box)
        pen = QPen(QColor(color), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(box, round((90 - start) * 16), round(-360 * 16 * part))

    def _glyph_ready(self, p: QPainter, c: QPointF, k: float) -> None:
        """Waiting for you: one dot, at rest."""
        self._dot(p, c.x(), c.y(), 4 * k)

    def _glyph_listening(self, p: QPainter, c: QPointF, k: float) -> None:
        """Bars that rise and fall with your voice."""
        p.setPen(self._ink(2.6 * k))
        for i, h in enumerate((2.5, 5.0, 8.0, 5.0, 2.5)):
            if not self.reduce_motion:
                phase = math.sin(self.t * 9 + i * 1.7) * 0.5 + 0.5
                h *= 0.55 + 0.75 * self.level.value * (0.6 + 0.4 * phase) + 0.15 * phase
            x = c.x() + (i - 2) * 4.3 * k
            p.drawLine(QPointF(x, c.y() - h * k), QPointF(x, c.y() + h * k))

    def _glyph_thinking(self, p: QPainter, c: QPointF, k: float) -> None:
        """Jester juggles: three balls going round."""
        spin = 0.0 if self.reduce_motion else self.t * 2 * math.pi / 1.6
        for i in range(3):
            a = spin - math.pi / 2 + i * 2 * math.pi / 3
            self._dot(p, c.x() + math.cos(a) * 7 * k, c.y() + math.sin(a) * 7 * k, 3.2 * k)

    def _glyph_acting(self, p: QPainter, c: QPointF, k: float) -> None:
        """A pointer, and a ring that runs around the orb."""
        path = QPainterPath(QPointF(c.x() - 5 * k, c.y() - 7.5 * k))
        for x, y in ((7.5, -1.3), (2.1, 0.4), (-0.3, 5.6)):
            path.lineTo(c.x() + x * k, c.y() + y * k)
        path.closeSubpath()
        p.setPen(self._ink(1.6 * k))
        p.setBrush(QColor(self._ink_color))
        p.drawPath(path)
        self._ring(p, c, th.TEXT, 0.0 if self.reduce_motion else self.t * 360 / 1.1 % 360, 0.28)

    def _glyph_pointing(self, p: QPainter, c: QPointF, k: float) -> None:
        """Cross-hairs, and one slow pulse outwards."""
        p.setPen(self._ink(2.2 * k))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, 6.4 * k, 6.4 * k)
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            p.drawLine(QPointF(c.x() + dx * 7 * k, c.y() + dy * 7 * k), QPointF(c.x() + dx * 10.4 * k, c.y() + dy * 10.4 * k))
        self._dot(p, c.x(), c.y(), 1.8 * k)
        beat = 0.5 if self.reduce_motion else self.t / 1.4 % 1
        rr = 21.0 if self.reduce_motion else 18 + 5 * (1 - (1 - beat) ** 3)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_c(th.TEXT, 1 - beat), 2.0))
        p.drawEllipse(c, rr, rr)

    def _glyph_approval(self, p: QPainter, c: QPointF, k: float) -> None:
        """A question mark, and a ring that empties while you can still answer."""
        path = QPainterPath(QPointF(c.x() - 3.6 * k, c.y() - 3.4 * k))
        path.cubicTo(QPointF(c.x() - 3.4 * k, c.y() - 8.6 * k), QPointF(c.x() + 4.2 * k, c.y() - 8.2 * k),
                     QPointF(c.x() + 3.7 * k, c.y() - 3.2 * k))
        path.cubicTo(QPointF(c.x() + 3.3 * k, c.y() - 0.7 * k), QPointF(c.x(), c.y() - 0.6 * k),
                     QPointF(c.x(), c.y() + 2.6 * k))
        p.setPen(self._ink(2.6 * k))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        self._dot(p, c.x(), c.y() + 7 * k, 1.7 * k)
        self._ring(p, c, th.WARN, 0.0, max(0.0, 1 - self.ring_t / self.model.approval_timeout_s))

    def _glyph_paused(self, p: QPainter, c: QPointF, k: float) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(th.BG))
        for x in (-5.6, 1.8):
            p.drawRoundedRect(QRectF(c.x() + x * k, c.y() - 7 * k, 3.8 * k, 14 * k), 1.6, 1.6)

    def _glyph_done(self, p: QPainter, c: QPointF, k: float) -> None:
        path = QPainterPath(QPointF(c.x() - 7 * k, c.y() + 0.5 * k))
        path.lineTo(c.x() - 2.2 * k, c.y() + 5.1 * k)
        path.lineTo(c.x() + 6.8 * k, c.y() - 4.5 * k)
        prog = 1.0 if self.reduce_motion else self.check.eased
        pen = self._ink(2.8 * k)
        if prog < 1:
            pen.setDashPattern([path.length() * prog / (2.8 * k), 1000])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _glyph_error(self, p: QPainter, c: QPointF, k: float) -> None:
        p.setPen(self._ink(3.0 * k))
        p.drawLine(QPointF(c.x(), c.y() - 7.6 * k), QPointF(c.x(), c.y() + 1.4 * k))
        self._dot(p, c.x(), c.y() + 7 * k, 1.8 * k)

    # ---- the lines under the pill

    def _paint_line(self, p: QPainter, rect: QRectF, sign: str, text: str, color: str, alpha: float) -> None:
        from ..look import draw_icon

        p.save()
        p.setOpacity(p.opacity() * alpha)
        path = QPainterPath()
        path.addRoundedRect(rect, WARN_H / 2, WARN_H / 2)
        p.fillPath(path, surface(self.solid))
        p.setPen(QPen(_c(color, 0.45), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        draw_icon(p, sign, QRectF(rect.left() + 10, rect.center().y() - 8, 16, 16), color)
        p.setFont(self._f_small)
        p.setPen(QColor(color))
        p.drawText(QRectF(rect.left() + 32, rect.top(), rect.width() - 36, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        p.restore()

    def _paint_warning(self, p: QPainter, rect: QRectF) -> None:
        self._paint_line(p, rect, "triangle-alert", self.model.warning, th.WARN, self.warn.value)

    def _paint_mic(self, p: QPainter, rect: QRectF) -> None:
        """"Audio goes to …": the same line as a warning, without its colour."""
        self._paint_line(p, rect, "mic", self._mic_shown, th.TEXT, self.mic.value)

    # ---- panel

    def _paint_panel(self, p: QPainter, rect: QRectF) -> None:
        m = self.model
        o = self.panel.value
        full = QRectF(rect.left(), rect.top(), rect.width(), self._panel_content_h())
        p.save()
        p.setOpacity(p.opacity() * min(1.0, o * 1.4))
        paint_surface(p, rect, 20, self.solid)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 20, 20)
        p.setClipPath(clip)
        x, w = full.left() + PAD, full.width() - 2 * PAD
        y = full.top() + PAD
        left = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight

        def write(text: str, yy: float, f: QFont, color: str, align: Qt.AlignmentFlag = left) -> None:
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(QRectF(x, yy, w, 20), align, text)

        write("Task", y, self._f_label, th.SUPPORT)
        y += 20
        th_ = self._task_h()
        fm = QFontMetricsF(self._f_strong)
        task = m.task or "—"
        if fm.horizontalAdvance(task) > w * 1.9:
            task = fm.elidedText(task, Qt.TextElideMode.ElideRight, w * 1.9)
        p.setFont(self._f_strong)
        p.setPen(QColor(th.TEXT))
        p.drawText(QRectF(x, y, w, th_), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop, task)
        y += th_ + 16
        write("Steps", y, self._f_label, th.SUPPORT)
        y += 20
        for s in m.steps or [{"text": "Nothing yet", "status": "skipped"}]:
            self._paint_step(p, QRectF(x, y, w, STEP_H), s)
            y += STEP_H
        y += 12
        ran = self._models_h()
        if ran:
            write("Models used", y, self._f_label, th.SUPPORT)
            y += 20
            p.setFont(self._f_small)
            p.setPen(QColor(th.TEXT))
            p.drawText(QRectF(x, y + 2, w, ran), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop,
                       "\n".join(m.models))
            y += ran + 12
        p.fillRect(QRectF(x, y, w, 1), _c(th.LINE))
        y += 1 + 14
        # the model, then what this task cost against its limit
        room = w - QFontMetricsF(self._f_body).horizontalAdvance(m.tokens_text) - 12
        write(QFontMetricsF(self._f_strong).elidedText(m.model or "No model yet", Qt.TextElideMode.ElideRight, room), y,
              self._f_strong, th.TEXT)
        write(m.tokens_text, y, self._f_body, th.SUPPORT, right)
        y += 20 + 8
        frac = 0.0 if m.cost_usd is None else min(1.0, m.cost_usd / max(m.cost_limit_usd or 0, 1e-9)) if m.cost_limit_usd else 0.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(th.CHIP))
        p.drawRoundedRect(QRectF(x, y, w, 4), 2, 2)
        if frac > 0:
            p.setBrush(QColor(th.WHITE if frac < 0.6 else th.WARN if frac < 0.9 else th.BAD))
            p.drawRoundedRect(QRectF(x, y, max(4.0, w * frac), 4), 2, 2)
        y += 4 + 8
        write(m.cost_text[0].upper() + m.cost_text[1:] + ("" if m.cost_usd is None else " spent"), y, self._f_body, th.TEXT)
        write("No limit" if m.cost_limit_usd is None else f"Limit ${m.cost_limit_usd:.2f}" if m.cost_limit_usd else "Free models only", y, self._f_body, th.SUPPORT, right)
        y += 20 + 18
        # what you type to steer it, and the button that sends it
        send = QRectF(x + w - FIELD_H, y, FIELD_H, FIELD_H)
        field = QRectF(x, y, w - FIELD_H - 8, FIELD_H)
        self._rects["field"], self._rects["send"] = field, send
        fp = QPainterPath()
        fp.addRoundedRect(field, 10, 10)
        p.fillPath(fp, QColor(th.SELECTED if self.hover == "field" else th.SURFACE))
        p.setPen(QPen(QColor(th.WHITE) if self.typing else _c(th.BORDER), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(fp)
        if not self.live_field:
            p.setFont(self._f_body)
            p.setPen(QColor(th.TEXT if self.steer_text else th.MUTED))
            p.drawText(field.adjusted(14, 0, -8, 0), left, self.steer_text or STEER_HINT)
        sp = QPainterPath()
        sp.addRoundedRect(send, 10, 10)
        p.fillPath(sp, QColor("#e6e6e6" if self.hover == "send" else th.WHITE))
        pen = self._ink(1.6, th.BG)
        p.setPen(pen)
        kc = send.center()
        ret = QPainterPath(QPointF(kc.x() + 6, kc.y() - 6))
        ret.lineTo(kc.x() + 6, kc.y() + 1)
        ret.lineTo(kc.x() - 6, kc.y() + 1)
        p.drawPath(ret)
        for dy in (-3, 5):
            p.drawLine(QPointF(kc.x() - 6, kc.y() + 1), QPointF(kc.x() - 2, kc.y() + dy))
        p.restore()

    def _paint_step(self, p: QPainter, rect: QRectF, s: dict[str, str]) -> None:
        status = s.get("status", "done")
        c = QPointF(rect.left() + 7, rect.center().y())
        if status == "done":
            pen = QPen(QColor(th.STATE_COLORS["done"]), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(c.x() - 4, c.y()))
            path.lineTo(c.x() - 1.2, c.y() + 3)
            path.lineTo(c.x() + 4.5, c.y() - 3.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        elif status == "running":
            col = QColor(th.TEXT)
            p.setPen(QPen(_c(col, 0.25), 1.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, 5, 5)
            pen = QPen(col, 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            start = 90 if self.reduce_motion else int(-self.t * 400) % 360
            p.drawArc(QRectF(c.x() - 5, c.y() - 5, 10, 10), start * 16, 110 * 16)
        elif status == "failed":
            pen = QPen(QColor(th.STATE_COLORS["error"]), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(c.x() - 3.5, c.y() - 3.5), QPointF(c.x() + 3.5, c.y() + 3.5))
            p.drawLine(QPointF(c.x() + 3.5, c.y() - 3.5), QPointF(c.x() - 3.5, c.y() + 3.5))
        else:
            p.setPen(QPen(QColor(th.MUTED), 1.8))
            p.drawLine(QPointF(c.x() - 3.5, c.y()), QPointF(c.x() + 3.5, c.y()))
        p.setFont(self._f_strong if status == "running" else self._f_body)
        p.setPen(QColor(th.TEXT if status == "running" else th.SUPPORT))
        fm = QFontMetricsF(self._f_body)
        p.drawText(QRectF(rect.left() + 26, rect.top(), rect.width() - 26, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(s.get("text") or "…", Qt.TextElideMode.ElideRight, rect.width() - 26))
