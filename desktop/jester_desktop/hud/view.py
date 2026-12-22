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
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QRadialGradient, QRegion)

from .model import BUTTON_LABELS, HudModel
from .spring import Spring, Tween, lerp
from .theme import BALLS, FONT_FAMILIES, STATE_COLORS, Theme, theme

MARGIN = 26          # room for the shadow around everything
PILL_H = 40.0
ORB_D = 46.0
CHIP_H = 28.0
MIN_PILL, MAX_PILL = 210.0, 500.0
PANEL_W = 392.0
WARN_H = 24.0
GAP = 8.0
STEP_H = 22.0
BOX_W = MAX_PILL + 2 * MARGIN
BOX_H = MARGIN + PILL_H + GAP + 2 * (WARN_H + 6) + 530 + MARGIN


def _c(hex_or_rgba: Any, alpha: float | None = None) -> QColor:
    c = QColor(*hex_or_rgba) if isinstance(hex_or_rgba, tuple) else QColor(hex_or_rgba)
    if alpha is not None:
        c.setAlphaF(max(0.0, min(1.0, c.alphaF() * alpha)))
    return c


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor.fromRgbF(lerp(a.redF(), b.redF(), t), lerp(a.greenF(), b.greenF(), t),
                           lerp(a.blueF(), b.blueF(), t), lerp(a.alphaF(), b.alphaF(), t))


def font(px: float, weight: QFont.Weight = QFont.Weight.Normal, spacing: float = 0.0) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPixelSize(max(1, round(px)))
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def paint_glass(p: QPainter, rect: QRectF, radius: float, th: Theme, backdrop: QImage | None = None) -> None:
    """Jester's frosted surface: layered shadow, blurred backdrop (or a denser tint), top highlight, hairline."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    for i in range(7):  # soft layered shadow
        g = rect.adjusted(-i * 1.6, -i * 1.2 + 3, i * 1.6, i * 1.6 + 4)
        sp = QPainterPath()
        sp.addRoundedRect(g, radius + i * 1.6, radius + i * 1.6)
        p.fillPath(sp, _c(th.shadow, 0.22 * (1 - i / 7)))
    p.save()
    p.setClipPath(path)
    if backdrop is not None:
        p.drawImage(QPointF(0, 0), backdrop)
        p.fillPath(path, _c(th.frost_tint))
        p.fillPath(path, _c(th.surface, 0.55))
    else:
        solid = QColor(*th.surface)
        solid.setAlpha(min(255, th.surface[3] + 70))
        p.fillPath(path, solid)
    hi = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(rect.height(), 44)))
    hi.setColorAt(0, _c(th.surface_hi))
    hi.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillPath(path, hi)
    p.restore()
    p.setPen(QPen(_c(th.border), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


class HudView:
    def __init__(self, dark: bool = True, reduce_motion: bool = False) -> None:
        self.theme: Theme = theme(dark)
        self.model = HudModel()
        self.reduce_motion = reduce_motion
        self.on_button: Callable[[str, bool], None] = lambda name, auto: None
        self.on_hidden: Callable[[], None] = lambda: None
        self.hover: str | None = None            # hit-test key under the mouse
        self.pressed: str | None = None
        self.expanded = False
        self.live_field = False                  # a real QLineEdit draws the steering text
        self.steer_text = ""
        self.backdrop: QImage | None = None      # blurred pixels behind the view, in view coords
        self.t = 0.0

        self.appear = Spring(0.0, 220, 22)
        self.pill_w = Spring(MIN_PILL, 300, 28)
        self.orb_scale = Spring(1.0, 420, 16)
        self.panel = Spring(0.0, 260, 26)
        self.warn = Spring(0.0, 260, 24)
        self.mic = Spring(0.0, 260, 24)
        self.mic_text = self._mic_shown = ""
        self.level = Spring(0.0, 500, 30)
        self.text_fade = Tween(0.22)
        self.color_fade = Tween(0.28)
        self.check = Tween(0.45)
        self.ring_t = 0.0                        # seconds spent in approval
        self.done_t = 0.0
        self.old_text = ""
        self.color_from = _c(STATE_COLORS["hidden"])
        self.color_to = _c(STATE_COLORS["hidden"])
        self._rects: dict[str, QRectF] = {}
        self._approval_fired = False
        self._hidden_fired = True
        self._f_text = font(13.5, QFont.Weight.Medium)
        self._f_chip = font(12.5, QFont.Weight.DemiBold)
        self._f_small = font(11.5, QFont.Weight.Medium)
        self._f_label = font(10, QFont.Weight.Bold, 0.8)
        self._f_body = font(12.5)
        self._f_glyph = font(22, QFont.Weight.Black)
        self._apply_motion()

    # ------------------------------------------------------------ state in

    def set_theme(self, dark: bool) -> None:
        self.theme = theme(dark)

    def set_reduce_motion(self, on: bool) -> None:
        self.reduce_motion = on
        self._apply_motion()

    def _apply_motion(self) -> None:
        for s in (self.appear, self.pill_w, self.orb_scale, self.panel, self.warn):
            s.snap = self.reduce_motion

    def size(self) -> tuple[float, float]:
        return BOX_W, BOX_H

    def update(self, doc: dict[str, Any]) -> None:
        prev = self.model
        m = HudModel.from_doc(doc, prev)
        if m.state != prev.state:
            self.color_from = self._color()
            self.color_to = _c(STATE_COLORS[m.state])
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
        if m.pill_text != prev.pill_text:
            self.old_text = prev.pill_text if prev.state != "hidden" else ""
            self.text_fade.restart()
        self.model = m
        if m.state == "hidden":
            self.appear.set(0.0)
            self.expanded = False
        else:
            self.appear.set(1.0)
            self._hidden_fired = False
        self.warn.set(1.0 if m.warning else 0.0)
        self.mic.set(1.0 if self.mic_text else 0.0)
        self.level.set(m.level)
        self.pill_w.set(self._pill_width(m))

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
        if m in ("listening", "thinking", "acting", "approval") or (m != "hidden" and self.model.auto_hide_ms):
            return True
        return self.expanded and any(s.get("status") == "running" for s in self.model.steps)

    # ------------------------------------------------------------ time

    def tick(self, dt: float) -> None:
        self.t += dt
        self.panel.set(1.0 if self.expanded and self.model.state != "hidden" else 0.0)
        for s in (self.appear, self.pill_w, self.orb_scale, self.panel, self.warn, self.mic, self.level):
            s.tick(dt)
        self.text_fade.tick(dt)
        self.color_fade.tick(dt)
        self.check.tick(dt)
        m = self.model
        if m.state == "approval":
            self.ring_t += dt
            if self.ring_t >= m.approval_timeout_s and not self._approval_fired:
                self._approval_fired = True
                self.on_button("cancel", True)       # silence means no
        if m.state != "hidden" and m.auto_hide_ms:
            self.done_t += dt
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
        extra = 16 if name == "stop" else 0
        return fm.horizontalAdvance(BUTTON_LABELS[name]) + 24 + extra

    def _pill_width(self, m: HudModel) -> float:
        text_w = QFontMetricsF(self._f_text).horizontalAdvance(m.pill_text)
        w = ORB_D + 10 + text_w + 26 + self._buttons_w(m) + 6
        return max(MIN_PILL, min(MAX_PILL, w))

    def _layout(self) -> dict[str, QRectF]:
        a = self.appear.value
        cx = BOX_W / 2
        top = MARGIN + (1 - a) * -14
        w = self.pill_w.value
        pill = QRectF(cx - w / 2, top, w, PILL_H)
        r: dict[str, QRectF] = {"pill": pill}
        r["orb"] = QRectF(pill.left() - 3, pill.center().y() - ORB_D / 2, ORB_D, ORB_D)
        fm = QFontMetricsF(self._f_chip)
        x = pill.right() - 6
        for b in reversed(self.model.buttons):
            cw = self._chip_w(b, fm)
            x -= cw
            r["btn:" + b] = QRectF(x, pill.center().y() - CHIP_H / 2, cw, CHIP_H)
            x -= 6
        r["text"] = QRectF(pill.left() + ORB_D + 6, pill.top(), max(0.0, x - pill.left() - ORB_D - 6 - 18), PILL_H)
        r["chevron"] = QRectF(r["text"].right() + 2, pill.center().y() - 8, 16, 16)
        y = pill.bottom() + GAP
        wv = self.warn.value
        if wv > 0.01:
            ww = QFontMetricsF(self._f_small).horizontalAdvance(self.model.warning or " ") + 40
            r["warning"] = QRectF(cx - ww / 2, y, ww, WARN_H)
            y += (WARN_H + 6) * wv
        mv = self.mic.value
        if mv > 0.01:
            mw = QFontMetricsF(self._f_small).horizontalAdvance(self._mic_shown) + 40
            r["mic"] = QRectF(cx - mw / 2, y, mw, WARN_H)
            y += (WARN_H + 6) * mv
        pw = max(PANEL_W, w)
        r["panel"] = QRectF(cx - pw / 2, y, pw, self._panel_content_h() * self.panel.value)
        return r

    def _panel_content_h(self) -> float:
        n = max(1, len(self.model.steps))
        ran = self._models_h()
        return (14 + ran + 12 if ran else 0) + 14 + 14 + 38 + 8 + 14 + n * STEP_H + 12 + 1 + 12 + 18 + 4 + 18 + 8 + 4 + 14 + 32 + 14

    def _models_h(self) -> float:
        """Height of the "models used" lines (0 while a task runs)."""
        if not self.model.models:
            return 0.0
        fm = QFontMetricsF(self._f_small)
        w = max(PANEL_W, self.pill_w.value) - 32
        return min(150.0, fm.boundingRect(QRectF(0, 0, w, 1e4), Qt.TextFlag.TextWordWrap,
                                          "\n".join(self.model.models)).height() + 2)

    def hit(self, x: float, y: float) -> str | None:
        if self.model.state == "hidden" or self.appear.value < 0.5:
            return None
        pt = QPointF(x, y)
        r = self._rects or self._layout()
        for k, rect in r.items():
            if k.startswith("btn:") and rect.contains(pt):
                return k
        if "field" in r and self.panel.value > 0.9 and r["field"].contains(pt):
            return "field"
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
        return [r[k].adjusted(-2, -2, 2, 2).toAlignedRect() for k in ("pill", "orb", "warning", "mic", "panel")
                if k in r and r[k].height() > 1]

    def input_region(self) -> QRegion:
        reg = QRegion()
        for rect in self.input_rects():
            reg = reg.united(QRegion(rect))
        return reg

    def card_anchor(self, ox: float, oy: float) -> tuple[float, float, float]:
        """Where the reply card hangs, for a view drawn at (ox, oy): (centre x, top below, bottom above)."""
        r = self._rects or self._layout()
        parts = [r[k] for k in ("pill", "warning", "mic", "panel") if k in r and r[k].height() > 1]
        bottom = max(q.bottom() for q in parts)
        return ox + r["pill"].center().x(), oy + bottom + 10, oy + r["pill"].top() - 10

    def field_rect(self) -> QRectF | None:
        r = self._rects
        return r.get("field") if self.panel.value > 0.98 else None

    # ------------------------------------------------------------ paint

    def paint(self, p: QPainter) -> None:
        a = self.appear.value
        self._rects = self._layout()
        if a < 0.01:
            return
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(min(1.0, a))
        r = self._rects
        if r["panel"].height() > 2:
            self._paint_panel(p, r["panel"])
        if "warning" in r:
            self._paint_warning(p, r["warning"])
        if "mic" in r:
            self._paint_mic(p, r["mic"])
        self._paint_pill(p, r)
        p.restore()

    def _glass(self, p: QPainter, rect: QRectF, radius: float) -> None:
        paint_glass(p, rect, radius, self.theme, self.backdrop)

    # ---- pill

    def _paint_pill(self, p: QPainter, r: dict[str, QRectF]) -> None:
        pill = r["pill"]
        self._glass(p, pill, PILL_H / 2)
        col = self._color()
        glow = QRadialGradient(r["orb"].center(), 70)
        glow.setColorAt(0, _c(col, 0.28))
        glow.setColorAt(1, _c(col, 0.0))
        clip = QPainterPath()
        clip.addRoundedRect(pill, PILL_H / 2, PILL_H / 2)
        p.save()
        p.setClipPath(clip)
        p.fillRect(pill, glow)
        p.restore()
        self._paint_text(p, r["text"])
        self._paint_chevron(p, r["chevron"])
        for k, rect in r.items():
            if k.startswith("btn:"):
                self._paint_chip(p, k[4:], rect)
        self._paint_orb(p, r["orb"])

    def _paint_text(self, p: QPainter, rect: QRectF) -> None:
        th = self.theme
        p.save()
        p.setClipRect(rect.adjusted(-2, 0, 0, 0))
        p.setFont(self._f_text)
        fm = QFontMetricsF(self._f_text)
        f = self.text_fade.eased
        slide = 0.0 if self.reduce_motion else 7.0
        if self.old_text and f < 1:
            p.setPen(_c(th.text, 1 - f))
            p.drawText(rect.translated(0, -slide * f), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(self.old_text, Qt.TextElideMode.ElideRight, rect.width()))
        p.setPen(_c(th.text, f))
        p.drawText(rect.translated(0, slide * (1 - f)), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(self.model.pill_text, Qt.TextElideMode.ElideRight, rect.width()))
        p.restore()

    def _paint_chevron(self, p: QPainter, rect: QRectF) -> None:
        th = self.theme
        c = rect.center()
        o = self.panel.value
        p.save()
        p.translate(c)
        p.rotate(180 * o)
        pen = QPen(_c(th.text_dim, 0.9 if self.hover == "pill" else 0.6), 1.6)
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
        th = self.theme
        key = "btn:" + name
        hover = self.hover == key
        path = QPainterPath()
        path.addRoundedRect(rect, CHIP_H / 2, CHIP_H / 2)
        text_col = _c(th.text)
        if name == "approve":
            fill = _c(STATE_COLORS["approval"])
            if hover:
                fill = fill.lighter(112)
            text_col = QColor("#1A1205")
        elif name == "stop" and hover:
            fill = _c(STATE_COLORS["error"], 0.22)
        else:
            fill = _c(th.chip_hover if hover else th.chip)
        if self.pressed == key:
            fill = fill.darker(115)
        p.fillPath(path, fill)
        p.setFont(self._f_chip)
        x = rect.left() + 12
        if name == "stop":
            sq = QRectF(x, rect.center().y() - 5, 10, 10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_c(STATE_COLORS["error"]))
            p.drawRoundedRect(sq, 2.5, 2.5)
            x += 16
        p.setPen(text_col)
        p.drawText(QRectF(x, rect.top(), rect.right() - x - 10, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, BUTTON_LABELS[name])

    # ---- orb

    def _paint_orb(self, p: QPainter, rect: QRectF) -> None:
        m = self.model
        col = self._color()
        s = self.orb_scale.value
        lv = self.level.value
        if m.state == "listening" and not self.reduce_motion:
            s *= 1 + 0.07 * lv
        c = rect.center()
        rad = ORB_D / 2 * s
        p.save()
        # halo
        halo = QRadialGradient(c, rad * 1.9)
        halo.setColorAt(0.45, _c(col, 0.38))
        halo.setColorAt(1, _c(col, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, rad * 1.9, rad * 1.9)
        # body: a glossy bead
        body = QRadialGradient(QPointF(c.x() - rad * 0.35, c.y() - rad * 0.45), rad * 1.35)
        body.setColorAt(0, col.lighter(150))
        body.setColorAt(0.55, col)
        body.setColorAt(1, col.darker(145))
        p.setBrush(body)
        p.drawEllipse(c, rad, rad)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, rad - 0.5, rad - 0.5)
        # specular
        spec = QRadialGradient(QPointF(c.x() - rad * 0.3, c.y() - rad * 0.55), rad * 0.55)
        spec.setColorAt(0, QColor(255, 255, 255, 120))
        spec.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(spec)
        p.drawEllipse(QPointF(c.x() - rad * 0.3, c.y() - rad * 0.5), rad * 0.55, rad * 0.4)
        getattr(self, "_glyph_" + m.state, lambda *a: None)(p, c, rad, col)
        if m.queue and m.state != "hidden":
            self._paint_queue_badge(p, QPointF(c.x() + rad * 0.8, c.y() - rad * 0.8), len(m.queue))
        p.restore()

    def _paint_queue_badge(self, p: QPainter, c: QPointF, n: int) -> None:
        """How many tasks are waiting their turn."""
        text = str(n) if n < 10 else "9+"
        p.setPen(QPen(QColor(255, 255, 255, 230), 1.4))
        p.setBrush(QColor(BALLS[2]))
        p.drawEllipse(c, 8.5, 8.5)
        p.setFont(self._f_label)
        p.setPen(QColor(30, 24, 8))
        p.drawText(QRectF(c.x() - 9, c.y() - 9, 18, 18), Qt.AlignmentFlag.AlignCenter, text)

    def _ink(self, width: float = 2.4, alpha: int = 245) -> QPen:
        pen = QPen(QColor(255, 255, 255, alpha), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def _glyph_listening(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        lv = self.level.value
        p.setPen(self._ink(3.0))
        for i in range(5):
            phase = 0.0 if self.reduce_motion else math.sin(self.t * 9 + i * 1.7) * 0.5 + 0.5
            base = (0.25, 0.55, 0.85, 0.55, 0.25)[i]
            h = rad * (0.16 + 0.5 * base * (0.35 + 0.65 * lv) * (0.6 + 0.4 * phase))
            x = c.x() + (i - 2) * rad * 0.27
            p.drawLine(QPointF(x, c.y() - h), QPointF(x, c.y() + h))
        if not self.reduce_motion:
            p.setPen(QPen(_c(col, 0.55 * (1 - (self.t * 0.9) % 1)), 1.6))
            rr = rad * (1.05 + 0.5 * ((self.t * 0.9) % 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, rr, rr)

    def _glyph_thinking(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        # Jester juggles: three balls on a tilted orbit.
        spin = 0.0 if self.reduce_motion else self.t * 2 * math.pi * 0.85
        balls = []
        for i, hexc in enumerate(BALLS):
            ang = spin + i * 2 * math.pi / 3
            depth = math.sin(ang)
            x = c.x() + math.cos(ang) * rad * 0.48
            y = c.y() + depth * rad * 0.26 - math.cos(ang * 2) * rad * 0.05
            balls.append((depth, x, y, hexc))
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, rad * 0.48, rad * 0.26)
        for depth, x, y, hexc in sorted(balls):
            br = rad * (0.21 + 0.05 * depth)
            g = QRadialGradient(QPointF(x - br * 0.35, y - br * 0.4), br * 1.4)
            g.setColorAt(0, QColor(hexc).lighter(160))
            g.setColorAt(1, QColor(hexc))
            p.setPen(QPen(QColor(255, 255, 255, 200), 1.2))
            p.setBrush(g)
            p.drawEllipse(QPointF(x, y), br, br)

    def _glyph_acting(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        # a small pointer inside, and a sweep around the bead
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 245))
        k = rad / 23
        path = QPainterPath(QPointF(c.x() - 5 * k, c.y() - 8 * k))
        path.lineTo(c.x() + 7 * k, c.y() + 1 * k)
        path.lineTo(c.x() + 1.5 * k, c.y() + 2.2 * k)
        path.lineTo(c.x() - 1.5 * k, c.y() + 8 * k)
        path.closeSubpath()
        p.fillPath(path, QColor(255, 255, 255, 245))
        if not self.reduce_motion:
            pen = QPen(_c(col.lighter(130), 0.95), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rr = rad + 4
            start = int((-self.t * 360 * 0.9) % 360 * 16)
            p.drawArc(QRectF(c.x() - rr, c.y() - rr, 2 * rr, 2 * rr), start, 80 * 16)

    def _glyph_pointing(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        p.setPen(self._ink(2.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, rad * 0.42, rad * 0.42)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawEllipse(c, rad * 0.13, rad * 0.13)
        p.setPen(self._ink(2.2))
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            p.drawLine(QPointF(c.x() + dx * rad * 0.55, c.y() + dy * rad * 0.55),
                       QPointF(c.x() + dx * rad * 0.72, c.y() + dy * rad * 0.72))

    def _glyph_approval(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        p.setPen(QColor(40, 24, 0, 235))
        f = font(rad * 1.05, QFont.Weight.Black)
        p.setFont(f)
        p.drawText(QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad), Qt.AlignmentFlag.AlignCenter, "?")
        # auto-cancel ring: what is left of the timeout
        left = max(0.0, 1 - self.ring_t / self.model.approval_timeout_s)
        rr = rad + 5
        box = QRectF(c.x() - rr, c.y() - rr, 2 * rr, 2 * rr)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_c(col, 0.25), 3.0))
        p.drawEllipse(box)
        pen = QPen(col.lighter(115), 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(box, 90 * 16, int(360 * 16 * left))

    def _glyph_paused(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 245))
        w, h = rad * 0.2, rad * 0.75
        p.drawRoundedRect(QRectF(c.x() - w * 1.6, c.y() - h / 2, w, h), 2, 2)
        p.drawRoundedRect(QRectF(c.x() + w * 0.6, c.y() - h / 2, w, h), 2, 2)

    def _glyph_done(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        path = QPainterPath(QPointF(c.x() - rad * 0.38, c.y() + rad * 0.02))
        path.lineTo(c.x() - rad * 0.1, c.y() + rad * 0.3)
        path.lineTo(c.x() + rad * 0.42, c.y() - rad * 0.3)
        prog = 1.0 if self.reduce_motion else self.check.eased
        pen = self._ink(3.2)
        if prog < 1:
            length = path.length()
            pen.setDashPattern([length * prog / 3.2, 1000])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _glyph_ready(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        """Waiting for you: Jester's three balls, resting."""
        p.setPen(QPen(QColor(255, 255, 255, 200), 1.2))
        for (dx, dy), hexc in zip(((0.0, -0.3), (-0.3, 0.22), (0.3, 0.22)), BALLS, strict=True):
            p.setBrush(QColor(hexc))
            p.drawEllipse(QPointF(c.x() + dx * rad, c.y() + dy * rad), rad * 0.22, rad * 0.22)

    def _glyph_error(self, p: QPainter, c: QPointF, rad: float, col: QColor) -> None:
        p.setPen(self._ink(3.4))
        p.drawLine(QPointF(c.x(), c.y() - rad * 0.42), QPointF(c.x(), c.y() + rad * 0.1))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawEllipse(QPointF(c.x(), c.y() + rad * 0.38), 2.1, 2.1)

    # ---- warning chip

    def _paint_warning(self, p: QPainter, rect: QRectF) -> None:
        th = self.theme
        amber = _c(STATE_COLORS["approval"])
        p.save()
        p.setOpacity(p.opacity() * self.warn.value)
        path = QPainterPath()
        path.addRoundedRect(rect, WARN_H / 2, WARN_H / 2)
        base = QColor(30, 20, 4, 200) if th.dark else QColor(255, 248, 230, 235)
        p.fillPath(path, base)
        p.fillPath(path, _c(amber, 0.16))
        p.setPen(QPen(_c(amber, 0.6), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        tx = rect.left() + 12
        tri = QPainterPath(QPointF(tx + 6, rect.center().y() - 6))
        tri.lineTo(tx + 12.5, rect.center().y() + 5.5)
        tri.lineTo(tx - 0.5, rect.center().y() + 5.5)
        tri.closeSubpath()
        p.fillPath(tri, amber)
        p.setPen(QColor("#1A1205"))
        p.setFont(font(9, QFont.Weight.Black))
        p.drawText(QRectF(tx, rect.center().y() - 4, 12, 10), Qt.AlignmentFlag.AlignCenter, "!")
        p.setFont(self._f_small)
        p.setPen(QColor("#FCD34D") if th.dark else QColor("#8A4B00"))
        p.drawText(QRectF(tx + 18, rect.top(), rect.width() - 34, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.model.warning)
        p.restore()

    def _paint_mic(self, p: QPainter, rect: QRectF) -> None:
        """"Audio goes to …", with a small microphone: the same chip as a warning, in a neutral colour."""
        th = self.theme
        ink = QColor(250, 250, 250) if th.dark else QColor(20, 20, 24)
        p.save()
        p.setOpacity(p.opacity() * self.mic.value)
        path = QPainterPath()
        path.addRoundedRect(rect, WARN_H / 2, WARN_H / 2)
        p.fillPath(path, QColor(12, 12, 14, 225) if th.dark else QColor(255, 255, 255, 240))
        p.setPen(QPen(_c(ink, 0.45), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        x, y = rect.left() + 18, rect.center().y()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(x - 2.5, y - 7, 5, 8.5), 2.5, 2.5)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ink, 1.3))
        p.drawArc(QRectF(x - 5, y - 5, 10, 9), 180 * 16, 180 * 16)
        p.drawLine(QPointF(x, y + 4), QPointF(x, y + 7))
        p.setFont(self._f_small)
        p.drawText(QRectF(rect.left() + 28, rect.top(), rect.width() - 34, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._mic_shown)
        p.restore()

    # ---- panel

    def _paint_panel(self, p: QPainter, rect: QRectF) -> None:
        th = self.theme
        m = self.model
        o = self.panel.value
        full = QRectF(rect.left(), rect.top(), rect.width(), self._panel_content_h())
        p.save()
        p.setOpacity(p.opacity() * min(1.0, o * 1.4))
        self._glass(p, rect, 16)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 16, 16)
        p.setClipPath(clip)
        x, w = full.left() + 16, full.width() - 32
        y = full.top() + 14

        def label(text: str, yy: float) -> None:
            p.setFont(self._f_label)
            p.setPen(_c(th.text_dim, 0.9))
            p.drawText(QRectF(x, yy, w, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

        label("TASK", y)
        y += 14
        p.setFont(self._f_body)
        p.setPen(_c(th.text))
        fm = QFontMetricsF(self._f_body)
        task = m.task or "—"
        if fm.horizontalAdvance(task) > w * 1.9:
            task = fm.elidedText(task, Qt.TextElideMode.ElideRight, w * 1.9)
        p.drawText(QRectF(x, y + 2, w, 36), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop, task)
        y += 38 + 8
        label("STEPS", y)
        y += 14
        steps = m.steps or [{"text": "Nothing yet", "status": "skipped"}]
        for s in steps:
            self._paint_step(p, QRectF(x, y, w, STEP_H), s)
            y += STEP_H
        y += 12
        ran = self._models_h()
        if ran:
            label("MODELS USED", y)
            y += 14
            p.setFont(self._f_small)
            p.setPen(_c(th.text))
            p.drawText(QRectF(x, y + 2, w, ran), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop,
                       "\n".join(m.models))
            y += ran + 12
        p.fillRect(QRectF(x, y, w, 1), _c(th.border))
        y += 1 + 12
        # model, then spend against the limit
        p.setFont(self._f_small)
        fm_s = QFontMetricsF(self._f_small)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BALLS[0]))
        p.drawEllipse(QPointF(x + 4, y + 9), 3.2, 3.2)
        p.setPen(_c(th.text_dim))
        p.drawText(QRectF(x + 13, y, w - 13, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm_s.elidedText(m.model or "no model yet", Qt.TextElideMode.ElideRight, w - 13))
        y += 18 + 4
        p.setPen(_c(th.text))
        p.drawText(QRectF(x, y, w, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   f"{m.tokens_text} · {m.cost_text}")
        p.setPen(_c(th.text_dim))
        p.drawText(QRectF(x, y, w, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   f"limit ${m.cost_limit_usd:.2f}")
        y += 18 + 8
        frac = 0.0 if m.cost_usd is None else min(1.0, m.cost_usd / max(m.cost_limit_usd, 1e-9))
        bar = QRectF(x, y, w, 4)
        p.setBrush(_c(th.chip))
        p.drawRoundedRect(bar, 2, 2)
        bar_col = STATE_COLORS["done"] if frac < 0.6 else STATE_COLORS["approval"] if frac < 0.9 else STATE_COLORS["error"]
        if frac > 0:
            p.setBrush(QColor(bar_col))
            p.drawRoundedRect(QRectF(x, y, max(4.0, w * frac), 4), 2, 2)
        y += 4 + 14
        # steering box
        field = QRectF(x, y, w, 32)
        self._rects["field"] = field
        fp = QPainterPath()
        fp.addRoundedRect(field, 10, 10)
        focus = self.hover == "field"
        p.fillPath(fp, _c(th.field if not focus else th.chip))
        p.setPen(QPen(_c(th.border), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(fp)
        if not self.live_field:
            p.setFont(self._f_body)
            p.setPen(_c(th.text if self.steer_text else th.text_dim))
            p.drawText(field.adjusted(12, 0, -40, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       self.steer_text or "Steer Jester… e.g. “use the cheaper one”")
        key = QRectF(field.right() - 30, field.top() + 5, 24, 22)
        kp = QPainterPath()
        kp.addRoundedRect(key, 6, 6)
        p.fillPath(kp, _c(th.chip))
        pen = QPen(_c(th.text_dim), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        kc = key.center()
        ret = QPainterPath(QPointF(kc.x() + 5, kc.y() - 5))
        ret.lineTo(kc.x() + 5, kc.y() + 1)
        ret.lineTo(kc.x() - 5, kc.y() + 1)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(ret)
        p.drawLine(QPointF(kc.x() - 5, kc.y() + 1), QPointF(kc.x() - 2, kc.y() - 2))
        p.drawLine(QPointF(kc.x() - 5, kc.y() + 1), QPointF(kc.x() - 2, kc.y() + 4))
        p.restore()

    def _paint_step(self, p: QPainter, rect: QRectF, s: dict[str, str]) -> None:
        th = self.theme
        status = s.get("status", "done")
        c = QPointF(rect.left() + 7, rect.center().y())
        if status == "done":
            pen = QPen(QColor(STATE_COLORS["done"]), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(c.x() - 4, c.y()))
            path.lineTo(c.x() - 1.2, c.y() + 3)
            path.lineTo(c.x() + 4.5, c.y() - 3.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        elif status == "running":
            col = QColor(STATE_COLORS["acting"])
            p.setPen(QPen(_c(col, 0.25), 1.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, 5, 5)
            pen = QPen(col, 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            start = 90 if self.reduce_motion else int(-self.t * 400) % 360
            p.drawArc(QRectF(c.x() - 5, c.y() - 5, 10, 10), start * 16, 110 * 16)
        elif status == "failed":
            pen = QPen(QColor(STATE_COLORS["error"]), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(c.x() - 3.5, c.y() - 3.5), QPointF(c.x() + 3.5, c.y() + 3.5))
            p.drawLine(QPointF(c.x() + 3.5, c.y() - 3.5), QPointF(c.x() - 3.5, c.y() + 3.5))
        else:
            p.setPen(QPen(_c(th.text_dim, 0.7), 1.8))
            p.drawLine(QPointF(c.x() - 3.5, c.y()), QPointF(c.x() + 3.5, c.y()))
        p.setFont(self._f_body)
        p.setPen(_c(th.text) if status == "running" else _c(th.text_dim))
        fm = QFontMetricsF(self._f_body)
        p.drawText(QRectF(rect.left() + 20, rect.top(), rect.width() - 20, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(s.get("text") or "…", Qt.TextElideMode.ElideRight, rect.width() - 20))
