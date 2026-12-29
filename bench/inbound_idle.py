"""Measure a Linux MCP child's idle CPU and private memory after connecting. No task submissions."""
import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from jester_core.tools.mcp import Server


def sample(pid):
    root = Path("/proc") / str(pid)
    stats = (root / "stat").read_text().rsplit(")", 1)[1].split()
    cpu = int(stats[11]) + int(stats[12])
    private = sum(int(line.split()[1]) for line in (root / "smaps_rollup").read_text().splitlines()
                  if line.startswith(("Private_Clean:", "Private_Dirty:")))
    return cpu, private


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=5)
    args = parser.parse_args()
    if sys.platform != "linux" or args.seconds < 1:
        parser.error("Needs Linux and at least one second per observation")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    hz = os.sysconf("SC_CLK_TCK")
    with args.out.open("x", newline="", encoding="utf8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow("revision round enabled hz elapsed_s ticks private_start_kib private_end_kib ok".split())
        for n in range(1, 5):
            for enabled in (n % 2, 1 - n % 2):
                cmd = ["-m", "jester_desktop.cli", "mcp-stdio", "--require-launcher", sys.executable]
                if enabled:
                    cmd.append("--allow-window-requests")
                with tempfile.TemporaryDirectory() as home:
                    server = Server("local", {"command": sys.executable, "args": cmd,
                                             "env": {"JESTER_HOME": home, "QT_QPA_PLATFORM": "offscreen"}})
                    metrics = [None] * 4
                    ok = False
                    try:
                        server.connect()
                        if server.state != "on":
                            raise RuntimeError("MCP connection failed")
                        info = next(t for t in server.raw_tools if t["name"] == "jester_info")
                        before = json.loads(server.call(info, {}))
                        pid = server._t.proc.pid
                        time.sleep(0.5)
                        cpu, mem = sample(pid)
                        start = time.monotonic()
                        time.sleep(args.seconds)
                        spent, end = sample(pid)
                        metrics = [round(time.monotonic() - start, 4), spent - cpu, mem, end]
                        after = json.loads(server.call(info, {}))
                        ok = before == after and before["window_requests"] is bool(enabled)
                        if not ok:
                            raise RuntimeError("MCP capabilities changed")
                    finally:
                        server.close()
                        writer.writerow([revision, n, enabled, hz, *metrics, int(ok)])
                        f.flush()


if __name__ == "__main__":
    main()
