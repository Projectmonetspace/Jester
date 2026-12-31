"""Everyday browser orders in a real browser: "new tab", "next tab", "reload the page". No model, network or audio.

xvfb-run -a dbus-run-session -- sh -c 'openbox & exec python bench/shortcuts.py --browser /path/to/chromium --out timings.csv'
With --bar the same in the whole app, through the command bar. Only on a display of its own: it presses real keys. The browser itself says what happened (its debugging port, a temporary
profile, and a page on this computer that counts how often it is loaded). pressed_ms: from the words to the key press.
elapsed_ms: to the end of the task.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

# Each round starts and ends with the page in front: the last "next tab" goes from the last tab round to the first.
ORDERS = [("reload the page", "loaded"), ("refresh", "loaded"), ("new tab", "tabs+1"), ("previous tab", "other"),
          ("naya tab kholo", "tabs+1"), ("next tab", "other")]
loads: list[float] = []


class Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/":
            loads.append(time.monotonic())
        self.send_response(200 if self.path == "/" else 404)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<title>Start</title><h1>Start</h1>")

    def log_message(self, *args: object) -> None:
        pass


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--browser", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--bar", action="store_true", help="give each order through Jester's command bar, in the whole app: the bar has the keyboard first")
    args = p.parse_args()
    home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["JESTER_HOME"] = home.name
    from jester_core.config import load
    from jester_core.loop import Agent, NullInteraction
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_desktop import launcher
    from jester_desktop.app import ensure_qapp
    from jester_desktop.device import DesktopDevice
    ensure_qapp()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = subprocess.Popen([args.browser, "--no-sandbox", "--no-first-run", "--force-renderer-accessibility", "--disable-gpu",
                                f"--user-data-dir={home.name}/profile", f"--remote-debugging-port={port}",
                                f"http://127.0.0.1:{server.server_port}/"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def tabs() -> list[str]:            # the one in front first
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
            return [t["id"] for t in json.load(r) if t["type"] == "page"]
    router = None
    try:
        for _ in range(100):
            try:
                if tabs():
                    break
            except OSError:
                pass
            time.sleep(0.1)
        cfg = load(overrides={"roles": {"planner": ["fake:m"]}, "log": {"enabled": False}})
        fake = FakeProvider("fake", script=[{"action": "done", "summary": "asked", "success": False}] * 99)
        router = Router(cfg, providers={"fake": fake})
        app = None
        if args.bar:
            from jester_desktop.app import DesktopApp
            app = DesktopApp(cfg, router=router, resident=True)
            app.session.show_ready()
        device = app.session.device if app else DesktopDevice(cfg.desktop)
        for _ in range(60):
            if device.observe().app:
                break
            time.sleep(0.25)
        pressed: list[float] = []
        perform = device.perform

        def noted(action, points):
            pressed.append(time.perf_counter())
            return perform(action, points)
        device.perform = noted
        rows = []

        def turn(until, limit: float = 8.0) -> bool:
            end = time.monotonic() + limit
            while not until() and time.monotonic() < end:
                app.qapp.processEvents()
                time.sleep(0.001)
            return bool(until())

        def through_the_bar(order: str) -> tuple[float, bool]:
            """From Enter in the bar. Only where the bar really had the keyboard before."""
            app.bar.open()
            had = turn(lambda: (w := launcher.with_keyboard()) is not None and not w.app, 3)
            turn(lambda: False, 0.1)
            ended.clear()
            t = time.perf_counter()
            app.bar.submit_now(order)
            return t, turn(ended.is_set) and had and ended_well[-1]
        ended, ended_well = threading.Event(), []
        if app:
            told = app.session.on_finished

            def finished(result):
                ended_well.append(result.success)
                ended.set()
                told(result)
            app.session.on_finished = finished
        for n in range(args.rounds):
            for order, expected in ORDERS:
                before, asked, loaded = tabs(), len(fake.requests), len(loads)
                pressed.clear()
                if app:
                    t, success = through_the_bar(order)
                    ms = (time.perf_counter() - t) * 1000
                    turn(lambda: False, 0.4)
                else:
                    t = time.perf_counter()
                    success = Agent(cfg, device, NullInteraction(), router).run(order).success
                    ms = (time.perf_counter() - t) * 1000
                    time.sleep(0.4)
                after, calls = tabs(), len(fake.requests) - asked
                right = {"tabs+1": len(after) == len(before) + 1, "other": set(after) == set(before) and after[0] != before[0],
                         "loaded": after == before and len(loads) == loaded + 1}[expected]
                rows.append(dict(round=n + 1, order=order, pressed_ms=round((pressed[0] - t) * 1000) if pressed else "",
                                 elapsed_ms=round(ms), model_calls=calls, expected=expected,
                                 ok=int(success and right and not calls and len(pressed) == 1)))
                print(rows[-1], flush=True)
        with args.out.open("x", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        return int(not all(r["ok"] for r in rows))
    finally:
        if router is not None:
            router.close()
        server.shutdown()
        browser.terminate()
        browser.wait(10)


if __name__ == "__main__":
    sys.exit(main())
