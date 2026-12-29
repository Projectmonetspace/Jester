"""Opt-in pytest plugin for the native-click Chromium fixture. See docs/PHASE-3-4.md."""
import csv
import os
import subprocess
import time
from pathlib import Path

import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if report.when == "call":
        item.click_passed = report.passed


@pytest.fixture(autouse=True)
def measure_click(monkeypatch, request):
    if request.node.name != "test_pairing_then_everything_a_task_needs":
        yield
        return

    from jester_core.tools.browser import Link
    from jester_desktop.input import InputDriver
    from jester_desktop.page import PageLink

    out = Path(os.environ["TIMINGS"])
    attempt = int(os.environ["ATTEMPT"])
    nodelay = os.environ.get("JESTER_BENCH_NODELAY", "default")
    assert nodelay in {"0", "1", "default"}
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    original_start, original_click = Link.start, InputDriver.click
    original_hover, original_wait = PageLink.hovered, PageLink.wait_release
    hovers, clicks, releases = [], [], []

    def start(link):
        ok = original_start(link)
        if ok and nodelay != "default":
            # Only this test server's nested handler, before pairing the browser.
            link._server.RequestHandlerClass.disable_nagle_algorithm = nodelay == "1"
        return ok

    def click(driver, x, y, **kwargs):
        t0, c0 = time.perf_counter(), time.process_time()
        moved = (round(x), round(y)) != driver.position()
        original_click(driver, x, y, **kwargs)
        clicks.append((moved, ms(time.perf_counter() - t0), ms(time.process_time() - c0)))

    def hovered(page, ref):
        result = original_hover(page, ref)
        hovers.append(result)
        return result

    def wait(page, ref):
        t0 = time.perf_counter()
        original_wait(page, ref)
        releases.append(ms(time.perf_counter() - t0))

    def ms(t):
        return round(1000 * t, 3)

    monkeypatch.setattr(Link, "start", start)
    monkeypatch.setattr(InputDriver, "click", click)
    monkeypatch.setattr(PageLink, "hovered", hovered)
    monkeypatch.setattr(PageLink, "wait_release", wait)
    t0, c0 = time.perf_counter(), time.process_time()
    yield
    wall, cpu = ms(time.perf_counter() - t0), ms(time.process_time() - c0)
    passed = int(getattr(request.node, "click_passed", False))
    with out.open("a", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        if file.tell() == 0:
            writer.writerow(("revision attempt nodelay ok hovers confirmed clicks moved wall_ms cpu_ms "
                             "release_ms fixture_ms fixture_cpu_ms").split())
        writer.writerow([revision, attempt, nodelay, passed, len(hovers), sum(hovers), len(clicks),
                         *(clicks[0] if clicks else ("", "", "")), releases[0] if releases else "", wall, cpu])
