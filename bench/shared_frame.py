"""Alternate two source checkouts using the same 1080p simulated mail task."""
import argparse
import csv
import hashlib
import json
import os
import tempfile
import statistics
import subprocess
import sys
import time
from pathlib import Path


def measure(root):
    sys.path[:0] = [str(root / "core"), str(root / "core/tests")]
    from jester_core import loop
    from test_chooser import agent, OPEN_MAIL, OTHER, DONE

    original = loop.encode
    encodes = []

    def count(*args, **kwargs):
        start = time.process_time()
        frame = original(*args, **kwargs)
        encodes.append(time.process_time() - start)
        return frame

    loop.encode = count
    results = []
    for run in range(4):
        a, fake, dev, _ = agent([OPEN_MAIL, DONE], [OTHER], observation={"send_image": "always", "format": "jpeg"})
        encodes.clear()
        start, cpu = time.perf_counter(), time.process_time()
        res = a.run("check on the mail situation")
        elapsed, used = time.perf_counter() - start, time.process_time() - cpu
        images = [r.messages[-1].images[0].data_b64 for r in fake.requests]
        assert res.success and dev.current == "inbox" and len(images) == 2 and images[0] != images[1]
        assert len(fake.decided) == 1
        fingerprint = hashlib.sha256("".join(images).encode()).hexdigest()
        results.append([run, len(encodes), *(round(t*1000, 3) for t in (sum(encodes), used, elapsed)),
                        len(images), len(fake.decided), fingerprint])
        a.router.close()
    print(json.dumps(results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        with tempfile.TemporaryDirectory() as home:
            os.environ.update(JESTER_HOME=home, JESTER_CONFIG=str(Path(home) / "config.toml"))
            return measure(args.child.resolve())
    if not args.before or not args.out:
        parser.error("--before and --out are required")
    roots = {"before": args.before.resolve(), "after": Path(__file__).resolve().parents[1]}
    seen = set()
    data = {mode: [] for mode in roots}
    with args.out.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["pair", "version", "run", "encodes", "encode_cpu_ms", "cpu_ms", "wall_ms",
                         "fake_plans", "fake_decisions", "simulated_images_sha256"])
        for pair in range(4):
            for mode in (list(roots) if pair % 2 else reversed(roots)):
                rows = json.loads(subprocess.check_output([sys.executable, __file__, "--child", str(roots[mode])]))
                for row in rows:
                    seen.add(row[-1])
                    writer.writerow([pair, mode, *row])
                    if row[0]:
                        data[mode].append(row)
                stream.flush()
    assert len(seen) == 1
    for mode, rows in data.items():
        print(mode, [statistics.median(col) for col in list(zip(*rows))[1:5]])


if __name__ == "__main__":
    main()
