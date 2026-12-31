"""The limits for work at the same time, under real pressure on this computer. No model, no network, no spending.

python bench/pressure_live.py --out new.csv      (about 75 s; loads every core for 15 s and holds memory for 8 s)

One Admission, asked every 0.25 s as a waiting task does. Nothing is played: the processor time is used up by this script's own processes,
the memory is really taken, and only as much as leaves 1.5 GiB for everything else. Leaves memory out if that isn't possible.
"""
from __future__ import annotations

import argparse
import csv
import multiprocessing
import statistics
import sys
import time

from jester_desktop import capacity


def _burn(until: float) -> None:
    while time.time() < until:
        pass


def _hold(size: int, seconds: float) -> None:
    held = bytearray(size)
    for i in range(0, size, 4096):
        held[i] = 1
    time.sleep(seconds)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    cores, (total, free) = capacity.logical_processors(), capacity.memory()
    print(f"{sys.platform}, {cores} logical processors, {total / capacity.GIB:.1f} GiB, {free / capacity.GIB:.1f} GiB available")
    a, rows, cost = capacity.Admission(), [], []

    def watch(phase: str, seconds: float) -> list[tuple[float, str]]:
        seen, t0 = [], time.monotonic()
        while (at := time.monotonic() - t0) < seconds:
            c, w = time.thread_time(), time.perf_counter()
            why = a.check("auto", active=True)
            cost.append((time.perf_counter() - w, time.thread_time() - c))
            seen.append((at, why))
            rows.append({"phase": phase, "second": round(at, 2), "held_back": int(bool(why)), "why": why})
            time.sleep(0.25)
        return seen

    def first(seen, held: bool) -> str:
        return next((f"{t:.1f} s" for t, why in seen if bool(why) == held), "never")

    calm = watch("calm", 12)
    print("calm: held back", sum(bool(w) for _, w in calm), "of", len(calm))
    for name, count in (("one core busy", 1), ("all cores busy", cores)):
        burn = [multiprocessing.Process(target=_burn, args=(time.time() + 12,)) for _ in range(count)]
        [p.start() for p in burn]
        print(f"{name}: held back after", first(watch(name, 12), True))
        [p.join() for p in burn]
        print("  let go again after", first(watch(f"after {name}", 13), False))
    _, free = capacity.memory()
    take = free - int(2.4 * capacity.GIB)
    if free - take >= 1.5 * capacity.GIB and take > 0:
        p = multiprocessing.Process(target=_hold, args=(take, 8))
        p.start()
        print("memory low: held back after", first(watch("memory low", 8), True))
        p.join()
        print("  let go again after", first(watch("after memory low", 13), False))
    wall, cpu = zip(*cost, strict=True)
    print(f"one check: median {statistics.median(wall) * 1e6:.0f} µs, longest {max(wall) * 1e3:.2f} ms; "
          f"{sum(cpu) / len(cpu) * 4 * 100:.3f}% of a core while asked four times a second")
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
