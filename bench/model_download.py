"""Offline streaming and recovery check. The synthetic bytes are never loaded as a model."""
import argparse
import csv
import hashlib
import subprocess
import tempfile
import time
import tracemalloc
from pathlib import Path

import httpx
from jester_desktop.model_download import BadDownload, obtain

BLOCK = b"GGUF" + bytes(65532)
BLOCKS = 128


class Chunks(httpx.SyncByteStream):
    def __iter__(self):
        for _ in range(BLOCKS):
            yield BLOCK


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    expected = hashlib.sha256(BLOCK * BLOCKS).hexdigest()

    def reply(_):
        return httpx.Response(200, stream=Chunks())

    with args.out.open("x", newline="", encoding="utf8") as f, httpx.Client(transport=httpx.MockTransport(reply)) as client:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("revision round phase bytes wall_ms cpu_ms peak_kib result correct".split())
        for n in range(7):
            with tempfile.TemporaryDirectory() as d:
                dest = Path(d) / "test.gguf"
                for phase, wanted in (("bad_digest", "rejected"), ("retry", "downloaded"), ("existing", "present")):
                    digest = "0" * 64 if phase == "bad_digest" else expected
                    tracemalloc.start()
                    start, cpu = time.perf_counter_ns(), time.process_time_ns()
                    result = "unexpected"
                    try:
                        result = obtain(repo="demo/model", filename="test.gguf", revision="a" * 40,
                                        size=len(BLOCK) * BLOCKS, digest=digest, dest=dest, client=client)
                    except BadDownload:
                        result = "rejected"
                    finally:
                        wall, used = time.perf_counter_ns() - start, time.process_time_ns() - cpu
                        peak = tracemalloc.get_traced_memory()[1]
                        tracemalloc.stop()
                        ok = result == wanted and list(Path(d).iterdir()) == ([] if wanted == "rejected" else [dest])
                        w.writerow([revision, n, phase, len(BLOCK) * BLOCKS, round(wall / 1e6, 3),
                                    round(used / 1e6, 3), round(peak / 1024, 1), result, int(ok)])
                        f.flush()
                    if not ok:
                        raise RuntimeError("Unexpected download outcome")


if __name__ == "__main__":
    main()
