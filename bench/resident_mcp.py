"""Linux disposable Xvfb only. Exercise the resident MCP path with real XTerm and simulated consent."""
import argparse
import asyncio
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


async def exercise(address, row):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from jester_desktop.agent_link import command

    cmd = command(address)
    t0 = time.perf_counter()
    params = StdioServerParameters(command=cmd[0], args=cmd[1:])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        names = {t.name for t in (await client.list_tools()).tools}
        assert {"jester_info", "jester_task", "jester_cancel", "jester_status"} <= names
        row["connect_ms"] = round((time.perf_counter()-t0)*1000, 3)

        async def call(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            assert not result.isError
            return json.loads(result.content[0].text)

        assert (await call("jester_info"))["tasks"]
        req = await call("jester_task", task="Open XTerm")
        assert req["state"] == "pending"
        assert (await call("jester_cancel", task_id=req["task_id"]))["state"] == "cancelled"
        row["cancelled"] = 1
        start = time.perf_counter()
        req = await call("jester_task", task="Open XTerm")
        while req["state"] in ("pending", "running", "review"):
            await asyncio.sleep(0.05)
            req = await call("jester_status", task_id=req["task_id"])
        row.update(task_ms=round((time.perf_counter()-start)*1000, 3), state=req["state"], calls=req.get("calls"))
        assert req["state"] == "done" and req["calls"] == 0
        assert "jester_screenshot" in names
        start = time.perf_counter()
        req = await call("jester_screenshot")
        while req["state"] in ("pending", "running", "review"):
            await asyncio.sleep(0.05)
            reply = await client.call_tool("jester_status", {"task_id": req["task_id"]})
            req = reply.structuredContent
        row["image_state"] = req["state"]
        assert req["state"] == "done"
        import base64
        import io
        from PIL import Image
        image = Image.open(io.BytesIO(base64.b64decode(reply.content[1].data)))
        assert image.format == "PNG" and image.width <= 640 and image.height <= 360
        assert len(image.getcolors(1_000_000)) > 1
        row["image_ms"] = round((time.perf_counter()-start)*1000, 3)


def trial(row):
    from jester_core.config import load
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_desktop import launcher
    from jester_desktop.app import DesktopApp
    from PySide6.QtWidgets import QMessageBox

    cfg = load(overrides={"log": {"enabled": False}, "browser": {"enabled": False},
                          "roles": {"planner": ["fake:m"]}})
    router = Router(cfg, providers={"fake": FakeProvider("fake", script=[])})
    desktop = DesktopApp(cfg, router=router, resident=True)
    desktop.open_tools(agents=True)
    w = desktop._tools
    try:
        assert not launcher._list()
        w.agent_preview.setChecked(True)
        w.agent_enable.click()
        link = w.agent_link
        w.close()
        def run():
            asyncio.run(asyncio.wait_for(exercise(link.address, row), timeout=25))

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(run)
            while not future.done():
                desktop.qapp.processEvents()
                if link.box and link.box.button(QMessageBox.StandardButton.Yes).isEnabled():
                    yes = link.box.windowTitle().endswith(("external task?", "External observation", "Share this preview?"))
                    link.box.button(QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No).click()
                time.sleep(.005)
            wins = launcher._list()
            row["windows"] = sum("xterm" in win.app.lower() for win in wins or [])
            future.result()
            assert row["windows"] == 1
    finally:
        desktop.quit()
        router.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    if not args.child:
        if sys.platform != "linux" or args.out.exists():
            p.error("Use Linux and a new output file")
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, JESTER_HOME=home, QT_QPA_PLATFORM="offscreen", HOME=home,
                       JESTER_BENCH_X11="1")
            sys.exit(subprocess.call(["xvfb-run", "-a", sys.executable, __file__, "--child", "--out", str(args.out)], env=env))
    if os.environ.get("JESTER_BENCH_X11") != "1":
        p.error("Use the automatic Xvfb wrapper")
    wm = subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = dict(revision=subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip(),
                connect_ms="", cancelled=0, task_ms="", state="error", calls="", windows="", image_state="", image_ms="", ok=0)
    try:
        time.sleep(.4)
        trial(data)
        data["ok"] = 1
    finally:
        wm.terminate()
        wm.wait(timeout=5)
        with args.out.open("x", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(data), lineterminator="\n")
            writer.writeheader()
            writer.writerow(data)
