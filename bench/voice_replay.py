"""Simulate final voice delivery and a repeated callback, including local dispatch.
Run on a test host with DISPLAY or xvfb-run. No audio, network, real desktop input or model.
python bench/voice_replay.py --before ../baseline --out trial.csv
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


def samples(root, count):
    sys.path[:0] = [str(root / sub) for sub in ("core", "desktop", "desktop/tests", "core/tests")]
    os.environ["JESTER_SPEC_DIR"] = str(root / "spec")
    from jester_core.config import load
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_desktop import runner
    from test_early import APPS, Computer, Hud, early, said
    assert Path(runner.__file__).resolve().is_relative_to(root)
    runner._pointer = lambda: (0, 0)
    cfg = load(overrides={"roles": {"planner": ["fake:m"]}, "log": {"enabled": False}})
    cfg.planner.update(chooser=False, settle_s=0)
    dev, planner = Computer(), FakeProvider("fake", script=[])
    dev.direct_browser_search = True
    dev.search = lambda app, query, inside: dev.did.append(("search", query)) or runner.ActionResult(True)
    router = Router(cfg, providers={"fake": planner})
    session = runner.Session(cfg, Hud(), router=router, device=dev, resident=True)
    try:
        for i in range(count + 1):
            dev.did.clear()
            number = i + 1
            assert session.begin_early(early(number), APPS)
            for delivery in ("first", "repeat"):
                task = said("Open Chrome and search about transformer in llm", number)
                wall, cpu = time.perf_counter_ns(), time.process_time_ns()
                outcome = session.submit(task)
                if outcome:
                    session.thread.join(10)
                    assert not session.running
                elapsed, used = time.perf_counter_ns() - wall, time.process_time_ns() - cpu
                correct = dev.did == [("early", "Google Chrome"), ("search", "transformer in llm")]
                print(json.dumps(dict(sample=i, delivery=delivery, started=int(bool(outcome)),
                                      wall_ms=elapsed/1e6, cpu_ms=used/1e6, actions=len(dev.did),
                                      calls=len(planner.requests), ok=int(correct and not planner.requests))))
    finally:
        session.stop()
        router.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--pairs", type=int, default=3)
    p.add_argument("--samples", type=int, default=8)
    p.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.child:
        samples(args.child.resolve(), args.samples)
    elif not args.before or not args.out or min(args.pairs, args.samples) < 1:
        p.error("Supply --before, --out and positive counts")
    else:
        paths = [("before", args.before), ("after", Path(__file__).resolve().parents[1])]
        writer = None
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
                            writer = csv.DictWriter(f, fieldnames=list(row), lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(row)
                    f.flush()
