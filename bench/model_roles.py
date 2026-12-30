"""Compare previous and unified admission, using synthetic saved timings and a fresh profile."""
import csv
import json
import os
import sys
import tempfile
import time


def run():
    from jester_core import speedtest
    from jester_core.config import load
    from jester_desktop.background import automatic_research
    from jester_desktop.research_route import admission_problem, affordable, prefer_single

    cfg = load(None)
    cfg.roles["planner"] = ["fake:m"]
    cfg.providers["fake"] = {"kind": "fake", "models": [
        {"id": model, "price_in": 1, "price_out": 2} for model in ("m", "r", "c", "q")]}
    cfg.limits.update(no_task_limit=False, max_cost_usd=.02)
    cfg.browser.update(research_model="fake:r", coordinator_model="fake:c")
    path = speedtest._file()
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps({"fake:" + name: {"s": seconds, "at": time.time()}
                                for name, seconds in [("m", 1), ("r", 1), ("c", 1), ("q", .5)]}))
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["round", "case", "alternate", "method", "runs", "wall_us", "cpu_us", "team"])
    cases = [("local", "Minimize Chrome"), ("comparison", "Compare Chrome and Firefox")]
    for i in range(11):
        for kind, goal in cases:
            for use in (False, True):
                cfg.browser["research_alternate"] = "fake:q" if use else ""
                for unified in (bool(i % 2), not bool(i % 2)):
                    n = 100 if i else 1
                    wall, cpu = time.perf_counter_ns(), time.process_time_ns()
                    for _ in range(n):
                        team = automatic_research(goal) and (
                            not admission_problem(cfg, goal) if unified else
                            affordable(cfg, goal) and not prefer_single(cfg, goal))
                    w, c = time.perf_counter_ns()-wall, time.process_time_ns()-cpu
                    assert team == (kind == "comparison")
                    out.writerow([i, kind, int(use), "once" if unified else "twice", n, w/n/1000, c/n/1000, int(team)])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        os.environ["JESTER_HOME"] = d
        run()
