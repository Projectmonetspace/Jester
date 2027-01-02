"""What it costs a connected program to see and use the screen: time, size, processor and memory, over the real bridge, without any model.

python bench/agent_eyes.py --place "Windows 11, GitHub machine" --out lab [--rounds 8] [--cores 1]
(on Linux: xvfb-run -a -s "-screen 0 1280x860x24" dbus-run-session -- python bench/agent_eyes.py …, with openbox and gnome-calculator)

What is real: Jester with its windows, the bridge as a process of its own, the calculator, the clicks. What is played: the program that asks; it sends
what Codex sends. Each row is a median and a worst of --rounds. "economy" is what Jester takes by itself on a Pentium, Celeron or a computer with
little memory; --cores 1 also leaves this process one core of the processor here, which is not the same as such a computer.
"idle" rows: 10 s in Jester's own event loop with nothing asked. "looks" counts pictures Jester took of the screen in that time.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import queue
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="jester-eyes-")
os.environ |= {"JESTER_HOME": HOME, "XDG_DATA_HOME": f"{HOME}/data", "XDG_CONFIG_HOME": f"{HOME}/config"}
os.environ.pop("OPENROUTER_API_KEY", None)          # Direct Control has to work without any


def mac() -> dict:
    """What a Mac says about its windows, and whether it lets Jester read them."""
    import Quartz
    from AppKit import NSWorkspace
    from ApplicationServices import AXIsProcessTrusted

    from jester_desktop import launcher
    from jester_desktop.a11y import ax
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    asked = ax.front_app()
    return {"system": asked and str(asked.localizedName()), "program": front and str(front.localizedName()), "is this one": bool(front and front.processIdentifier() == os.getpid()), "controls allowed": bool(AXIsProcessTrusted()),
            "pictures allowed": bool(Quartz.CGPreflightScreenCaptureAccess()), "open": [w.app for w in launcher._list() or ()], "keyboard": launcher.with_keyboard(), "first": launcher.in_front(),
            "running": [str(a.localizedName()) + ("*" if a.isActive() else "") for a in NSWorkspace.sharedWorkspace().runningApplications() if a.activationPolicy() == 0]}


class Program:
    """A program that starts the bridge as its configuration says."""

    def __init__(self, command):
        t0 = time.monotonic()
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.got, self.n = queue.Queue(), 0
        threading.Thread(target=self._read, daemon=True).start()
        self.hello = self.ask("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "codex-mcp-client", "version": "1"})
        self._say({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.ready = time.monotonic() - t0
        self.ask("tools/list")
        self.listed = time.monotonic() - t0

    def _read(self):
        for line in self.proc.stdout:
            self.got.put(json.loads(line))

    def _say(self, doc):
        self.proc.stdin.write(json.dumps(doc).encode() + b"\n")
        self.proc.stdin.flush()

    def ask(self, method, **params):
        self.n += 1
        self._say({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        while True:
            doc = self.got.get(timeout=40)
            if doc.get("id") == self.n:
                return doc["result"]

    def call(self, tool, **args):
        got = self.ask("tools/call", name=tool, arguments=args)
        text = got["content"][0]["text"]
        try:
            said = json.loads(text)
        except ValueError:
            said = {"error": text}
        while said.get("state") in ("queued", "running", "waiting"):        # nobody is asked here, so this is only a slow one
            got = self.ask("tools/call", name="jester_status", arguments={"task_id": said["task_id"]})
            said = json.loads(got["content"][0]["text"])
        return said, len(text), sum(len(c["data"]) * 3 // 4 for c in got["content"] if c["type"] == "image")


def memory(pid: int) -> float:
    """Memory this process holds itself, in MB."""
    if sys.platform == "linux":
        return next(int(x.split()[1]) for x in Path(f"/proc/{pid}/status").read_text().splitlines() if x.startswith("VmRSS")) / 1024
    if sys.platform == "darwin":
        return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout or 0) / 1024
    return int(subprocess.run(["powershell", "-NoProfile", "-c", f"(Get-Process -Id {pid}).WorkingSet64"], capture_output=True, text=True).stdout or 0) / 1048576


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--place", default="")
    ap.add_argument("--out", type=Path, default=Path("lab"))
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--cores", type=int, default=0)
    args = ap.parse_args()
    if args.cores and hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, set(sorted(os.sched_getaffinity(0))[:args.cores]))
    logging.basicConfig(level=logging.ERROR)
    from PySide6 import QtCore
    from jester_core.config import load
    from jester_desktop import agent_home, agent_work
    from jester_desktop.agent_link import AgentLink
    from jester_desktop.app import DesktopApp
    from jester_desktop.capture import Capturer
    from jester_desktop.measure import memory_mb
    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL) if sys.platform == "linux" else None
    cfg = load(None)
    cfg.log["enabled"] = False
    app = DesktopApp(cfg, resident=True)
    rows, looks, asked_models = [], [0], [0]
    real = Capturer.grab

    def counted(self, *a, **k):
        looks[0] += 1
        return real(self, *a, **k)
    Capturer.grab = counted

    def run(job):
        """Jester's own event loop goes on here while `job` runs beside it."""
        loop, out = QtCore.QEventLoop(), []

        def body():
            try:
                out.append((True, job()))
            except Exception as e:  # noqa: BLE001
                out.append((False, e))
            QtCore.QMetaObject.invokeMethod(loop, "quit", QtCore.Qt.ConnectionType.QueuedConnection)
        t = threading.Thread(target=body, daemon=True)
        QtCore.QTimer.singleShot(0, t.start)
        loop.exec()
        if not out[0][0]:
            raise out[0][1]
        return out[0][1]

    def row(profile, name, **what):
        rows.append({"place": args.place, "cores": args.cores or os.cpu_count(), "profile": profile, "what": name, **what})
        print({k: v for k, v in rows[-1].items() if k not in ("place", "cores")}, flush=True)

    def idle(profile, name):
        looks[0] = 0
        cpu, t0 = time.process_time(), time.monotonic()
        run(lambda: time.sleep(10))
        row(profile, name, cpu_percent=round(100 * (time.process_time() - cpu) / (time.monotonic() - t0), 2), memory_mb=round(memory_mb() or 0, 1), looks=looks[0])

    run(lambda: time.sleep(1))
    idle("", "idle, no program connected")
    link = AgentLink(app.session)
    p = link.connect_program("codex")
    link.choose(p, run="direct", share="demand", whole=False)
    link.give(p)
    link.set_policy(p, "full", 60, agent_work.SINGLE)
    c = run(lambda: Program(agent_home.command("codex")))
    row("", "bridge answers", median_ms=round(1000 * c.ready), memory_mb=round(memory(c.proc.pid), 1))
    row("", "bridge lists Jester's tools", median_ms=round(1000 * c.listed))
    idle("", "idle, a program connected, screen on demand")
    said, _, _ = run(lambda: c.call("jester_open_app", app="Calculator"))
    print("opened:", said.get("state"), said.get("summary") or said.get("reason"), flush=True)
    run(lambda: time.sleep(2))
    if sys.platform == "darwin":                        # names of programs only
        print("in front:", run(mac), flush=True)

    def windows():
        """What a real user's Codex couldn't do: minimize the program it sees, show the desktop and say that it is the desktop."""
        calc = next((w["app"] for w in call("jester_windows").get("windows", ()) if "alc" in w["app"]), "")
        desktop = {"win32": "the desktop itself", "darwin": "desktop", "linux": "desktop"}[sys.platform]

        def call_ok(name, tool, right=lambda said: True, **asked):
            t0 = time.monotonic()
            said, _, pic = run(lambda: c.call(tool, **asked))
            ok = said.get("state") in ("done", None) and "error" not in said and right(said) and (asked.get("area") != "screen" or pic > 0)
            row("", "windows: " + name, n=1, median_ms=round(1000 * (time.monotonic() - t0)), said=str(said.get("summary") or said.get("window") or said.get("windows") or "")[:160],
                failed="" if ok else str({k: v for k, v in said.items() if k != "controls"})[:300])
        call_ok("listed by the name you see", "jester_windows", lambda said: bool(calc))
        call_ok("minimize the calculator", "jester_window", action="minimize", app=calc or "Calculator")
        call_ok("restore it", "jester_window", action="restore", app=calc or "Calculator")
        call_ok("show the desktop", "jester_window", lambda said: "desktop is in front" in said.get("summary", ""), action="show_desktop")
        call_ok("see that it is the desktop", "jester_observe", lambda said: desktop in str(said.get("window")), area="screen", detail="both")
        call_ok("show it again", "jester_window", lambda said: "No window" in said.get("summary", ""), action="show_desktop")
        for n in range(5):                              # a Mac once refused to bring it back
            if n:
                call_ok(f"desktop, time {n + 1}", "jester_window", action="show_desktop")
            call_ok(f"the calculator again, time {n + 1}", "jester_window", action="focus", app=calc or "Calculator")
        call_ok("it is in front", "jester_observe", lambda said: "alc" in said.get("app", ""))

    def call(tool, **asked):
        return run(lambda: c.call(tool, **asked))[0]

    row("", "told at the start that it can see and has a cursor", n=1, failed="" if "mouse cursor" in c.hello["instructions"][:512] else "no")
    link.choose(p, whole=True)
    row("", "told by jester_info what it can do now", n=1, failed="" if "area: screen" in call("jester_info").get("how", "") else "no")
    windows()
    link.choose(p, whole=False)

    def timed(profile, name, tool, n=args.rounds, **asked):
        times, cpus, texts, pics, parts, bad = [], [], [], [], [], ""
        for _ in range(n):
            if len(asked.get("steps", ())) > 1:          # 28 digits do not fit. Seen cleared, or it ends as the time before: nothing new to show
                run(lambda: c.call("jester_act", steps=[{"do": "keys", "keys": ["escape"]}], observe="image"))
            cpu, t0 = time.process_time(), time.monotonic()
            said, text, pic = run(lambda: c.call(tool, **asked))
            times.append(1000 * (time.monotonic() - t0))
            cpus.append(1000 * (time.process_time() - cpu))
            texts.append(text)
            pics.append(pic)
            parts.append(dict(link.eyes.timings) if link.eyes else {})
            asked_models[0] += int(said.get("calls") or 0)
            if said.get("state") not in ("done", None) or "error" in said:
                bad = str(said.get("reason") or said.get("summary") or said.get("error"))[:160]
            elif asked.get("observe") == "image" and not pic:
                bad = f"no picture: {said.get('screen') or ('unchanged' if said.get('unchanged') else '')}"[:160]
        mid = lambda key: round(statistics.median(x.get(key, 0) for x in parts), 1)        # noqa: E731
        row(profile, name, n=n, median_ms=round(statistics.median(times)), worst_ms=round(max(times)), cpu_ms=round(statistics.median(cpus)), text_bytes=round(statistics.median(texts)),
            picture_bytes=round(statistics.median(pics)), grab_ms=mid("grab_ms"), controls_ms=mid("a11y_ms"), encode_ms=mid("encode_ms"), memory_mb=round(memory_mb() or 0, 1), failed=bad)
        return said

    for profile, policy in (("as detected", "auto"), ("economy", "economy")):
        app.session.cfg.browser["capacity"] = policy
        if link.eyes:
            link.eyes.parts = link.eyes._parts()
        timed(profile, "jester_info", "jester_info")
        timed(profile, "controls only", "jester_observe", detail="elements")
        said = timed(profile, "picture of the window", "jester_observe", detail="image")
        size = said.get("picture") or {}
        timed(profile, "controls and picture", "jester_observe", detail="both")
        timed(profile, "a part of 120 × 120", "jester_observe", detail="image", region=[0, 0, 120, 120])
        run(lambda: c.call("jester_observe", detail="image"))
        spot = {"do": "click", "x": round(size.get("width", 300) * 0.32), "y": round(size.get("height", 400) * 0.66)}
        seen, _, _ = run(lambda: c.call("jester_observe", detail="elements"))
        five = next((m for x in seen.get("controls", ()) if (m := re.match(r"\[(\d+)\] button “(?:Five|5)”", x))), None)
        if five:                                         # a place could be a gap between two buttons
            spot = {"do": "click", "element": int(five[1])}
        clear = {"do": "keys", "keys": ["escape"]}       # a full display shows no change, and that is waited for
        run(lambda: c.call("jester_act", steps=[clear], observe="image"))
        for see in ("none", "elements", "image"):
            timed(profile, f"one click, then {see}", "jester_act", steps=[spot], observe=see)
            run(lambda: c.call("jester_act", steps=[clear], observe="none"))
        timed(profile, "seven clicks in one call, then a picture", "jester_act", n=max(2, args.rounds // 2), steps=[spot] * 7, observe="image")
        run(lambda: c.call("jester_act", steps=[clear], observe="none"))
        timed(profile, "one key, then a picture", "jester_act", steps=[{"do": "type", "text": "5"}], observe="image")
    run(lambda: time.sleep(8))                          # Jester's bar goes away some seconds after the last step
    idle("", "idle again, after all that")
    row("", "questions to a model by Jester (no key of a model is in this home)", n=asked_models[0])
    c.proc.stdin.close()
    link.close()
    args.out.mkdir(parents=True, exist_ok=True)
    with open(args.out / "eyes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)
    if wm:
        wm.kill()
    os._exit(int(any(r.get("failed") for r in rows)))


if __name__ == "__main__":
    main()
