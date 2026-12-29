"""Paired local search in a simulated browser. No audio, actual input, network or credentials.

python bench/search_dispatch.py --before ../old --out timings.csv
Both directories must contain core/ and spec/. Each pair runs in AB or BA order.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def samples(root, pairs):
    sys.path[:0] = [str(root / "core"), str(root / "core/tests")]
    os.environ["JESTER_SPEC_DIR"] = str(root / "spec")
    from jester_core import loop
    from jester_core.config import load
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from test_search import Computer
    assert Path(loop.__file__).resolve().is_relative_to(root)
    cfg = load(overrides={"roles": {"planner": ["fake:m"]}, "log": {"enabled": False}})
    router = Router(cfg, providers={"fake": FakeProvider("fake", script=[])})
    query = "the latest developments in artificial intelligence"
    rest = "search for " + query

    class Tools:
        picks = 0

        def pick(self, _):
            self.picks += 1
            if delay:
                time.sleep(delay / 1000)
            return {}

    try:
        for delay in (0, 200):
            for early in (False, True):
                for index in range(pairs + 1):
                    d = Computer("Google Chrome" if early else "Desktop")
                    a = loop.Agent(cfg, d, loop.NullInteraction(), router, settle_s=0)
                    a.tools = tools = Tools()
                    if early:
                        a.begun = loop.Begun("Google Chrome", rest)
                    start, cpu = time.perf_counter_ns(), time.process_time_ns()
                    result = a.run("Open Chrome and " + rest)
                    wall, used = time.perf_counter_ns() - start, time.process_time_ns() - cpu
                    actions = ([] if early else [("open_app", "Chrome")]) + [("type", query), ("type", "")]
                    ok = result.success and d.did == actions and not result.usage.calls
                    print(json.dumps(dict(delay_ms=delay, early=int(early), sample=index, elapsed_ms=wall/1e6,
                                          cpu_ms=used/1e6, picks=tools.picks, actions=len(d.did),
                                          calls=result.usage.calls, ok=int(ok))))
    finally:
        router.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--pairs", type=int, default=4)
    p.add_argument("--samples", type=int, default=5)
    p.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.child:
        samples(args.child.resolve(), args.samples)
    elif not args.before or not args.out or min(args.pairs, args.samples) < 1:
        p.error("Supply --before, --out and positive counts")
    else:
        paths = [("before", args.before), ("after", Path(__file__).resolve().parents[1])]
        writer, failed = None, 0
        with args.out.open("x", newline="") as f:
            for i in range(args.pairs):
                for label, path in paths[::1 if i % 2 == 0 else -1]:
                    with tempfile.TemporaryDirectory() as home:
                        output = subprocess.check_output([sys.executable, __file__, "--child", str(path),
                                                          "--samples", str(args.samples)],
                                                         env=dict(os.environ, JESTER_HOME=home), text=True)
                    for line in output.splitlines():
                        row = dict(pair=i+1, build=label, **json.loads(line))
                        if writer is None:
                            writer = csv.DictWriter(f, fieldnames=list(row))
                            writer.writeheader()
                        writer.writerow(row)
                        failed += 1 - row["ok"]
                    f.flush()
        if failed:
            sys.exit(f"{failed} incorrect results")
