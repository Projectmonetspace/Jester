"""Linux disposable Xvfb only. Exercise the resident MCP path with real XTerm or Mousepad and simulated consent."""
import argparse
import asyncio
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


async def exercise(address, token, row):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from jester_desktop.agent_link import SESSION_ENV, command

    cmd = command(address)
    t0 = time.perf_counter()
    params = StdioServerParameters(command=cmd[0], args=cmd[1:], env={SESSION_ENV: token})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        names = {t.name for t in (await client.list_tools()).tools}
        assert {"jester_info", "jester_task", "jester_cancel", "jester_status"} <= names
        row["connect_ms"] = round((time.perf_counter()-t0)*1000, 3)

        async def call(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            assert not result.isError
            return json.loads(result.content[0].text)

        async def wait_for(tool, **args):
            status = await call(tool, **args)
            while status["state"] in ("pending", "running", "review"):
                await asyncio.sleep(.05)
                status = await call("jester_status", task_id=status["task_id"])
            assert status["state"] == "done", tool + " " + status["state"]
            return status

        async def controls():
            status = await wait_for("jester_inspect")
            assert "mousepad" in status["app"].lower()
            return {c["name"] for c in status["controls"] if c["enabled"]}

        task = "Open Text Editor Settings" if "editor_ms" in row else "Open XTerm"
        assert (await call("jester_info"))["tasks"]
        req = await call("jester_task", task=task)
        assert req["state"] == "pending"
        assert (await call("jester_cancel", task_id=req["task_id"]))["state"] == "cancelled"
        row["cancelled"] = 1
        start = time.perf_counter()
        req = await call("jester_task", task=task)
        while req["state"] in ("pending", "running", "review"):
            await asyncio.sleep(0.05)
            req = await call("jester_status", task_id=req["task_id"])
        row.update(task_ms=round((time.perf_counter()-start)*1000, 3), state=req["state"], calls=req.get("calls"))
        assert req["state"] == "done" and req["calls"] == 0
        if "editor_ms" in row:
            assert "jester_inspect" in names
            first = await controls()
            assert {"Editor", "View", "Show line numbers"} <= first
            for tab in ("Editor", "View"):
                start = time.perf_counter()
                req = await wait_for("jester_task", task=f"Click the {tab} tab")
                row[tab.lower() + "_ms"] = round((time.perf_counter()-start)*1000, 3)
                row[tab.lower() + "_calls"] = req["calls"]
                page = await controls()
                assert {"Editor", "View"} <= page
                if tab == "Editor":
                    assert "Show line numbers" not in page and len(page - first) >= 2
                else:
                    assert page == first
                row["transitions"] += 1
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
    def choose(request):
        # Deterministic offline planner if a version needs one. No guessed IDs.
        text = request.messages[-1].text
        tab = re.search(r"Click the (Editor|View) tab", text)
        assert tab and "mousepad" in text.lower()
        label = tab[1]
        matches = re.findall(r'\[(\d+)\] tab "' + label + '"', text)
        assert len(matches) == 1
        return json.dumps({"actions": [
            {"action": "click", "target": {"element": int(matches[0])}, "reason": "Selecting " + label},
            {"action": "done", "summary": "Selected " + label, "success": True}]})

    router = Router(cfg, providers={"fake": FakeProvider("fake", responder=choose)})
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
            asyncio.run(asyncio.wait_for(exercise(link.address, link.token, row), timeout=60))

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(run)
            while not future.done():
                desktop.qapp.processEvents()
                if link.box and link.box.button(QMessageBox.StandardButton.Yes).isEnabled():
                    yes = link.box.windowTitle().endswith(("external task?", "External observation", "Share this preview?"))
                    link.box.button(QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No).click()
                time.sleep(.005)
            wins = launcher._list()
            row["windows"] = sum(("mousepad" if "editor_ms" in row else "xterm") in win.app.lower() for win in wins or [])
            future.result()
            assert row["windows"] == 1
    finally:
        desktop.quit()
        router.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--mousepad", action="store_true", help="Switch tabs and read back controls in Mousepad Preferences")
    args = p.parse_args()
    if not args.child:
        if sys.platform != "linux" or args.out.exists():
            p.error("Use Linux and a new output file")
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, JESTER_HOME=home, QT_QPA_PLATFORM="offscreen", HOME=home,
                       JESTER_BENCH_X11="1")
            cmd = ["xvfb-run", "-a", sys.executable, __file__, "--child", "--out", str(args.out)]
            if args.mousepad:
                env.update(XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home, XDG_RUNTIME_DIR=home,
                           LC_ALL="C.UTF-8", XDG_SESSION_TYPE="x11")
                cmd = ["dbus-run-session", "--", *cmd, "--mousepad"]
            sys.exit(subprocess.call(cmd, env=env))
    if os.environ.get("JESTER_BENCH_X11") != "1":
        p.error("Use the automatic Xvfb wrapper")
    wm = subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = dict(revision=subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip(),
                connect_ms="", cancelled=0, task_ms="", state="error", calls="", windows="", image_state="", image_ms="", ok=0)
    if args.mousepad:
        data.update(editor_ms="", editor_calls="", view_ms="", view_calls="", transitions=0)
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
