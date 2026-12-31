"""Local MCP discovery with installed Claude Code, OpenCode, OpenClaw and Cursor CLIs, temporary homes, no model.
python bench/mcp_clients.py --out discovery.csv
Only trust the benchmark's empty, temporary client working directory.
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from jester_desktop.agent_link import AgentLink, DesktopSession, snippet
from jester_desktop.app import ensure_qapp


PROGRAMS = {"Claude Code": "claude", "OpenCode": "opencode", "OpenClaw": "openclaw", "Cursor": "cursor-agent"}
ASKS = {"Claude Code": ("mcp", "list"), "OpenCode": ("mcp", "list"), "OpenClaw": ("mcp", "probe", "jester", "--json"),
        "Cursor": ("mcp", "list-tools", "jester")}
FOUND = {"OpenClaw": b"jester_status", "Cursor": b"jester_status"}      # these name the tools they got; the others say "connected"


def discover(client, address, token, row):
    program = shutil.which(PROGRAMS[client])
    if not program:
        raise RuntimeError(f"Missing {client}")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        working = root / "empty"
        working.mkdir()
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LD_LIBRARY_PATH") if k in os.environ}
        env.update(HOME=str(root), JESTER_HOME=str(root), QT_QPA_PLATFORM="offscreen",
                   CLAUDE_CONFIG_DIR=str(root), DISABLE_AUTOUPDATER="1",
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", OPENCODE_DISABLE_AUTOUPDATE="1",
                   OPENCODE_DISABLE_MODELS_FETCH="1", NO_COLOR="1")
        settings = json.loads(snippet(client, address, token))
        if client == "Claude Code":
            settings["projects"] = {str(working): {"hasTrustDialogAccepted": True}}
            (root / ".claude.json").write_text(json.dumps(settings))
        elif client == "OpenClaw":
            (root / ".openclaw").mkdir()
            (root / ".openclaw" / "openclaw.json").write_text(json.dumps(settings))
        elif client == "Cursor":
            (root / ".cursor").mkdir()
            (root / ".cursor" / "mcp.json").write_text(json.dumps(settings))
        else:
            (root / ".config" / "opencode").mkdir(parents=True)
            (root / ".config" / "opencode" / "opencode.json").write_text(json.dumps(settings))

        def run(*args):
            return subprocess.run([program, *args], env=env, cwd=working, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=60)

        said = run("--version").stdout.decode().split()
        row["version"] = next((w for w in said if w[:1].isdigit()), said[0])
        if client == "Cursor":
            run("mcp", "enable", "jester")              # its own list of approved servers
        start = time.perf_counter()
        result = run(*ASKS[client])
        row["wall_ms"] = round((time.perf_counter() - start) * 1000, 3)
        row["exit_code"] = result.returncode
        # Clients can echo the full command including the temporary session capability.
        # Do not save, print or forward the output, even when discovery fails.
        status = (result.stdout + result.stderr).lower()
        row["listed"] = int(b"jester" in status)
        if client in FOUND:
            row["connected"] = int(FOUND[client] in status)
        else:
            row["connected"] = int(b"connected" in status and b"disconnected" not in status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--clients", nargs="+", choices=list(PROGRAMS), default=["Claude Code", "OpenCode"])
    args = parser.parse_args()
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = ensure_qapp()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    rpc = DesktopSession.rpc
    fields = "revision client version round exit_code listed connected initialized tools calls wall_ms".split()
    with open(args.out, "x", newline="") as f, ThreadPoolExecutor(1) as pool:
        output = csv.DictWriter(f, fields, lineterminator="\n")
        output.writeheader()
        for index in range(args.rounds):
            for client in args.clients:
                row = dict(revision=revision, client=client, round=index+1, initialized=0, tools=0, calls=0)

                def record(session, msg):
                    reply = rpc(session, msg)
                    if msg["method"] == "initialize" and "result" in reply:
                        row["initialized"] += 1
                    if msg["method"] == "tools/list" and "result" in reply:
                        row["tools"] = len(reply["result"]["tools"])
                    if msg["method"] == "tools/call":
                        row["calls"] += 1
                    return reply

                link = AgentLink(SimpleNamespace(cfg=SimpleNamespace(mode="act"), free=lambda: True,
                                  background=SimpleNamespace(asking=False, _lanes=lambda: ()), _cancel_epoch=0))
                with patch.object(DesktopSession, "rpc", record):
                    try:
                        future = pool.submit(discover, client, link.enable(), link.token, row)
                        while not future.done():
                            app.processEvents()
                            time.sleep(.005)
                        future.result()
                    finally:
                        link.disable()
                        output.writerow(row)
                        f.flush()


if __name__ == "__main__":
    main()
