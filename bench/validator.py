"""Compare bundled validation with the normal compiler in the *same* frozen Linux executable."""
import argparse
import csv
import os
import resource
import subprocess
import tempfile
import time
from pathlib import Path


def cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    exe = args.exe.resolve()
    spec = exe.parent / "_internal" / "jester_core" / "_spec"
    if not (spec / "schema" / "model-config.schema.json").exists():
        parser.error("Pass the executable inside a complete PyInstaller directory.")
    with args.out.open("x", newline="", encoding="utf8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("round", "position", "bundled", "wall_ms", "cpu_ms", "ok"))
        for i in range(13):
            for pos, bundled in enumerate((i % 2, 1 - i % 2), 1):
                with tempfile.TemporaryDirectory() as d:
                    env = dict(os.environ, JESTER_HOME=d)
                    env.pop("JESTER_SPEC_DIR", None)
                    if not bundled:
                        env["JESTER_SPEC_DIR"] = str(spec)
                    Path(d, "config.toml").write_text("[memory]\nenabled = false\n", encoding="utf8")
                    start, initial = time.perf_counter_ns(), cpu()
                    try:
                        ok = subprocess.run([str(exe), "config", "show"], env=env, cwd=d, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, timeout=20).returncode == 0
                    except (OSError, subprocess.TimeoutExpired):
                        ok = False
                    wall = (time.perf_counter_ns() - start) / 1e6
                    writer.writerow([i, pos, bundled, round(wall, 3), round((cpu() - initial) * 1000, 3), int(ok)])
                    f.flush()


if __name__ == "__main__":
    main()
