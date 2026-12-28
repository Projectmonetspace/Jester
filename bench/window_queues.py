"""Measure just scheduling with two fixed waits. No real Windows input or model."""
import argparse
import csv
import os
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from jester_core.config import load
from jester_core.loop import TaskResult
from jester_core.usage import UsageTracker
from jester_desktop import capacity, native
from jester_desktop.background import Background

ROOT = Path(__file__).resolve().parents[1]


def trial(cfg, parallel, same):
    cfg.browser["parallel_windows"] = parallel
    seen = []
    session = SimpleNamespace(cfg=cfg, resident=False, background_ended=lambda job, result: None)
    bg = Background(session)

    def wait(self, job, control, approved):
        seen.append(job.window)
        time.sleep(0.04)
        return TaskResult("", "done", "ok", True, 1, UsageTracker())

    with patch.object(Background, "_one", wait), patch.object(native, "_pid", lambda h: 10 if same else h), \
            patch.object(native, "wanted", lambda text: (int(text), "Test", text)):
        cpu, start = time.process_time(), time.perf_counter()
        for window in (1, 2):
            bg.handle(f"in the background, {window}")
        while any(lane._thread for lane in bg._lanes()):
            if time.perf_counter() - start > 3:
                bg.stop()
                raise TimeoutError
            time.sleep(0.001)
        elapsed, used = time.perf_counter() - start, time.process_time() - cpu
        return round(elapsed * 1000, 3), round(used * 1000, 3), len(bg._lanes()), sorted(seen) == [1, 2]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, JESTER_HOME=d), \
            patch.object(capacity, "swarm_problem", return_value=""), \
            patch.object(capacity, "battery_percent", return_value=None), \
            args.out.open("x", encoding="utf8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("revision", "round", "parallel", "same_process", "ms", "cpu_ms", "lanes", "ok"))
        cfg = load()
        failed = False
        for n in range(11):
            for parallel in (bool(n % 2), not n % 2):
                for same in (False, True):
                    ms, cpu, lanes, ok = trial(cfg, parallel, same)
                    ok = ok and lanes == (2 if parallel and not same else 1)
                    writer.writerow((rev, n, parallel, same, ms, cpu, lanes, ok))
                    failed |= not ok
        if failed:
            raise SystemExit("A queue check failed")


if __name__ == "__main__":
    main()
