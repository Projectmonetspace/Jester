"""Compare local extension latency with two public museum pages in a fresh test browser.

Use one new CSV per experiment. Requires the same Linux dependencies as test_extension.
No model, personal profile or real keyboard input. Pages load once per browser process.
"""
import argparse
import csv
import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITES = [
    ("https://www.britishmuseum.org/visit", "british museum"),
    ("https://www.nationalgallery.org.uk/visiting/plan-your-visit", "national gallery"),
]


def run(directory, nodelay, writer, revision):
    os.environ["JESTER_HOME"] = str(directory / "settings")
    sys.path.insert(0, str(ROOT / "desktop/tests"))
    from test_extension import Browser
    from jester_core.tools.browser import Link
    from jester_desktop.background import BackgroundDevice
    from jester_desktop.page import shipped_extension

    link = Link(0, store=directory / "browser.json")
    if not link.start():
        raise RuntimeError("Cannot start test browser link")
    browser = None
    try:
        handler = link._server.RequestHandlerClass
        handler.disable_nagle_algorithm = bool(nodelay)
        setup = handler.setup
        observed = set()

        def check_socket(server):
            setup(server)
            observed.add(server.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))

        handler.setup = check_socket
        browser = Browser(shipped_extension(), directory / "profile")
        if browser.do("pair", code=link.new_code(), port=link.port)["state"] != "Connected":
            raise RuntimeError("Pairing failed")
        devices = [BackgroundDevice(link) for _ in SITES]
        for device, (url, _) in zip(devices, SITES):
            device.research_only = True
            device.ask("bg_open", {"url": url}, 20)

        def read(index):
            try:
                doc = devices[index].ask("bg_text", {}, 10)
                text = doc["text"].casefold()
                url, name = SITES[index]
                valid = (urlsplit(doc["url"]).hostname == urlsplit(url).hostname
                         and name in text and "friday" in text)
                return "ok" if valid else "missing"
            except Exception as exc:
                return type(exc).__name__

        with ThreadPoolExecutor(2) as pool:
            for step in range(9):
                for parallel in (step % 2, 1 - step % 2):
                    t0, c0 = time.perf_counter(), time.process_time()
                    results = list(pool.map(read, range(2))) if parallel else list(map(read, range(2)))
                    wall, cpu = time.perf_counter() - t0, time.process_time() - c0
                    writer.writerow([revision, nodelay, int(observed == {nodelay}), step, parallel, *results,
                                     round(wall * 1000, 3), round(cpu * 1000, 3)])
        for device in devices:
            device.ask("bg_close")
    finally:
        try:
            if browser is not None:
                browser.do("close")
        finally:
            link.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    with args.out.open("x", newline="") as stream:
        rows = csv.writer(stream, lineterminator="\n")
        rows.writerow("revision nodelay verified step parallel museum gallery wall_ms cpu_ms".split())
        for setting in ((1, 0) if args.reverse else (0, 1)):
            with tempfile.TemporaryDirectory() as temp:
                run(Path(temp), setting, rows, revision)
