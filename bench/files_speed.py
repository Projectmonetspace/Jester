"""How fast Jester lists a folder and notices new files: one checkout against another, on the same folders.

    git worktree add ../jester-before fb4ab34
    uv run python bench/files_speed.py --before ../jester-before

It makes folders of small files in the temp folder and removes them again. "real" uses those files; "in memory"
replaces the disk with ready answers, so only Python's own work is timed. Both checkouts take turns, every number is a
median, and the results of both must be the same. Making the files takes long on a slow disk: --most 1000 needs 4,300 of
them instead of 54,300.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace
from typing import Any

LIST = (100, 1000, 10_000)
WATCH = [(n, done) for n in LIST for done in (0, 10, 1000, 5000) if done <= n // 2 or done == n == 1000]   # files, finished
DAY = 1_700_000_000


def file_names(n: int) -> list[str]:
    """A mixed folder in a fixed order: one entry in 20 is a folder, one in 50 is hidden."""
    out = []
    for i in range(n):
        name = f"{'Report' if i % 3 else 'photo'} {i * 7919 % n:05d}"
        out.append("." + name if i % 50 == 7 else name + "/" if i % 20 == 3 else name + (".pdf", ".JPG", ".txt")[i % 3])
    return out


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ the disk, with ready answers

class Entry:
    def __init__(self, folder: str, name: str, st: Any) -> None:
        self.name, self.path, self.st = name, os.path.join(folder, name), st

    def is_file(self) -> bool:
        return self.st.st_mode == 0o100644

    def stat(self) -> Any:
        return self.st

    def __fspath__(self) -> str:
        return self.path


class Scan(list):  # type: ignore[type-arg]
    def __enter__(self) -> Any:
        return iter(self)

    def __exit__(self, *_: Any) -> None:
        pass


class Memory:
    """os.scandir, os.listdir and os.stat for one folder that isn't there."""

    def __init__(self, folder: str, names: list[str]) -> None:
        self.folder = folder
        self.entries = Scan(Entry(folder, n.rstrip("/"), SimpleNamespace(
            st_mode=0o040755 if n.endswith("/") else 0o100644, st_size=1000 + i, st_mtime=DAY + i * 60)) for i, n in enumerate(names))
        self.stats = {e.path: e.st for e in self.entries}

    def __enter__(self) -> None:
        self.kept = os.scandir, os.listdir, os.stat
        real = os.stat
        os.scandir = lambda p=".": self.entries                                                  # type: ignore
        os.listdir = lambda p=".": [e.name for e in self.entries]                                # type: ignore
        os.stat = lambda p, **k: self.stats.get(os.fspath(p)) or real(p, **k)                    # type: ignore

    def __exit__(self, *_: Any) -> None:
        os.scandir, os.listdir, os.stat = self.kept


# ------------------------------------------------------------------ one checkout

def timed(run: Any, reset: Any, budget: float) -> dict[str, Any]:
    reset()
    out = run()
    wall, cpu, end = [], [], time.perf_counter() + budget
    gc.collect()
    gc.disable()
    while len(wall) < 5 or (time.perf_counter() < end and len(wall) < 2000):
        reset()
        c, w = time.process_time(), time.perf_counter()
        run()
        wall.append(time.perf_counter() - w)
        cpu.append(time.process_time() - c)
    gc.enable()
    reset()
    gc.collect()
    tracemalloc.start()
    run()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return {"ms": statistics.median(wall) * 1000, "cpu": statistics.fmean(cpu) * 1000, "kb": peak / 1024,
            "same": hashlib.sha256(repr(out).encode("utf-8", "replace")).hexdigest()}


def child(work: Path, budget: float, most: int) -> None:
    from jester_core.schedule import Folders
    from jester_core.tools.files import Files

    res: dict[str, Any] = {}
    for n in (n for n in LIST if n <= most):
        d = work / f"list{n}"
        files = Files([str(d)], work / "bin")
        res[f"list|{n}|0|real"] = timed(lambda: files.list({}), lambda: None, budget)
        where = str(files.roots[0])
        with Memory(where, file_names(n)):
            res[f"list|{n}|0|in memory"] = timed(lambda: files.list({}), lambda: None, budget)

    for n, done in (w for w in WATCH if w[0] <= most):
        d = str(work / f"watch{n}-{done}")
        for kind in ("real", "in memory"):
            old, new = [f"old {i:05d}.pdf" for i in range(n - done)], [f"new {i * 7919 % done:05d}.pdf" for i in range(done)]
            f = Folders()
            if kind == "real":
                aside = Path(d + "-aside")
                (Path(d) / "new").rename(aside)                      # the first look sees only the old files
                f.new({d})
                for x in aside.iterdir():
                    x.rename(Path(d) / x.name)
                aside.rmdir()
                f.new({d})
                disk: Any = None
            else:
                with Memory(d, old):
                    f.new({d})
                disk = Memory(d, old + new)
                disk.__enter__()
                f.new({d})
            kept = dict(f._seen), dict(f._new)

            def reset(f: Any = f, kept: Any = kept) -> None:
                f._seen, f._new = dict(kept[0]), dict(kept[1])

            def look(f: Any = f, d: str = d) -> Any:
                return list(f.new({d}).values()), sorted(f._seen[d]), f._new[d]    # what it says and what it remembers

            def only(f: Any = f, d: str = d) -> Any:
                return f.new({d})

            r = timed(only, reset, budget)
            reset()
            said = look()
            assert len(said[0][0] if said[0] else []) == done and not said[2]
            r["same"] = hashlib.sha256(repr(said).encode()).hexdigest()
            res[f"watch|{n}|{done}|{kind}"] = r
            if disk is not None:
                disk.__exit__()
            else:
                (Path(d) / "new").mkdir()                             # back as it was, for the other checkout
                for x in Path(d).glob("new *.pdf"):
                    x.rename(Path(d) / "new" / x.name)
    print(json.dumps(res))


# ------------------------------------------------------------------ both checkouts

def make(work: Path, most: int) -> None:
    for n in (n for n in LIST if n <= most):
        say(f"  a folder of {n:,}")
        d = work / f"list{n}"
        d.mkdir()
        for i, name in enumerate(file_names(n)):
            if name.endswith("/"):
                (d / name).mkdir()
            else:
                (d / name).write_bytes(b"x" * (300 + i % 900))
                os.utime(d / name, (DAY + i * 60, DAY + i * 60))
    for n, done in (w for w in WATCH if w[0] <= most):
        say(f"  a folder of {n:,}, {done:,} of them new")
        d = work / f"watch{n}-{done}"
        (d / "new").mkdir(parents=True)
        for i in range(n - done):
            (d / f"old {i:05d}.pdf").write_bytes(b"x" * (300 + i % 900))
        for i in range(done):
            (d / "new" / f"new {i:05d}.pdf").write_bytes(b"x" * (300 + i % 900))


def run(checkout: Path, work: Path, budget: float, most: int) -> dict[str, Any]:
    env = {**os.environ, "PYTHONPATH": str(checkout / "core"), "JESTER_HOME": str(work / "home"), "PYTHONHASHSEED": "0"}
    p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", str(work), "--budget", str(budget),
                        "--most", str(most)], env=env, capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(p.stderr)
    return json.loads(p.stdout)


def main() -> None:
    a = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    a.add_argument("--before", type=Path, help="folder of the older checkout")
    a.add_argument("--after", type=Path, default=Path(__file__).resolve().parents[1], help="folder of the newer one (this one)")
    a.add_argument("--rounds", type=int, default=5)
    a.add_argument("--budget", type=float, default=0.12, help="seconds for each measurement in each round")
    a.add_argument("--most", type=int, default=LIST[-1], choices=LIST, help="files in the biggest folder")
    a.add_argument("--json", type=Path, help="also save the numbers here")
    a.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = a.parse_args()
    if args.child:
        return child(args.child, args.budget, args.most)
    if not args.before:
        a.error("--before is needed")
    work = Path(tempfile.mkdtemp(prefix="jester-speed-")).resolve()
    got: dict[str, list[dict[str, Any]]] = {"before": [], "after": []}
    try:
        say("Making small files (the slow part on a slow disk):")
        make(work, args.most)
        for i in range(args.rounds):
            say(f"Measuring, round {i + 1} of {args.rounds}")
            for side in (("before", "after"), ("after", "before"))[i % 2]:
                got[side].append(run(getattr(args, side).resolve(), work, args.budget, args.most))
    finally:
        say("Removing the files\n")
        shutil.rmtree(work, ignore_errors=True)
    print(f"{platform.system()} {platform.release()}, Python {platform.python_version()}, {args.rounds} rounds\n")
    print(f"{'what':<6}{'files':>7}{'done':>6}  {'disk':<10}{'before ms':>11}{'after ms':>10}{'faster':>8}"
          f"{'CPU ms':>17}{'peak KB':>17}  same")
    table, wrong = {}, 0
    for key in got["before"][0]:
        def mid(side: str, what: str, key: str = key) -> float:
            return statistics.median(r[key][what] for r in got[side])
        same = len({r[key]["same"] for side in got.values() for r in side}) == 1
        wrong += not same
        b, n = ({w: mid(s, w) for w in ("ms", "cpu", "kb")} for s in ("before", "after"))
        table[key] = {"before": b, "after": n, "same": same}
        what, files, done, disk = key.split("|")
        print(f"{what:<6}{files:>7}{done:>6}  {disk:<10}{b['ms']:>11.3f}{n['ms']:>10.3f}{b['ms'] / n['ms']:>7.1f}x"
              f"{b['cpu']:>9.3f}{n['cpu']:>8.3f}{b['kb']:>9.0f}{n['kb']:>8.0f}  {'yes' if same else 'NO'}")
    if args.json:
        args.json.write_text(json.dumps(table, indent=1), encoding="utf-8")
    if wrong:
        raise SystemExit(f"\n{wrong} results differ")


if __name__ == "__main__":
    main()
