"""How many websites should be read at once for a list of businesses? The real reader (jester_core.tools.places) on played websites that
answer as slowly as real ones, and next to it a window's event loop whose delays are measured.

    python bench/site_workers.py --out new.csv [--cpus 1,2,4] [--sites 60] [--rounds 3]

Nothing leaves the computer. --cpus: on so many processors (Linux, `taskset`), to stand in for a smaller computer; it is not one.
Each row is one list: seconds until every site was read, processor time, the longest and the 95th-percentile delay of a 10 ms timer.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import resource
import subprocess
import sys
import threading
import time
from pathlib import Path


def sites(count: int) -> dict[str, tuple[float, bytes]]:
    """{address: (how long it takes, its page)}: 20 KB to 400 KB, 0.15 to 2.5 s, one in twelve never answers in time (4 s)."""
    r, out = random.Random(7), {}
    for n in range(count):
        filler = "".join(f"<div class='c{i % 9}'><p>{r.random():.12f} our team and our treatments</p><a href='/p{i}'>more</a></div>" for i in range(r.randint(200, 4000)))
        wait = 4.0 if n % 12 == 11 else min(2.5, r.lognormvariate(-0.7, 0.6))
        for path, text in (("/", f"<h1>Practice {n}</h1>{filler}<a href='/contact'>Contact</a>"),
                           ("/contact", f"<h1>Practice {n}</h1><p>{n} Main Road, Pune</p><p>+91 20 2553 {1000 + n}</p><p>hello@p{n}.example.org</p>")):
            out[f"https://p{n}.example.org{path}"] = (wait, f"<html><body>{text}</body></html>".encode())
    return out


def once(workers: int, count: int) -> dict:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import httpx
    from jester_core.tools.places import Lists, Place, Web, check_site
    from PySide6.QtCore import QCoreApplication, QTimer

    played = sites(count)

    def answer(request: httpx.Request) -> httpx.Response:
        wait, page = played.get(str(request.url), (0.05, b""))
        time.sleep(wait)
        return httpx.Response(200 if page else 404, headers={"content-type": "text/html"}, content=page)

    app, gaps = QCoreApplication([]), []
    last = time.perf_counter()

    def tick() -> None:
        nonlocal last
        now = time.perf_counter()
        gaps.append(max(0.0, now - last - 0.01) * 1000)
        last = now

    web = Web(httpx.Client(transport=httpx.MockTransport(answer)), lambda host, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    web.proxied = False
    places = [Place(f"Practice {n}", "", [], [], f"https://p{n}.example.org/") for n in range(count)]
    lists = Lists(None, lambda: web)
    lists.workers = lambda: workers
    took = []

    def work() -> None:
        start, cpu = time.perf_counter(), time.process_time()
        lists._side_by_side(lambda p: check_site(web, p, city="Pune"), places, lambda: False)
        took.extend((time.perf_counter() - start, time.process_time() - cpu))
        QTimer.singleShot(0, app, app.quit)

    timer = QTimer(app, interval=10)
    timer.timeout.connect(tick)
    timer.start()
    t = threading.Thread(target=work)
    t.start()
    while t.is_alive():
        app.processEvents()
        time.sleep(0.001)
    gaps.sort()
    return {"workers": workers, "cpus": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count(), "sites": count,
            "seconds": round(took[0], 2), "cpu_s": round(took[1], 2), "delay_p95_ms": round(gaps[int(len(gaps) * 0.95)], 1),
            "delay_max_ms": round(gaps[-1], 1), "peak_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
            "confirmed": sum(bool(p.phones) for p in places)}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cpus", default="1,2,4")
    p.add_argument("--sites", type=int, default=60)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--one", type=int, default=0, help=argparse.SUPPRESS)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.one:
        print(json.dumps(once(args.one, args.sites)))
        return
    rows = []
    for n in range(args.rounds):
        for cpus in args.cpus.split(","):
            for workers in (2, 4, 6, 8) if n % 2 else (8, 6, 4, 2):
                got = subprocess.run(["taskset", "-c", f"0-{int(cpus) - 1}", sys.executable, __file__, "--one", str(workers), "--sites", str(args.sites)],
                                     capture_output=True, text=True, check=True).stdout
                rows.append({"round": n + 1, **json.loads(got.splitlines()[-1])})
                print(rows[-1], flush=True)
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
