"""Linux integration check with the installed Codex client, a temporary home and no inference."""

import argparse
import asyncio
import csv
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from jester_desktop.agent_link import AgentLink, snippet
from jester_desktop.app import ensure_qapp


async def check(address, token, row):
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        env = {
            k: os.environ[k]
            for k in ("PATH", "LANG", "LD_LIBRARY_PATH")
            if k in os.environ
        }
        env.update(
            HOME=tmp, CODEX_HOME=tmp, QT_QPA_PLATFORM="offscreen", JESTER_HOME=tmp
        )
        Path(tmp, "config.toml").write_text(snippet("Codex", address, token))
        p = await asyncio.create_subprocess_exec(
            "codex",
            "app-server",
            cwd=tmp,
            env=env,
            stdin=-1,
            stdout=-1,
            stderr=subprocess.DEVNULL,
        )

        async def call(i, method, params):
            msg = dict(method=method, params=params)
            if i:
                msg["id"] = i
            p.stdin.write((json.dumps(msg) + "\n").encode())
            await p.stdin.drain()
            while i:
                out = json.loads(await asyncio.wait_for(p.stdout.readline(), 12))
                if out.get("id") == i:
                    if "error" in out:
                        raise RuntimeError(method)
                    return out["result"]

        try:
            await call(
                1,
                "initialize",
                {
                    "clientInfo": {
                        "name": "jester_test",
                        "title": "test",
                        "version": "1",
                    }
                },
            )
            await call(None, "initialized", {})
            data = await call(
                2, "thread/start", dict(ephemeral=True, cwd=tmp, sandbox="read-only")
            )
            tid = data["thread"]["id"]
            data = await call(3, "mcpServerStatus/list", dict(threadId=tid))
            found = next(s for s in data["data"] if s["name"] == "jester")
            row["discovered"] = len(found["tools"])
            row["connect_ms"] = round((time.perf_counter() - start) * 1000, 3)

            async def tool(i, name, **args):
                r = await call(
                    i,
                    "mcpServer/tool/call",
                    dict(threadId=tid, server="jester", tool=name, arguments=args),
                )
                return json.loads(r["content"][0]["text"])

            assert (await tool(4, "jester_info"))["tasks"]
            row["info"] = 1
            data = await call(7, "mcpServerStatus/list", dict(threadId=tid))
            found = next(s for s in data["data"] if s["name"] == "jester")
            row["ready"] = len(found["tools"])
            assert set(found["tools"]) == {
                "jester_status",
                "jester_cancel",
                "jester_info",
                "jester_task",
            }
            assert row["discovered"] == 4
            t = await tool(5, "jester_task", task="Open XTerm")
            assert t["state"] == "pending"
            start = time.perf_counter()
            assert (await tool(6, "jester_cancel", task_id=t["task_id"]))[
                "state"
            ] == "cancelled"
            row["cancel_ms"] = round((time.perf_counter() - start) * 1000, 3)
            row["ok"] = 1
        finally:
            if p.returncode is None:
                p.terminate()
                try:
                    await asyncio.wait_for(p.wait(), 4)
                except asyncio.TimeoutError:
                    p.kill()
                    await p.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = ensure_qapp()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    version = subprocess.check_output(["codex", "--version"], text=True).strip()
    with open(args.out, "x", newline="") as output, ThreadPoolExecutor(1) as pool:
        writer = csv.DictWriter(
            output,
            fieldnames="revision version discovered connect_ms info ready cancel_ms ok".split(),
            lineterminator="\n",
        )
        writer.writeheader()
        for _ in range(3):
            link = AgentLink(
                SimpleNamespace(
                    cfg=SimpleNamespace(mode="act"),
                    free=lambda: True,
                    background=SimpleNamespace(asking=False, _lanes=lambda: ()),
                    _cancel_epoch=0,
                )
            )
            row = dict(revision=revision, version=version, ok=0)
            try:
                f = pool.submit(
                    asyncio.run, asyncio.wait_for(check(link.enable(), link.token, row), 45)
                )
                while not f.done():
                    app.processEvents()
                    time.sleep(0.005)
                f.result()
            finally:
                link.disable()
                writer.writerow(row)
                output.flush()


if __name__ == "__main__":
    main()
