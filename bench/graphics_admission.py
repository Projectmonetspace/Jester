"""Measure active worker capacity checks with synthetic, local Linux driver files."""
import argparse
import csv
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from jester_desktop import capacity


def run(output, root):
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow("case sample checks slots driver_reads wall_us_per_check cpu_us_per_check".split())
    device = root / "card0/device"
    (device / "power").mkdir(parents=True)
    (device / "power/runtime_status").write_text("active")
    (device / "mem_info_vram_used").write_text("940")
    (device / "mem_info_vram_total").write_text("1000")
    for mode, busy, expected in (("economy", 100, 1), ("normal", 30, 3), ("pressure", 97, 1)):
        (device / "gpu_busy_percent").write_text(str(busy))
        for i in range(11):
            guard = capacity.Admission()
            reads = 0

            def read():
                nonlocal reads
                reads += 1
                return capacity.linux_graphics(root)

            with patch.object(capacity, "graphics", read):
                for count in (1, 1000):
                    start, cpu = time.perf_counter_ns(), time.process_time_ns()
                    for _ in range(count):
                        slots = guard.research_slots("economy" if mode == "economy" else "auto")
                        assert slots == expected
                    elapsed, used = time.perf_counter_ns()-start, time.process_time_ns()-cpu
                    assert reads == int(mode != "economy")
                    writer.writerow([mode, i, count, slots, reads, elapsed/count/1000, used/count/1000])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    with (open(parser.parse_args().out, "x", newline="") as output, tempfile.TemporaryDirectory() as root,
          patch.object(capacity, "memory", lambda: (16*capacity.GIB, 9*capacity.GIB)),
          patch.object(capacity, "cpu_ticks", lambda: None),
          patch.object(capacity, "battery_percent", lambda: None)):
        run(output, Path(root))
