"""Offline Phase 1 benchmark. Run with the desktop environment installed.

python bench/responsiveness.py --before ../jester-before --out trials.csv
On headless Linux use xvfb-run -a and QT_QPA_PLATFORM=offscreen.
Each trial uses an empty temporary profile. No microphone, hotkeys, live servers or model.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ui():
    from jester_core import config, onboard
    from jester_desktop.app import DesktopApp
    from jester_desktop.measure import memory_mb, since_start

    onboard.settle_hands_free()
    cfg = config.load(overrides={"browser": {"enabled": False}})
    app = DesktopApp(cfg, resident=True)
    try:
        app.add_tray()
        app.session.show_ready()
        for _ in range(5):
            app.qapp.processEvents()
        ready = since_start()
        if not app.hud.isVisible() or app.hud.view.model.state != "ready":
            raise RuntimeError("ready pill missing")
        if ready is None:
            raise RuntimeError("process start time unavailable")
        rows = [dict(case="pill", ms=round(ready * 1000, 3))]
        for i in range(6):
            start = time.perf_counter()
            app.bar.open()
            app.qapp.processEvents()
            rows.append(dict(case="warm_bar" if i else "first_bar", sample=i,
                             ms=round((time.perf_counter() - start) * 1000, 3)))
            if not app.bar.isVisible():
                raise RuntimeError("command bar missing")
            app.bar.close()
            app.qapp.processEvents()
        # Run Qt normally while idle. Exclude the initial event burst.
        app.later(3000, app.qapp.quit)
        app.qapp.exec()
        cpu, start = time.process_time(), time.perf_counter()
        app.later(3000, app.qapp.quit)
        app.qapp.exec()
        elapsed = time.perf_counter() - start
        used = time.process_time() - cpu
        if elapsed < 2.5:
            raise RuntimeError("idle event loop ended early")
        rows.append(dict(case="idle", ms=round(elapsed * 1000, 3),
                         cpu_pct=round(100 * used / elapsed, 4), private_mb=memory_mb()))
        return rows
    finally:
        app.quit()


def commands():
    from jester_core import config
    from jester_core.loop import Agent
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_core.sim import SimDevice
    from jester_core.tools.kit import Kit
    from jester_core.tools.mcp import Connections

    class Pending(Connections):
        waits = 0
        delay = 0

        def wait(self, timeout):
            self.waits += 1
            if self.delay:
                time.sleep(min(timeout, self.delay))

    class Desktop(SimDevice):
        def perform(self, action, points):
            self.dispatch = time.perf_counter()
            return super().perform(action, points)

    cfg = config.load(overrides={"roles": {"planner": ["fake:m"]}, "log": {"enabled": False},
                                 "browser": {"enabled": False}})
    pending, fake = Pending({}), FakeProvider("fake", script=[])
    kit = Kit(cfg, connections=pending)
    router = Router(cfg, providers={"fake": fake})
    rows = []
    try:
        for i in range(11):
            for delay in (0, 0.2):
                dev = Desktop()
                agent = Agent(cfg, dev, router=router, settle_s=0)
                agent.tools = kit.box
                pending.delay, pending.waits = delay, 0
                calls = len(fake.requests)
                cpu, start = time.process_time(), time.perf_counter()
                result = agent.run("scroll down")
                elapsed = time.perf_counter() - start
                used = time.process_time() - cpu
                calls = len(fake.requests) - calls
                ok = (result.success and not calls and len(dev.performed) == 1
                      and dev.performed[0][0].get("action") == "scroll"
                      and dev.performed[0][0].get("direction") == "down")
                rows.append(dict(case="pending" if delay else "ready", sample=i,
                                 ms=round(elapsed * 1000, 3), cpu_ms=round(used * 1000, 3),
                                 dispatch_ms=round((dev.dispatch - start) * 1000, 3) if dev.performed else None,
                                 waits=pending.waits, calls=calls, actions=len(dev.performed), ok=ok))
        return rows
    finally:
        router.close()
        kit.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--only", choices=["ui", "commands"])
    p.add_argument("--child", choices=["ui", "commands"], help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.child:
        sys.path[:0] = [str(Path.cwd() / part) for part in ("core", "desktop")]
        import jester_core
        if not Path(jester_core.__file__).resolve().is_relative_to(Path.cwd() / "core"):
            raise RuntimeError("wrong source checkout")
        print(json.dumps(ui() if args.child == "ui" else commands()))
        return
    if args.out is None or args.rounds < 1:
        p.error("provide --out and a positive number of rounds")
    builds = [("candidate", ROOT)]
    if args.before:
        builds.insert(0, ("baseline", args.before.resolve()))
    failed = False
    with args.out.open("x", newline="", encoding="utf-8") as f:
        fields = "build revision round case sample ms dispatch_ms cpu_ms cpu_pct private_mb waits calls actions ok error"
        writer = csv.DictWriter(f, fields.split(), lineterminator="\n")
        writer.writeheader()
        for i in range(1, args.rounds + 1):
            for name, root in builds[::1 if i % 2 else -1]:
                revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
                print(name, revision[:8], i, flush=True)
                for mode in ([args.only] if args.only else ["commands", "ui"]):
                    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
                        env = dict(os.environ, JESTER_HOME=home, JESTER_SPEC_DIR=str(root / "spec"))
                        try:
                            data = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), "--child", mode],
                                                           cwd=root, env=env, text=True, timeout=60)
                            rows = json.loads(data.splitlines()[-1])
                        except (subprocess.SubprocessError, ValueError, IndexError) as exc:
                            rows = [dict(case=mode, ok=False, error=type(exc).__name__)]
                        for row in rows:
                            row.setdefault("ok", True)
                            failed |= not row["ok"]
                            writer.writerow(dict(build=name, revision=revision, round=i, **row))
                        f.flush()
    if failed:
        raise SystemExit("Trial failure. Review the CSV and stderr.")


if __name__ == "__main__":
    main()
