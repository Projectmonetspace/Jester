"""The real packaged programs through the swap of an update: python packaging/try_update.py dist/Jester EMPTY_FOLDER

    1. a copy of the build is replaced by another copy; the new one starts and says so
    2. back to the one before, with the program's own `update --back`
    3. a version whose program is broken: it is taken out again and the old one opens
    4. one that was cut off in the middle, as by a power cut: what the next sign-in starts puts it right
    5. the folder is moved, as people do with a portable copy: after one start there, what the configuration names leads to it again
The whole time a program that was connected before (Codex, say) keeps its bridge open, which runs from the folder that is replaced: it has to go on.
On Windows the programs are really in use here, which play programs in a test can't show."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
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
    class Bridge:
        """What a connected program starts, as its configuration says, and keeps for hours."""
        def __init__(self, command: Path | None = None) -> None:
            self.n, self.got = 0, queue.Queue()
            self.p = subprocess.Popen([str(command or updater.program(place, "jester-cli")), "mcp-stdio", "--client", "codex", "--at", str(home / "external-agents")], env=updater.child_env(), cwd=home,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            threading.Thread(target=lambda: [self.got.put(json.loads(line)) for line in self.p.stdout], daemon=True).start()
            self.ask("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "try", "version": "1"})
            self.p.stdin.write(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}\n')

        def ask(self, method: str, **params):
            self.n += 1
            self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}).encode() + b"\n")
            self.p.stdin.flush()
            while (doc := self.got.get(timeout=40)).get("id") != self.n:
                pass
            return doc

        def goes_on(self, when: str) -> None:
            tools = [t["name"] for t in self.ask("tools/list")["result"]["tools"]]
            said = self.ask("tools/call", name="jester_info", arguments={})["result"]["content"][0]["text"]
            print(f"the bridge {when}: {len(tools)} tools, says {said[:60]!r}", flush=True)
            assert "jester_info" in tools and self.p.poll() is None

        def ended(self, when: str) -> None:
            print(f"the bridge {when}: ended with {self.p.wait(20)}", flush=True)
            assert self.p.returncode == 0

    (home / "external-agents").mkdir(exist_ok=True)
    bridge = Bridge()
    bridge.goes_on("before")
    copy(slot("0.0.2"))
    mark(slot("0.0.2"), "two")
    assert swap(slot("0.0.2"), "0.0.1", "0.0.2", False) == 0 and seen() == "two"
    assert json.loads((home / "updates" / "state.json").read_text())["previous"] == "0.0.1"
    if sys.platform == "win32":     # no folder can be moved there while a program runs from it
        bridge.ended("after the update")
        age = home / "external-agents" / "leaving"
        os.utime(age, (time.time() - 60,) * 2)
        bridge = Bridge()
        bridge.goes_on("started again after the update")
    else:
        bridge.goes_on("after the update")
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
    if sys.platform == "win32":
        bridge.ended("after going back")
        os.utime(age, (time.time() - 60,) * 2)
    else:
        bridge.goes_on("after going back")
    fresh = Bridge()                # a program that starts now gets the files that are there now
    fresh.goes_on("started anew")
    for b in (fresh,) if sys.platform == "win32" else (bridge, fresh):
        b.p.stdin.close()
        assert b.p.wait(20) == 0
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

    from jester_desktop import agent_home
    agent_home.remember("codex", name="Codex")
    named = agent_home._link() / updater.program(place, "jester-cli").name      # what a configuration holds

    def opened(at: Path) -> None:
        subprocess.Popen([str(updater.program(at, "Jester"))], env=updater.child_env(), cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 90
        while not (named.exists() and named.samefile(updater.program(at, "jester-cli"))):
            assert time.monotonic() < end, f"the link doesn't lead to {at.parent.name}"
            time.sleep(0.5)
        b = Bridge(named)
        b.goes_on(f"by the name in the configuration, from {at.parent.name!r}")
        b.p.stdin.close()
        assert b.p.wait(20) == 0
        nonlocal place
        place = at
        close()
    opened(place)
    elsewhere = work / "moved here" / name
    elsewhere.parent.mkdir()
    os.rename(place, elsewhere)
    assert not named.exists()           # until Jester was started there once
    opened(elsewhere)
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
