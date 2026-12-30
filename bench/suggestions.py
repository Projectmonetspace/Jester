"""Measure the in-memory completion check with synthetic desktop steps. No files or models."""
import argparse
import csv
import statistics
import time
from pathlib import Path

from jester_core.prompts import Step
from jester_desktop.suggestions import Suggestions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    history = [Step({"action": "open_app", "name": "Mousepad"}, "ok"),
               Step({"action": "click"}, "ok", "Preferences")]
    with args.out.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("run", "enabled", "tasks", "matches", "wall_us_per_task", "cpu_us_per_task"))
        samples = {0: [], 1: []}
        tasks = [f"Open preferences in editor {i // 2}" for i in range(100)]
        for run in range(21):
            for enabled in ((0, 1) if run % 2 else (1, 0)):
                tracker = Suggestions() if enabled else None
                matches = 0
                start, cpu = time.perf_counter_ns(), time.process_time_ns()
                for text in tasks:
                    if tracker and tracker.consider(text, history):
                        matches += 1
                        tracker.draft = None
                elapsed = (time.perf_counter_ns() - start) / len(tasks) / 1000
                used = (time.process_time_ns() - cpu) / len(tasks) / 1000
                writer.writerow((run, enabled, len(tasks), matches, round(elapsed, 4), round(used, 4)))
                assert matches == 50 * enabled
                if run:
                    samples[enabled].append(elapsed)
        for enabled, times in samples.items():
            print(enabled, "median", statistics.median(times), "p95", sorted(times)[18])


if __name__ == "__main__":
    main()
