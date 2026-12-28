"""Offline stdio interoperability. Metadata and cancellation only. Never grants approval."""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from jester_core.tools.mcp import Server


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    with args.out.open("x", newline="", encoding="utf8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("revision", "run", "enabled", "start_ms", "info_ms", "cancel_ms", "ok"))
        for i in range(1, 6):
            for enabled in (bool(i % 2), not i % 2):
                cmd = ["-m", "jester_desktop.cli", "mcp-stdio"]
                if enabled:
                    cmd.append("--allow-window-requests")
                with tempfile.TemporaryDirectory() as home:
                    server = Server("trial", {"command": sys.executable, "args": cmd,
                                              "env": {"JESTER_HOME": home, "QT_QPA_PLATFORM": "offscreen"}})
                    ms = info = cancel = None
                    ok = False
                    try:
                        t = time.perf_counter()
                        server.connect()
                        ms = round((time.perf_counter() - t) * 1000, 3)
                        tools = {item["name"]: item for item in server.raw_tools}
                        t = time.perf_counter()
                        result = json.loads(server.call(tools["jester_info"], {}))
                        info = round((time.perf_counter() - t) * 1000, 3)
                        if result["window_requests"] != enabled:
                            raise RuntimeError("wrong capabilities")
                        if enabled:
                            req = json.loads(server.call(tools["jester_minimize"], {"app": "chrome"}))
                            t = time.perf_counter()
                            response = server.call(tools["jester_cancel"], {"task_id": req["task_id"]})
                            cancel = round((time.perf_counter() - t) * 1000, 3)
                            if json.loads(response)["state"] != "cancelled":
                                raise RuntimeError("request not cancelled")
                        ok = True
                    finally:
                        server.close()
                        writer.writerow((revision, i, enabled, ms, info, cancel, ok))


if __name__ == "__main__":
    main()
