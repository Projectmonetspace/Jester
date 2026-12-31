"""On-demand desktop measurements. No disk log, network, microphone or recurring timer."""
from __future__ import annotations

import csv
import io
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QVBoxLayout

from jester_core.providers.base import network_ms
from jester_core.stats import LABELS, MOMENTS, TIMING_KEYS, summarise
from . import look, measure
from .widgets import button, label


def report(app):
    """Snapshot numeric fields only. Never serialize the result object, its text or its history."""
    out = io.StringIO()
    raw = csv.writer(out, lineterminator="\n")
    raw.writerow(("scope", "metric", "step", "value", "unit"))
    lines = []

    def metric(scope, key, value, title, unit="ms", step=""):
        if type(value) not in (int, float):
            return
        raw.writerow((scope, key, step, value, unit))
        if title:
            lines.append(f"{title}     {value:,.4f}".rstrip("0").rstrip(".") + (f" {unit}" if unit else ""))

    lines.append("Desktop")
    first = app.hud.first_paint_at
    if first is not None:
        age = measure.since_start()
        if age is not None:
            metric("desktop", "first_pill", round(max(0, age - (time.monotonic() - first))*1000, 1),
                   "Process start to first visible pill frame")
    metric("desktop", "first_bar", app.bar.first_paint_ms, "First command bar")
    metric("desktop", "warm_bar", app.bar.warm_paint_ms, "Latest warm command bar")
    metric("desktop", "memory", measure.memory_mb(), "Current private memory", "MiB")
    metric("network", "connect", network_ms(), "Latest new connection to a provider")
    result = app.session.result
    if result is None:
        lines.append("\nComplete a desktop task, then refresh for its timings.")
        return "\n".join(lines), out.getvalue()

    lines.append("\nLast finished foreground task")
    metric("task", "elapsed", result.took_ms, "Agent elapsed time")
    metric("task", "steps", result.steps, "Steps", "")
    metric("task", "calls", result.usage.calls, "Model calls during task", "")
    metric("task", "cost", result.usage.cost_usd, "Recorded cost", "USD")
    metric("task", "unpriced", result.usage.unknown_cost_calls, "Calls without a price", "")
    moments = result.moments.ms()
    if moments:
        lines.append("\nFrom speech end" if "spoken" in moments else "\nFrom the first recorded event")
        for key, value in moments.items():
            metric("timeline", key, value, MOMENTS[key].capitalize())
        if "text" in moments and "act" in moments:
            metric("timeline", "text_to_action", round(moments["act"] - moments["text"], 1),
                   "Text ready to first action")
    if result.timings:
        lines.append("\nMeasured steps")
        totals = summarise(result.timings)
        for key, val in totals["totals"].items():
            if key != "ttft_ms":
                metric("steps", key, val, LABELS[key].capitalize())
        metric("steps", "avg_ttft", totals["avg_ttft_ms"], "Mean time to first token within model wait")
        for row in result.timings:
            for key in TIMING_KEYS:
                if type(row.get("step")) is int:
                    metric("step", key, row.get(key), "", step=row["step"])
    lines.append("\nMissing stages were not recorded. Timings can overlap. Speech provider usage is separate.")
    return "\n".join(lines), out.getvalue()


class Performance(QDialog):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Jester · Performance")
        look.dress(self)
        self.resize(590, 540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(label("Performance", "title"))
        note = label("Local measurements for this session. Opening times end at Qt paint. "
                     "First pill time includes any delay before it was shown.", "dim")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.details = QPlainTextEdit()
        self.details.setAccessibleName("Session timings")
        self.details.setReadOnly(True)
        layout.addWidget(self.details)
        self.notice = label("", "dim")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        actions = QHBoxLayout()
        self.sample = button("Sample CPU", self.sample_cpu)
        actions.addWidget(self.sample)
        actions.addWidget(button("Copy CSV", self.copy))
        actions.addStretch()
        actions.addWidget(button("Refresh", self.refresh))
        actions.addWidget(button("Done", self.accept, "primary"))
        layout.addLayout(actions)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.finish_sample)
        self.raw = ""

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        self.sample.setEnabled(True)
        self.raw = ""
        self.details.clear()
        self.notice.clear()
        super().hideEvent(event)

    def refresh(self):
        text, self.raw = report(self.app)
        self.details.setPlainText(text)
        self.notice.setText("Sampling process CPU…" if self.timer.isActive() else
                            "Copy CSV includes numeric measurements only. No task text, images or provider names.")

    def sample_cpu(self):
        self.refresh()
        self.sample.setEnabled(False)
        self.notice.setText("Measuring for five seconds. Leave Jester idle to check idle CPU.")
        self.start = time.monotonic(), time.process_time()
        self.timer.start(5000)

    def finish_sample(self):
        elapsed = time.monotonic() - self.start[0]
        cpu = (time.process_time() - self.start[1]) * 100 / max(elapsed, 0.001)
        self.sample.setEnabled(True)
        self.raw += f"desktop,sample_duration,,{elapsed:.3f},s\ndesktop,process_cpu,,{cpu:.4f},percent_one_core\n"
        self.details.appendPlainText(f"\nProcess CPU     {cpu:.2f}% of one core over {elapsed:.2f} s")
        self.notice.setText("Sample includes all work in this Jester process during the interval.")

    def copy(self):
        QGuiApplication.clipboard().setText(self.raw)
        self.notice.setText("Copied numeric measurements to the clipboard.")
