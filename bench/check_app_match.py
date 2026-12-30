"""Compare app decisions with the prior implementation on generated, shuffled catalogues."""
import argparse
import csv
import random
import sys

from app_match import apps, baseline


def run(before):
    old = baseline(before)
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["seed", "catalogues", "comparisons", "none", "exact", "partial", "mismatches"])
    pool = ["Chrome", "Google Chrome", "Chromium", "Chrome Setup", "Word Help", "Editor",
            "New Editor", "Editor Pro", "新建", "खोज", "ऐप", "デスクトップ", "New-Editor", "Foo Bar",
            "Foobar", "Release Notes", "réglages", "re\u0301glages", "Safari", "Safe Mode", "Word",
            "Mozilla Firefox Web Browser", "   ", "news", "Office", "Google Help", "Tools",
            "System", "👍", "Google", "Microsoft", "Microsoft Office", "Microsoft Word", "Word App"]
    for seed in range(10):
        rng = random.Random(seed)
        labels = []
        results = [0, 0, 0]
        for _ in range(50):
            labels[:] = rng.choices(pool, k=rng.randrange(40))
            for query in rng.choices(pool + ["office", "new", "pro", "help", "missing", "firefox"], k=20):
                a, b = old.choose(query, labels), apps.choose(query, labels)
                assert a == b, (query, labels, a, b)
                results[0 if a is None else 1 if a[1] else 2] += 1
        out.writerow([seed, 50, sum(results), *results, 0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True)
    run(parser.parse_args().before)
