"""Optional integration test with the official MCP Python client. Run with 'mcp' installed."""
import argparse
import asyncio
import csv
import json
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def trial(enabled, row):
    with tempfile.TemporaryDirectory() as home:
        args = ["-m", "jester_desktop.cli", "mcp-stdio"]
        if enabled:
            args.append("--allow-window-requests")
        config = StdioServerParameters(command=sys.executable, args=args,
                                       env={"JESTER_HOME": home, "QT_QPA_PLATFORM": "offscreen"})
        start = time.perf_counter()
        async with stdio_client(config) as streams, ClientSession(*streams) as client:
            info = await client.initialize()
            row["protocol"] = info.protocolVersion
            tools = await client.list_tools()
            row["connect_ms"] = round((time.perf_counter() - start) * 1000, 3)
            assert len(tools.tools) == (4 if enabled else 1)
            meta = json.loads((await client.call_tool("jester_info", {})).content[0].text)
            assert meta["screen_access"] is False and meta["window_requests"] == enabled
            invalid = await client.call_tool("jester_minimize", {"app": "other" if enabled else "chrome"})
            assert invalid.isError
            if enabled:
                item = await client.call_tool("jester_minimize", {"app": "chrome"})
                ticket = json.loads(item.content[0].text)
                assert ticket["state"] == "pending"
                arg = {"task_id": ticket["task_id"]}
                for name in ("jester_cancel", "jester_status"):
                    result = await client.call_tool(name, arg)
                    assert json.loads(result.content[0].text)["state"] == "cancelled"


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    with args.out.open("x", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, "revision sdk run enabled protocol connect_ms ok".split(), lineterminator="\n")
        writer.writeheader()
        for run in range(1, 4):
            for enabled in (bool(run % 2), not run % 2):
                row = dict(revision=revision, sdk=version("mcp"), run=run, enabled=int(enabled), ok=0)
                try:
                    await asyncio.wait_for(trial(enabled, row), timeout=15)
                    row["ok"] = 1
                finally:
                    writer.writerow(row)
                    f.flush()


if __name__ == "__main__":
    asyncio.run(main())
