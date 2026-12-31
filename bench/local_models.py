"""The simulated tasks of `jester bench` with a model on this computer (Ollama), and what cutting long questions costs.

python bench/local_models.py --model qwen3:4b-instruct --out new.csv            Jester's way: it says how long a question may be
python bench/local_models.py --model qwen3:4b-instruct --cut --out old.csv      as until 0.12.0: Ollama's own limit, cut without a word

Ollama has to run on the standard address with the model installed. No other computer is asked, nothing is paid. Without a graphics card a
task takes minutes: --only d01,d05 for some of them.
"""
from __future__ import annotations

import argparse
import csv
import sys

from jester_core import bench
from jester_core.providers import router
from jester_core.providers.openai_compat import OpenAICompatProvider


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--only", default="desktop")
    ap.add_argument("--cut", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if args.cut:
        router.OllamaProvider = OpenAICompatProvider
    sees = "vl" in args.model
    bench.CONFIGS["here"] = {"profile": "local-free", "roles": {"planner": ["ollama:" + args.model],
                                                               "grounder": ["ollama:" + args.model] if sees else [], "chooser": []}}
    wanted = args.only.split(",")
    tasks = [t for t in bench.load_tasks() if t["platform"] in wanted or any(t["id"].startswith(w) for w in wanted)]
    rows = []
    for t in tasks:
        r = bench.run(["here"], [t])["runs"][0]
        rows.append({"model": args.model, "way": "cut" if args.cut else "room", "task": r["task"], "passed": int(r["success"]), "seconds": round(r["seconds"], 1),
                     "steps": r["steps"], "calls": r["model_calls"], "failed": "; ".join(r["failed_checks"])[:120],
                     "said": r["summary"][:120], "error": r["error"][:120]})
        print(rows[-1], flush=True)
        with open(args.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print(f"{sum(r['passed'] for r in rows)} of {len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
