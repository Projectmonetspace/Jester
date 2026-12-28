"""Cost of the local reminder decision. Synthetic input, disposable plaintext storage."""
import argparse
import csv
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from jester_core import memory, vault
from jester_core.reminders import Reminders


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    vault.leave_alone()
    with tempfile.TemporaryDirectory() as temp, args.out.open("x", newline="", encoding="utf8") as f:
        stores = {n: Reminders(Path(temp) / str(n)) for n in (0, 30)}
        for i in range(30):
            assert stores[30].add(f"topic {i}", "note").startswith("Saved")
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("revision", "run", "enabled", "saved", "calls", "wall_us_per_call", "cpu_us_per_call", "matches"))
        times = {key: [] for key in ((False, 30), (True, 0), (True, 30))}
        for run in range(21):
            for enabled, count in (list(times) if run % 2 else reversed(times)):
                store = stores[count]
                size = 100
                matches = 0
                start = time.perf_counter_ns()
                cpu = time.process_time_ns()
                for _ in range(size):
                    text = "check today's library opening hours"
                    if memory.reminder_command(text) or (enabled and store.match(text)):
                        matches += 1
                wall = (time.perf_counter_ns() - start) / size / 1000
                used = (time.process_time_ns() - cpu) / size / 1000
                writer.writerow((revision, run, int(enabled), count, size, round(wall, 3), round(used, 3), matches))
                if run:
                    times[enabled, count].append(wall)
        for key, data in times.items():
            print(key, round(statistics.median(data), 3), round(sorted(data)[18], 3))


if __name__ == "__main__":
    main()
