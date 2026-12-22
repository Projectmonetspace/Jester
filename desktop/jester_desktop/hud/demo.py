"""``jester --demo-hud``: plays every HUD state from a scripted task, live on your
screen, or renders it offline to a video / screenshots (``--record``, ``--shots``).

The live demo sends no keys or clicks and calls no model: the ghost cursor only
shows where Jester *would* click.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STAGE_W, STAGE_H = 1600, 1000
TRANSCRIPT = "find me a cheap flight to lisbon next friday"


def _demo_model() -> str:
    """The planner of the default mode, as the pill would show it."""
    from jester_core.config import DEFAULT_PROFILE, profiles
    return str(profiles()[DEFAULT_PROFILE]["roles"]["planner"][0])


MODEL = _demo_model()

# Points on the fake desktop the cursor visits (stage pixels; scaled to your screen live).
P = {
    "dock_browser": (736, 952),
    "address": (560, 196),
    "address_box": (330, 182, 1060, 210),
    "date": (868, 318),
    "search": (1218, 318),
    "sort": (446, 410),
    "result": (1214, 470),
    "currency": (1268, 248),
}

STEPS = ["Open the browser", "Type “flights to Lisbon”", "Pick Friday in the date bar",
         "Click “Search”", "Sort by price", "Open the €84 result"]


def _steps(n_done: int, running: bool = True) -> list[dict[str, str]]:
    out = [{"text": s, "status": "done"} for s in STEPS[:n_done]]
    if running and n_done < len(STEPS):
        out.append({"text": STEPS[n_done], "status": "running"})
    return out[-5:]


@dataclass
class Key:
    t: float
    doc: dict[str, Any]
    panel: bool | None = None          # open/close the step panel at this moment
    press: str | None = None           # simulate the user pressing a HUD button (hover + press)


def timeline() -> list[Key]:
    task = "Find me a cheap flight to Lisbon next Friday"
    base = {"task": task, "model": MODEL}
    k: list[Key] = [
        Key(0.0, {"state": "hidden"}),
        Key(0.5, {"state": "listening", "transcript": ""}),
        Key(3.6, {"state": "thinking", "text": "Thinking…", **base, "steps": [], "tokens": 3120, "cost_usd": 0.0004}),
        Key(5.0, {"state": "acting", "text": "Opening the browser", **base, "steps": _steps(0), "tokens": 3980,
                  "cost_usd": 0.0006, "cursor": {"x": P["dock_browser"][0], "y": P["dock_browser"][1], "click": True}}),
        Key(6.6, {"state": "acting", "text": "Typing “flights to Lisbon”", **base, "steps": _steps(1), "tokens": 5410,
                  "cost_usd": 0.0009, "cursor": {"x": P["address"][0], "y": P["address"][1], "click": True,
                                                 "typing_box": list(P["address_box"])}}),
        Key(8.6, {}, panel=True),
        Key(9.0, {"state": "acting", "text": "Picking Friday in the date bar", **base, "steps": _steps(2),
                  "tokens": 7020, "cost_usd": 0.0012, "cursor": {"x": P["date"][0], "y": P["date"][1], "click": True}}),
        Key(10.6, {"state": "acting", "text": "Clicking “Search”", **base, "steps": _steps(3), "tokens": 8350,
                   "cost_usd": 0.0014, "cursor": {"x": P["search"][0], "y": P["search"][1], "click": True}}),
        Key(12.0, {"state": "thinking", "text": "Reading the results…", **base, "steps": _steps(4, False),
                   "tokens": 11800, "cost_usd": 0.0020}),
        Key(13.2, {"state": "acting", "text": "Sorting by price", **base, "steps": _steps(4), "tokens": 13900,
                   "cost_usd": 0.0024, "cursor": {"x": P["sort"][0], "y": P["sort"][1], "click": True}}),
        Key(14.0, {"state": "acting", "text": "Showing you", **base, "steps": _steps(4), "tokens": 14300,
                   "cost_usd": 0.0025, "note": {"text": "Cheapest non-stop: €84, lands 10:05", "shape": "circle",
                                               "x": P["result"][0], "y": P["result"][1]}}),
        Key(14.8, {"state": "approval", "text": "Open checkout for the €84 flight?", **base, "steps": _steps(5),
                   "tokens": 15200, "cost_usd": 0.0027,
                   "approval": {"prompt": "Open checkout for the €84 flight?", "category": "buy",
                                "timeout_ms": 5000, "request_id": "demo-1"}}),
        Key(17.9, {}, press="approve"),
        Key(18.2, {"state": "acting", "text": "Opening checkout", **base, "steps": _steps(5), "tokens": 16100,
                   "cost_usd": 0.0029, "cursor": {"x": P["result"][0], "y": P["result"][1], "click": True}}),
        Key(19.6, {"state": "paused", "text": "Card details are yours to enter", **base, "steps": _steps(6, False),
                   "tokens": 16900, "cost_usd": 0.0031}, panel=False),
        Key(22.2, {"state": "pointing", "text": "The currency switch is here", "task": "Where do I change the currency?",
                   "clear_notes": True,
                   "steps": [], "tokens": 2400, "cost_usd": 0.0003, "model": MODEL,
                   "point": {"x": P["currency"][0], "y": P["currency"][1], "label": "Change currency here",
                             "shape": "circle"}}),
        Key(25.2, {"state": "paused", "text": "You moved the mouse, so I paused"}),
        Key(27.4, {"state": "error", "text": "No model answered. Check your keys"}),
        Key(29.6, {"state": "done", "text": "Found 3 flights under €90", "auto_hide_ms": 0,
                   "reply": "Found 3 flights under €90 for next Friday. The cheapest is TAP at 7:05 for €74; "
                            "it is open in the first tab, ready for you to book."}),
        Key(31.4, {"state": "ready", "text": "Ready for the next task", "buttons": ["hide"],
                   "note": {"text": "Queued: email the options to Sam", "ttl_ms": 2400}}),
        Key(34.0, {"state": "hidden"}),
    ]
    return k


LOOP_S = 34.0


def level_at(t: float) -> float:
    """A believable voice level from a few sines (deterministic for recordings)."""
    v = 0.55 + 0.25 * math.sin(t * 7.3) + 0.15 * math.sin(t * 13.1 + 1) + 0.1 * math.sin(t * 2.1)
    return max(0.05, min(1.0, v))


def doc_at(t: float, keys: list[Key]) -> dict[str, Any]:
    doc: dict[str, Any] = {"state": "hidden"}
    start = 0.0
    for key in keys:
        if key.t <= t and key.doc:
            doc, start = dict(key.doc), key.t
    if doc.get("state") == "listening":
        words = TRANSCRIPT.split()
        n = min(len(words), int((t - start) / 0.28))
        doc["transcript"] = " ".join(words[:n])
        doc["level"] = level_at(t) if n < len(words) or (t - start) < len(words) * 0.28 + 0.4 else 0.1
        doc["text"] = ""
    return doc


@dataclass
class Player:
    """Feeds the timeline into a HudView and CursorView."""
    view: Any
    cursor: Any
    keys: list[Key] = field(default_factory=timeline)
    to_local: Callable[[float, float], tuple[float, float]] = lambda x, y: (x, y)
    t: float = 0.0
    _last: dict[str, Any] | None = None
    _fired: set[int] = field(default_factory=set)
    _press_until: float = -1.0

    def step(self, dt: float) -> None:
        self.t += dt
        if self.t >= LOOP_S:
            self.t -= LOOP_S
            self._fired.clear()
        for i, key in enumerate(self.keys):
            if key.t <= self.t and i not in self._fired:
                self._fired.add(i)
                if key.panel is not None:
                    self.view.expanded = key.panel
                if key.press:
                    self.view.hover = self.view.pressed = "btn:" + key.press
                    self._press_until = self.t + 0.25
        if self._press_until >= 0 and self.t >= self._press_until:
            self.view.hover = self.view.pressed = None
            self._press_until = -1.0
        doc = doc_at(self.t, self.keys)
        if doc != self._last:
            self.view.update(doc)
            self.cursor.update(doc, self.to_local)
            self._last = doc
        self.view.tick(dt)
        self.cursor.tick(dt)

    def seek(self, t: float, fps: int = 60) -> None:
        while self.t < t - 1e-9:
            self.step(min(1 / fps, t - self.t))


# ----------------------------------------------------------------- fake desktop

def paint_stage(p: Any, w: int, h: int, dark: bool) -> None:
    """A made-up desktop: wallpaper, a browser-like window with flight results, and a dock."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

    from .view import font

    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    g = QLinearGradient(QPointF(0, 0), QPointF(w, h))
    if dark:
        g.setColorAt(0, QColor("#141B3A"))
        g.setColorAt(0.55, QColor("#2A1F4F"))
        g.setColorAt(1, QColor("#0E3B45"))
    else:
        g.setColorAt(0, QColor("#E8ECFF"))
        g.setColorAt(0.55, QColor("#F6E8F4"))
        g.setColorAt(1, QColor("#DDF3F1"))
    p.fillRect(QRectF(0, 0, w, h), g)
    for cx, cy, r, col in ((260, 220, 420, "#7C3AED"), (1380, 180, 360, "#06B6D4"), (900, 900, 520, "#DB2777")):
        rg = QRadialGradient(QPointF(cx, cy), r)
        c = QColor(col)
        c.setAlpha(90 if dark else 60)
        rg.setColorAt(0, c)
        c2 = QColor(col)
        c2.setAlpha(0)
        rg.setColorAt(1, c2)
        p.fillRect(QRectF(0, 0, w, h), rg)

    win = QRectF(200, 120, 1200, 760)
    surf = QColor("#1C1D24") if dark else QColor("#FFFFFF")
    surf2 = QColor("#26272F") if dark else QColor("#F2F3F7")
    line = QColor(255, 255, 255, 22) if dark else QColor(0, 0, 0, 20)
    ink = QColor("#E9E9EE") if dark else QColor("#1D1D24")
    dim = QColor("#9A9AA8") if dark else QColor("#6B6B78")
    for i in range(10):
        sp = QPainterPath()
        sp.addRoundedRect(win.adjusted(-i * 2, -i * 2 + 8, i * 2, i * 2 + 12), 14 + i * 2, 14 + i * 2)
        p.fillPath(sp, QColor(0, 0, 0, 14 - i))
    wp = QPainterPath()
    wp.addRoundedRect(win, 14, 14)
    p.fillPath(wp, surf)
    p.save()
    p.setClipPath(wp)
    p.fillRect(QRectF(win.left(), win.top(), win.width(), 104), surf2)
    for i, col in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(col))
        p.drawEllipse(QPointF(win.left() + 22 + i * 20, win.top() + 22), 6, 6)
    tab = QRectF(win.left() + 90, win.top() + 8, 220, 30)
    tp = QPainterPath()
    tp.addRoundedRect(tab, 8, 8)
    p.fillPath(tp, surf)
    p.setFont(font(12.5, QFont.Weight.Medium))
    p.setPen(ink)
    p.drawText(tab.adjusted(14, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "Skyfare – cheap flights")
    bar = QRectF(330, 182, 730, 28)
    bp = QPainterPath()
    bp.addRoundedRect(bar, 14, 14)
    p.fillPath(bp, surf)
    p.setPen(QPen(line, 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(bp)
    p.setPen(dim)
    p.setFont(font(13))
    p.drawText(bar.adjusted(16, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "skyfare.example/search?q=flights+to+lisbon")
    for i in range(3):
        p.setBrush(dim)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(232 + i * 28, 196), 5, 5)
    p.restore()
    # page header
    p.setFont(font(22, QFont.Weight.Bold))
    p.setPen(ink)
    p.drawText(QRectF(240, 228, 500, 40), Qt.AlignmentFlag.AlignVCenter, "Flights to Lisbon")
    cur = QRectF(1220, 234, 100, 28)
    cp = QPainterPath()
    cp.addRoundedRect(cur, 8, 8)
    p.fillPath(cp, surf2)
    p.setFont(font(13, QFont.Weight.Medium))
    p.drawText(cur, Qt.AlignmentFlag.AlignCenter, "€ EUR  ▾")
    # search row
    fields = [(240, 290, "From", "Berlin (BER)"), (560, 290, "To", "Lisbon (LIS)"), (780, 180, "Date", "Fri 8 Jan")]
    for x, fw, lab, val in fields:
        r = QRectF(x, 298, fw if x != 780 else 180, 42)
        if x == 560:
            r.setWidth(200)
        rp = QPainterPath()
        rp.addRoundedRect(r, 10, 10)
        p.fillPath(rp, surf2)
        p.setFont(font(10.5, QFont.Weight.Bold))
        p.setPen(dim)
        p.drawText(r.adjusted(14, 5, 0, 0), Qt.AlignmentFlag.AlignTop, lab.upper())
        p.setFont(font(13.5, QFont.Weight.Medium))
        p.setPen(ink)
        p.drawText(r.adjusted(14, 0, 0, -5), Qt.AlignmentFlag.AlignBottom, val)
    sb = QRectF(1160, 298, 120, 42)
    sbp = QPainterPath()
    sbp.addRoundedRect(sb, 10, 10)
    p.fillPath(sbp, QColor("#2563EB"))
    p.setPen(QColor("white"))
    p.setFont(font(14, QFont.Weight.DemiBold))
    p.drawText(sb, Qt.AlignmentFlag.AlignCenter, "Search")
    # filter chips
    for i, lab in enumerate(("Best", "Cheapest ↓", "Fastest", "Non-stop")):
        cr = QRectF(240 + i * 120, 394, 108, 32)
        crp = QPainterPath()
        crp.addRoundedRect(cr, 16, 16)
        p.fillPath(crp, surf2 if i != 1 else QColor(37, 99, 235, 60))
        p.setFont(font(12.5, QFont.Weight.Medium))
        p.setPen(ink)
        p.drawText(cr, Qt.AlignmentFlag.AlignCenter, lab)
    rows = [("06:40 → 10:05", "Non-stop · 3h 25m", "€84"), ("09:15 → 14:50", "1 stop · 5h 35m", "€88"),
            ("13:30 → 17:00", "Non-stop · 3h 30m", "€89"), ("18:10 → 23:55", "1 stop · 5h 45m", "€97"),
            ("21:05 → 00:30", "Non-stop · 3h 25m", "€112")]
    for i, (times, info, price) in enumerate(rows):
        r = QRectF(240, 446 + i * 78, 1120, 66)
        rp = QPainterPath()
        rp.addRoundedRect(r, 12, 12)
        p.fillPath(rp, surf2)
        p.setFont(font(15, QFont.Weight.DemiBold))
        p.setPen(ink)
        p.drawText(r.adjusted(20, 10, 0, 0), Qt.AlignmentFlag.AlignTop, times)
        p.setFont(font(12.5))
        p.setPen(dim)
        p.drawText(r.adjusted(20, 0, 0, -10), Qt.AlignmentFlag.AlignBottom, info)
        p.setFont(font(18, QFont.Weight.Bold))
        p.setPen(ink)
        p.drawText(r.adjusted(0, 0, -150, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, price)
        vb = QRectF(r.right() - 130, r.center().y() - 16, 110, 32)
        vbp = QPainterPath()
        vbp.addRoundedRect(vb, 8, 8)
        p.fillPath(vbp, QColor(37, 99, 235, 40 if dark else 28))
        p.setFont(font(12.5, QFont.Weight.DemiBold))
        p.setPen(QColor("#60A5FA") if dark else QColor("#1D4ED8"))
        p.drawText(vb, Qt.AlignmentFlag.AlignCenter, "Select")
    # dock
    dock = QRectF(w / 2 - 250, 920, 500, 64)
    dp = QPainterPath()
    dp.addRoundedRect(dock, 20, 20)
    p.fillPath(dp, QColor(255, 255, 255, 34) if dark else QColor(255, 255, 255, 150))
    p.setPen(QPen(QColor(255, 255, 255, 50), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(dp)
    icons = ["#64748B", "#2563EB", "#F97316", "#10B981", "#A855F7", "#EAB308", "#EF4444"]
    for i, col in enumerate(icons):
        ir = QRectF(dock.left() + 22 + i * 66, dock.top() + 8, 48, 48)
        ip = QPainterPath()
        ip.addRoundedRect(ir, 12, 12)
        ig = QLinearGradient(ir.topLeft(), ir.bottomLeft())
        ig.setColorAt(0, QColor(col).lighter(130))
        ig.setColorAt(1, QColor(col))
        p.fillPath(ip, ig)
        if i == 1:  # the 'browser'
            p.setPen(QPen(QColor(255, 255, 255, 230), 2.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(ir.center(), 13, 13)
            p.drawLine(QPointF(ir.center().x() - 13, ir.center().y()), QPointF(ir.center().x() + 13, ir.center().y()))
            p.drawEllipse(ir.center(), 6, 13)


# ----------------------------------------------------------------- offline renderer

class Renderer:
    def __init__(self, dark: bool, reduce_motion: bool = False, dpr: float = 1.0,
                 w: int = STAGE_W, h: int = STAGE_H) -> None:
        from PySide6.QtGui import QImage, QPainter

        from .cursor import CursorView
        from .view import HudView
        self.w, self.h, self.dpr = w, h, dpr
        self.dark = dark
        self.view = HudView(dark, reduce_motion)
        self.cursor = CursorView(dark, reduce_motion)
        self.player = Player(self.view, self.cursor)
        self.stage = QImage(int(w * dpr), int(h * dpr), QImage.Format.Format_ARGB32_Premultiplied)
        self.stage.setDevicePixelRatio(dpr)
        p = QPainter(self.stage)
        paint_stage(p, w, h, dark)
        p.end()
        bw, _ = self.view.size()
        self.origin = (round((w - bw) / 2), 0)
        self.view.backdrop = self._blurred_backdrop()

    def _blurred_backdrop(self) -> Any:
        from PySide6.QtCore import QRect
        bw, bh = self.view.size()
        d = self.dpr
        crop = self.stage.copy(QRect(int(self.origin[0] * d), int(self.origin[1] * d), int(bw * d), int(bh * d)))
        return blur(crop, d)

    def frame(self) -> Any:
        from PySide6.QtGui import QImage, QPainter
        img = QImage(self.stage)
        img.setDevicePixelRatio(self.dpr)
        p = QPainter(img)
        p.drawImage(0, 0, self.stage)
        self.cursor.anchor = self.view.card_anchor(*self.origin)
        self.cursor.anchor_alpha = self.view.appear.value
        self.cursor.screen_h = float(self.stage.height() / self.dpr)
        self.cursor.paint(p)
        p.translate(*self.origin)
        self.view.paint(p)
        p.end()
        return img


def blur(img: Any, dpr: float = 1.0, factor: int = 14) -> Any:
    """Cheap frosted blur: shrink hard, grow back smooth (twice)."""
    from PySide6.QtCore import Qt
    w, h = img.width(), img.height()
    out = img
    for f in (factor, factor // 2):
        small = out.scaled(max(1, w // f), max(1, h // f), Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        out = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(dpr)
    return out


def record(path: str, dark: bool = True, reduce_motion: bool = False, fps: int = 30, seconds: float = LOOP_S,
           scale: float = 1.0) -> Path:
    from PySide6.QtGui import QImage
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("--record needs ffmpeg on PATH")
    r = Renderer(dark, reduce_motion, dpr=scale)
    W, H = int(STAGE_W * scale), int(STAGE_H * scale)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
           "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
           "-preset", "medium", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin
    n = int(seconds * fps)
    for _ in range(n):
        r.player.step(1 / fps)
        img = r.frame().convertToFormat(QImage.Format.Format_RGBA8888)
        proc.stdin.write(bytes(img.constBits())[: W * H * 4])
    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit("ffmpeg failed")
    return out


SHOTS = [  # (name, time in the timeline, crop: 'hud' or 'full')
    ("listening", 3.1, "hud"),
    ("thinking", 4.5, "hud"),
    ("acting", 6.3, "hud"),
    ("acting-panel", 10.2, "panel"),
    ("note", 14.6, "full"),
    ("approval", 16.2, "hud"),
    ("paused", 20.6, "hud"),
    ("pointing", 23.4, "full"),
    ("error", 28.2, "hud"),
    ("done", 30.4, "hud"),
    ("ready", 32.0, "full"),
]


def _warning_shot(r: Renderer) -> None:
    r.player.seek(14.0)
    r.view.update({"state": "acting", "text": "Sorting by price", "task": "Find me a cheap flight to Lisbon",
                   "model": "gemini-3.8-flash · max-quality", "tokens": 41800, "cost_usd": 0.0312,
                   "warning": "Cost $0.031 of $0.05 limit", "steps": _steps(4)})
    for _ in range(40):
        r.view.tick(1 / 60)
        r.cursor.tick(1 / 60)


def shots(out_dir: str, dark: bool, reduce_motion: bool = False, scale: float = 2.0) -> list[Path]:
    from PySide6.QtCore import QRect, QRectF
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    from .view import font

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "dark" if dark else "light"
    files: list[Path] = []
    crops: list[tuple[str, QImage]] = []
    plan = SHOTS + [("cost-warning", -1.0, "hud")]
    for name, t, crop in plan:
        r = Renderer(dark, reduce_motion, dpr=scale)
        if t < 0:
            _warning_shot(r)
        else:
            r.player.seek(t)
        img = r.frame()
        ox, oy = r.origin
        if crop == "full":
            rect = QRectF(0, 0, STAGE_W, STAGE_H)
        elif crop == "panel":
            rect = QRectF(ox + 40, 0, 500, 430)
        else:
            rect = QRectF(ox + 40, 0, 500, 120 if name != "cost-warning" else 140)
        sub = img.copy(QRect(int(rect.x() * scale), int(rect.y() * scale), int(rect.width() * scale),
                             int(rect.height() * scale)))
        sub.setDevicePixelRatio(1.0)
        f = out / f"hud-{name}-{tag}.png"
        sub.save(str(f))
        files.append(f)
        if crop == "hud":
            crops.append((name, sub))
    # contact sheet of the pill states
    cols = 3
    cw, ch = crops[0][1].width(), max(c.height() for _, c in crops)
    label_h = int(26 * scale)
    rows = math.ceil(len(crops) / cols)
    sheet = QImage(cw * cols, (ch + label_h) * rows, QImage.Format.Format_ARGB32_Premultiplied)
    sheet.fill(QColor("#0B0B10") if dark else QColor("#F4F4F8"))
    p = QPainter(sheet)
    p.setFont(font(12 * scale, QFont.Weight.DemiBold))
    for i, (name, img) in enumerate(crops):
        x, y = (i % cols) * cw, (i // cols) * (ch + label_h)
        p.setPen(QColor("#A3A3B2") if dark else QColor("#5B5B6B"))
        p.drawText(QRect(x + int(14 * scale), y, cw, label_h), 0x0081, name)  # AlignLeft|AlignVCenter
        p.drawImage(x, y + label_h, img)
    p.end()
    sf = out / f"hud-states-{tag}.png"
    sheet.save(str(sf))
    files.insert(0, sf)
    return files


# ----------------------------------------------------------------- live

def run_live(dark: bool | None, reduce_motion: bool | None, once: bool = False) -> int:
    from PySide6.QtWidgets import QApplication

    from . import platform as plat
    from .window import HudWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    if dark is None:
        dark = plat.system_dark(app)
        dark = True if dark is None else dark
    if reduce_motion is None:
        reduce_motion = plat.reduce_motion()
    hud = HudWindow(dark=dark, reduce_motion=reduce_motion)
    geo = hud.screen_geometry()
    sx, sy = geo.width() / STAGE_W, geo.height() / STAGE_H
    player = Player(hud.view, hud.cursor_view, to_local=lambda x, y: (x * sx, y * sy))
    loops = {"n": 0}

    def on_button(name: str, auto: bool) -> None:
        if name == "stop":
            hud.show_state({"state": "hidden"})
            app.quit()
        elif name in ("approve", "cancel") and not auto:
            player.seek(18.2)
        elif name == "done":
            player.seek(25.2)

    hud.view.on_button = on_button

    def tick(dt: float) -> None:
        before = player.t
        player.step(dt)
        if player.t < before:
            loops["n"] += 1
            if once:
                app.quit()
        hud.cursor_changed()

    hud.drive(tick)
    hud.show()
    print("Jester HUD demo: no clicks or keys are sent. Press Stop, or Ctrl+C here, to quit.")
    return _exec(app)


def _exec(app: Any) -> int:
    import signal

    from PySide6.QtCore import QTimer
    signal.signal(signal.SIGINT, lambda *a: app.quit())
    keep = QTimer()
    keep.timeout.connect(lambda: None)  # lets Python see Ctrl+C
    keep.start(200)
    return int(app.exec())


def main(args: Any) -> int:
    dark = None if args.theme == "auto" else args.theme == "dark"
    rm = args.reduce_motion
    if args.record or args.shots:
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QGuiApplication
        _ = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        d = True if dark is None else dark
        if args.record:
            f = record(args.record, d, bool(rm), scale=args.scale)
            print(f"Wrote {f}")
        if args.shots:
            for f in shots(args.shots, d, bool(rm)):
                print(f"Wrote {f}")
        return 0
    return run_live(dark, rm, once=args.once)
