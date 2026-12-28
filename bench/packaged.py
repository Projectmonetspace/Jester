"""Alternate two locally built jester-cli executables in separate disposable profiles."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

METRICS = ("ready_s", "bar_ms", "look_ms", "idle_cpu", "idle_mb", "hear_cpu")
REQUIRED = {"ready_s", "bar_ms", "idle_cpu", "idle_mb"}


def read_metrics(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    data = json.loads(lines[-1]) if lines else None
    if not isinstance(data, dict):
        raise ValueError
    metrics = {key: data[key] for key in METRICS if key in data}
    if any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in metrics.values()):
        raise ValueError
    return metrics


def trial(program: Path, idle: float, hear: list[Path]) -> dict:
    """Emit only timings and error categories. Never copy CLI output into results."""
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
            output = Path(home) / "timing.txt"
            cmd = [str(program.resolve()), "measure", "--idle", str(idle), "--out", str(output)]
            if hear:
                cmd.extend(["--hear", *(str(p.resolve()) for p in hear)])
            subprocess.run(cmd, env=dict(os.environ, JESTER_HOME=home), cwd=home, check=True, timeout=idle + 60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            metrics = read_metrics(output)
            missing = (REQUIRED | ({"hear_cpu"} if hear else set())) - metrics.keys()
            return dict(metrics, error="missing fields" if missing else "")
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError) as e:
        return {"error": type(e).__name__}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--rounds", type=int, default=6)
    p.add_argument("--idle", type=float, default=3)
    p.add_argument("--hear", type=Path, nargs="+", default=[])
    args = p.parse_args()
    if args.rounds < 1 or not math.isfinite(args.idle) or args.idle < 1:
        p.error("Choose at least one round and at least one second of idle time.")
    if args.before.resolve() == args.after.resolve():
        p.error("Use different executables.")
    builds = [("before", args.before), ("after", args.after)]
    failed = False
    with args.out.open("x", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=["build", "round", "position", *METRICS, "error"], lineterminator="\n")
        writer.writeheader()
        for i in range(1, args.rounds + 1):
            for pos, (name, program) in enumerate(builds, 1):
                print(f"Round {i}/{args.rounds} · {name}", flush=True)
                result = trial(program, args.idle, args.hear)
                writer.writerow(dict(result, build=name, round=i, position=pos))
                failed |= bool(result["error"])
                f.flush()
            builds.reverse()
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
