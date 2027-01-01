"""The real packaged programs through the swap of an update: python packaging/try_update.py dist/Jester EMPTY_FOLDER

    1. a copy of the build is replaced by another copy; the new one starts and says so
    2. back to the one before, with the program's own `update --back`
    3. a version whose program is broken: it is taken out again and the old one opens
    4. one that was cut off in the middle, as by a power cut: what the next sign-in starts puts it right
On Windows the programs are really in use here, which play programs in a test can't show."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MINE = "# mine\n[voice]\nhands_free = false\nasked = true\n"


def main(build: Path, work: Path) -> int:
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    os.environ["JESTER_HOME"] = str(work / "home")
    from jester_desktop import updater
    home, name = work / "home", build.name
    place = work / "apps" / name
    copy = lambda to: shutil.copytree(build, to, symlinks=True)  # noqa: E731
    copy(place)
    inside = place / "Contents" if sys.platform == "darwin" else place
    mark = lambda p, text: (p / "_internal" / "try-update.txt" if sys.platform != "darwin" else p / "Contents" / "Resources" / "try-update.txt").write_text(text)  # noqa: E731
    seen = lambda: (place / "_internal" / "try-update.txt" if sys.platform != "darwin" else place / "Contents" / "Resources" / "try-update.txt").read_text()  # noqa: E731
    mark(place, "one")
    (home / "updates").mkdir(parents=True)
    (home / "config.toml").write_text(MINE, encoding="utf-8")

    def close() -> None:
        exe = updater.program(place, "Jester")
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/IM", "Jester.exe"], capture_output=True)
        else:
            subprocess.run(["pkill", "-f", str(exe)], capture_output=True)
        time.sleep(3)

    def swap(source: Path, was: str, to: str, back: bool) -> int:
        plan = home / "updates" / "plan.json"
        plan.write_text(json.dumps({"source": str(source), "root": str(place), "pid": 2**22 + 5, "from": was, "to": to, "back": back,
                                    "nonce": f"{was}-{to}"}), encoding="utf-8")
        t = time.monotonic()
        done = subprocess.run([str(updater.program(source, "jester-cli")), "update", "--swap", str(plan)], env=updater.child_env(),
                              cwd=home, timeout=240, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(f"{was} -> {to}: code {done.returncode} after {time.monotonic() - t:.1f} s, now {seen()!r}", (done.stdout + done.stderr)[-1500:], flush=True)
        close()
        return done.returncode

    slot = lambda v: home / "updates" / v / name  # noqa: E731
    copy(slot("0.0.2"))
    mark(slot("0.0.2"), "two")
    assert swap(slot("0.0.2"), "0.0.1", "0.0.2", False) == 0 and seen() == "two"
    assert json.loads((home / "updates" / "state.json").read_text())["previous"] == "0.0.1"
    said = subprocess.run([str(updater.program(place, "jester-cli")), "update", "--back"], env=updater.child_env(), cwd=home, timeout=60,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("back:", said.returncode, (said.stdout + said.stderr).strip(), flush=True)
    state = lambda: json.loads((home / "updates" / "state.json").read_text())  # noqa: E731
    end = time.monotonic() + 150
    while state()["previous"] and time.monotonic() < end:
        time.sleep(0.5)
    print(f"now {seen()!r}, {state()}", flush=True)
    assert seen() == "one" and not state()["previous"]
    close()
    copy(slot("0.0.3"))
    mark(slot("0.0.3"), "three")
    bad = updater.program(slot("0.0.3"), "Jester")
    if sys.platform == "win32":
        shutil.copy2(Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe", bad)       # a program that ends at once
    else:
        bad.write_text("#!/bin/sh\nexit 3\n")
    assert swap(slot("0.0.3"), "0.0.1", "0.0.3", False) == 1 and seen() == "one"
    assert "start" in json.loads((home / "updates" / "state.json").read_text())["told"]["why"]
    close()
    part = updater.parts(place)[-1]
    shutil.copytree(place / part, place / (part + ".new"), symlinks=True)
    os.rename(place / part, place / (part + ".old"))
    (home / "updates" / "swap.json").write_text(json.dumps({"root": str(place), "from": "0.0.1", "to": "0.0.3", "back": False, "nonce": "cut",
                                                            "pid": 2**22 + 5, "step": "exchange"}), encoding="utf-8")
    done = subprocess.run([str(updater.program(slot("0.0.3"), "jester-cli")), "update", "--recover"], env=updater.child_env(), cwd=home, timeout=120,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("cut off, then recovered: code", done.returncode, (done.stdout + done.stderr)[-1500:], f"now {seen()!r}", flush=True)
    assert done.returncode == 0 and seen() == "one" and not (home / "updates" / "swap.json").exists()
    left = sorted(p.name for p in inside.parent.iterdir()) if sys.platform == "darwin" else sorted(p.name for p in place.iterdir())
    assert not [n for n in left if n.endswith((".old", ".new"))], left
    assert (home / "config.toml").read_text(encoding="utf-8") == MINE
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
