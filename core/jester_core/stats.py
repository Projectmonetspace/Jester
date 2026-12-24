"""Per-step timing: where a task's time went (`jester run --stats`), and how long you waited after you spoke (Moments)."""

from __future__ import annotations

import itertools
import time
from pathlib import Path
from typing import Any

TIMING_KEYS = ("capture_ms", "model_ms", "ttft_ms", "ground_ms", "action_ms", "verify_ms")
LABELS = {"capture_ms": "capture", "model_ms": "model wait", "ttft_ms": "first token", "ground_ms": "grounding",
          "action_ms": "action", "verify_ms": "verify"}
# ttft is part of the model wait, so it is shown but not added into the totals.
_ADDITIVE = ("capture_ms", "model_ms", "ground_ms", "action_ms", "verify_ms")


# What happens between your last word and the app on the screen. An app that opened while you still spoke is before zero.
MOMENTS = {"spoken": "you stopped speaking", "heard": "the pause was long enough", "text": "your words were text",
           "act": "the first action began", "window": "the app's window was there"}


class Moments:
    """When each of MOMENTS was first reached. One goes with every sentence, from the microphone to the end of its task."""

    def __init__(self, **at: float) -> None:
        self.at: dict[str, float] = dict(at)

    def mark(self, name: str, at: float | None = None) -> None:
        self.at.setdefault(name, time.monotonic() if at is None else at)

    def ms(self) -> dict[str, float]:
        """Milliseconds since you stopped speaking, or since the task was there when you typed it."""
        zero = next((self.at[k] for k in MOMENTS if k in self.at), 0.0)
        return {k: round((self.at[k] - zero) * 1000, 1) for k in MOMENTS if k in self.at}

    def line(self) -> str:
        got = list(self.ms().items())
        return "; ".join(f"{MOMENTS[k]}: {'+' if v >= 0 else '-'}{abs(v) / 1000:.2f} s" for k, v in got[1:])


_sentences = itertools.count(1)


def new_sentence() -> int:
    """The number of the next thing you say. One count for the whole program: new settings make a new listener, not a new count."""
    return next(_sentences)


class Said(str):
    """What you said, as text, with the sentence's number and its Moments. Everything that takes a str takes it."""

    id: int
    moments: Moments

    def __new__(cls, text: str, id: int = 0, moments: Moments | None = None) -> Said:
        s = super().__new__(cls, text)
        s.id, s.moments = id, moments or Moments()
        return s


def same(old: str, new: str) -> str:
    """`new`, still known as the sentence that `old` was."""
    return Said(new, old.id, old.moments) if isinstance(old, Said) else new


def summarise(timings: list[dict[str, float]]) -> dict[str, Any]:
    totals = {k: round(sum(t.get(k, 0.0) for t in timings), 1) for k in TIMING_KEYS}
    total = round(sum(totals[k] for k in _ADDITIVE), 1)
    slowest = max(_ADDITIVE, key=lambda k: totals[k]) if timings else None
    worst_step = None
    if timings:
        w = max(timings, key=lambda t: sum(t.get(k, 0.0) for k in _ADDITIVE))
        worst_step = {"step": int(w.get("step", 0)), "ms": round(sum(w.get(k, 0.0) for k in _ADDITIVE), 1)}
    ttfts = [t["ttft_ms"] for t in timings if t.get("ttft_ms")]
    return {"steps": len(timings), "totals": totals, "total_ms": total, "slowest": slowest,
            "slowest_share": round(totals[slowest] / total, 3) if slowest and total else 0.0,
            "worst_step": worst_step, "avg_ttft_ms": round(sum(ttfts) / len(ttfts), 1) if ttfts else None}


def table(timings: list[dict[str, float]]) -> str:
    """Plain-text table, one row per step, then totals and the slowest part."""
    cols = ("step",) + TIMING_KEYS
    head = ["step"] + [LABELS[k] for k in TIMING_KEYS]
    rows = [[str(int(t.get("step", 0)))] + [f"{t.get(k, 0.0):.0f}" for k in TIMING_KEYS] for t in timings]
    s = summarise(timings)
    rows.append(["total"] + [f"{s['totals'][k]:.0f}" for k in TIMING_KEYS])
    widths = [max(len(r[i]) for r in [head] + rows) for i in range(len(cols))]
    fmt = "  ".join("{:>%d}" % w for w in widths)
    out = [fmt.format(*head) + "   (ms)"] + [fmt.format(*r) for r in rows]
    if s["slowest"]:
        out.append(f"Slowest part: {LABELS[s['slowest']]} ({s['slowest_share'] * 100:.0f}% of "
                   f"{s['total_ms'] / 1000:.1f} s); slowest step: {s['worst_step']['step']} "
                   f"({s['worst_step']['ms']:.0f} ms)")
    return "\n".join(out)


def from_log(path: str | Path) -> list[dict[str, float]]:
    """Read the per-step timing records back from a task's steps.jsonl."""
    out = []
    from . import log

    for rec in log.read(Path(path).parent):
        if isinstance(rec.get("timing"), dict):
            out.append({"step": rec.get("step", 0), **rec["timing"]})
    return out
