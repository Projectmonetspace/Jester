"""Local estimate and routing cost in an isolated profile. No agents, audio or service requests."""
import argparse
import csv
import os
import tempfile
import time

GOALS = {
    "simple": "Minimize Chrome",
    "products": "Compare Chrome and Firefox",
    "maps": "Find me 10 leads on Google Maps in Pune and Mumbai",
    "pages": "Compare hours at https://one.org and https://two.org",
    "planned": "Compare ticket prices at the Louvre and the Prado",
}


def run(out):
    from jester_core.config import load
    from jester_desktop.background import automatic_research
    from jester_desktop.research_route import affordable, prefer_single
    cfg = load(None)
    cfg.roles["planner"] = ["fake:m"]
    cfg.providers["fake"] = {"kind": "fake", "models": [
        {"id": name, "price_in": 5, "price_out": 10, "free": False} for name in ("m", "r")]}
    cfg.limits.update(max_cost_usd=0.04, no_task_limit=False)
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["roles", "case", "round", "runs", "worker_ceiling", "model_calls_est", "usd_est",
                     "wall_us", "cpu_us", "chosen", "usd_spent"])
    for separate in (False, True):
        cfg.browser.update(research_model="fake:r" if separate else "", coordinator_model="")
        for i in range(11):
            for label, goal in GOALS.items():
                n = 1 if not i else 100
                w, c = time.perf_counter_ns(), time.process_time_ns()
                for _ in range(n):
                    team = automatic_research(goal) and affordable(cfg, goal) and not prefer_single(cfg, goal)
                elapsed, used = (time.perf_counter_ns()-w)/1000/n, (time.process_time_ns()-c)/1000/n
                assert team == (label != "simple")
                if team:
                    from jester_desktop.research_estimate import estimate
                    plan = estimate(cfg, goal, timing=False)
                    workers, calls, usd = plan.workers, plan.workers*plan.per_worker + plan.coordinator, plan.team_cost
                else:
                    workers = calls = usd = 0
                writer.writerow([int(separate), label, i, n, workers, calls, usd, elapsed, used, int(team), 0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    with tempfile.TemporaryDirectory() as d, open(parser.parse_args().out, "x", newline="") as f:
        os.environ["JESTER_HOME"] = d
        run(f)
