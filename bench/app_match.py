"""Compare local app-name and speech-prefix matching in two checkouts, no real app names collected."""
import argparse
import csv
import importlib.util
import sys
import time
import tracemalloc
from pathlib import Path

from jester_core import apps, clauses


def baseline(root):
    path = Path(root) / "core" / "jester_core" / "apps.py"
    spec = importlib.util.spec_from_file_location("jester_core.baseline_apps", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(before):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["size", "case", "round", "variant", "wall_ns", "cpu_ns", "retained_bytes", "result_equal"])
    variants = [("before", baseline(before)), ("after", apps)]
    for size in (100, 500, 1000):
        names = ["App First"] + [f"Desktop Utility {i}" for i in range(size-4)]
        names += ["Mozilla Firefox Web Browser", "Microsoft Word", "Google Chrome"]
        for case, text in [("first", "App First"), ("last", "Google Chrome"), ("bare", "chrome"),
                           ("unknown", "Not installed"), ("prefix", "open chrome and search about transformers")]:
            for n in range(12):
                rows, results = [], []
                for label, module in variants[::1 if n % 2 == 0 else -1]:
                    clauses.apps = module
                    if n == 0 and hasattr(module, "_catalogue"):
                        module._catalogue.cache_clear()
                    start, cpu = time.perf_counter_ns(), time.process_time_ns()
                    if case == "prefix":
                        early = clauses.Early(names)
                        result = tuple(early.feed("open chrome", text, at) for at in (0, .12, .25, .5))
                    else:
                        result = module.choose(text, names)
                    wall, used = time.perf_counter_ns()-start, time.process_time_ns()-cpu
                    results.append(result)
                    rows.append([size, case, n, label, wall, used, ""])
                assert results[0] == results[1], case
                if case == "prefix":
                    assert results[0] == (None, size-1, None, None)
                for row in rows:
                    writer.writerow(row+[1])
        for label, module in variants:
            if hasattr(module, "_catalogue"):
                module._catalogue.cache_clear()
            tracemalloc.start()
            module.choose("chrome", names)
            kept = tracemalloc.get_traced_memory()[0]
            tracemalloc.stop()
            writer.writerow([size, "memory", 0, label, "", "", kept, ""])
    clauses.apps = apps


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True)
    main(parser.parse_args().before)
