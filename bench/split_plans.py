"""Does a real model split one request into several tasks when it should, and leave one task alone? Costs about a cent.

    OPENROUTER_API_KEY=… python bench/split_plans.py --out new.csv [--models a,b] [--rounds N] [--show] [--requests FILE]

The questions go out as desktop/jester_desktop/crew.py sends them, and Jester's own check judges the answers. The requests in
split_requests.json are made up; "after" means that one task has to wait for another. Nothing is carried out.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from jester_core import split
from jester_core.config import load
from jester_core.providers.base import Message
from jester_core.providers.router import Router

PLACES = [split.WEB, split.FILES, split.SCREEN]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models", default="")
    p.add_argument("--rounds", type=int, default=1)
    p.add_argument("--requests", type=Path, default=Path(__file__).with_name("split_requests.json"))
    p.add_argument("--show", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    asks = json.loads(args.requests.read_text(encoding="utf-8"))
    cfg = load(None)
    chains = [[tuple(m.split(":", 1))] for m in args.models.split(",") if m] or [cfg.chain("planner")[:1]]

    def one(job: tuple[int, list, int, dict]) -> dict:
        n, chain, i, ask = job
        row = {"model": ":".join(chain[0]), "round": n + 1, "request": i + 1, "should_split": int(ask["split"]), "asked": 0, "ms": "",
               "tasks": 0, "waits": 0, "at_once": 0, "why_not": "", "right": 0, "usd": 0.0}
        if split.worth_asking(ask["say"]):
            router, start = Router(cfg), time.perf_counter()
            row["asked"] = 1
            try:
                got = router.complete("planner", [Message("system", split.prompt(PLACES), cache=True), Message("user", ask["say"])],
                                      json_mode=True, max_tokens=700, temperature=0, chain=chain)
                row["ms"] = round((time.perf_counter() - start) * 1000)
                parts = split.check(got.response.text, ask["say"], PLACES)
                row.update(tasks=len(parts), waits=sum(bool(q.after) for q in parts), at_once=split.side_by_side(parts))
                if args.show:
                    print(i + 1, *(f"\n     {k + 1}. [{q.place}{' R' if q.reads else ''}] {q.text}  after {[a + 1 for a in q.after]} {q.files}" for k, q in enumerate(parts)))
            except split.NotSplit as e:
                row["why_not"] = str(e)
                if args.show and ask["split"]:
                    print(i + 1, "NOT SPLIT:", e, "|", got.response.text[:600])
            except Exception as e:  # noqa: BLE001 - it is a result
                row["why_not"] = f"{type(e).__name__}"
            row["usd"] = router.usage.cost_usd
        else:
            row["why_not"] = "not asked: its shape"
        row["right"] = int(bool(row["tasks"]) == ask["split"] and (not ask.get("after") or row["waits"] > 0))
        return row

    jobs = [(n, c, i, a) for n in range(args.rounds) for c in chains for i, a in enumerate(asks)]
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(one, jobs))
    for c in chains:
        mine = [r for r in rows if r["model"] == ":".join(c[0])]
        yes, no = [r for r in mine if r["should_split"]], [r for r in mine if not r["should_split"]]
        ms = sorted(r["ms"] for r in mine if r["ms"] != "")
        print(f"{':'.join(c[0])}: split well {sum(r['right'] for r in yes)}/{len(yes)}, left alone {sum(r['right'] for r in no)}/{len(no)} "
              f"({sum(not r['asked'] for r in no)} without asking), median {statistics.median(ms):.0f} ms, worst {ms[-1]}, ${sum(r['usd'] for r in mine):.4f}")
        for r in mine:
            if not r["right"]:
                print("   wrong:", r["request"], asks[r["request"] - 1]["say"][:80], "|", r["tasks"], "tasks", r["waits"], "wait |", r["why_not"])
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
