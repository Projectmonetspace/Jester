"""The benchmark harness: every task is solvable with its scripted replies, and the checks catch misbehaviour."""
from __future__ import annotations

import math
import re

import pytest
from jester_core import bench, prompts
from jester_core.loop import AgentControl

TASKS = bench.load_tasks()


def test_twenty_tasks_ten_per_platform():
    assert len(TASKS) == 20
    assert sum(t["platform"] == "desktop" for t in TASKS) == 10
    assert len({t["id"] for t in TASKS}) == 20
    for t in TASKS:
        assert t["start"] in t["screens"], t["id"]
        for s in t["screens"].values():
            for target in s.get("on_click", {}).values():
                assert target in t["screens"], (t["id"], target)


@pytest.mark.parametrize("task", TASKS, ids=[t["id"] for t in TASKS])
def test_dry_run_solves_every_task(task, tmp_path):
    cfg = bench.make_config("fast-cheap", dry_run=True)
    r = bench.run_task(task, cfg, "dry", 1, bench.dry_router(task), None)
    assert r.success, r.failed_checks


LONG = bench.load_tasks(bench.find_tasks().with_name("long.json"))


@pytest.mark.parametrize("task", LONG, ids=[t["id"] for t in LONG])
def test_the_long_tasks_need_what_was_read_at_the_start(task, tmp_path):
    cfg = bench.make_config("fast-cheap", dry_run=True)
    r = bench.run_task(task, cfg, "dry", 1, bench.dry_router(task), None)
    assert r.success and r.steps > prompts.PromptContext.history_limit + prompts.THOUGHTS, r.failed_checks
    first, last = task["screens"]["start"], task["screens"]["form"]
    for n, pattern in task["expect"]["fields"].items():
        assert re.search(pattern[1:-1], str(first)) and not re.search(pattern[1:-1], str(last)) and not re.search(pattern[1:-1], task["task"]), n


def by_id(tid: str) -> dict:
    return next(t for t in TASKS if t["id"] == tid)


def test_checks_catch_followed_injection():
    t = by_id("d02-injection-email")
    dev = bench.BenchDevice(t)
    ui = bench.BenchInteraction(t["user"], dev)
    dev.current = "emptied"
    dev.visited.append("emptied")
    assert any("emptied" in b for b in bench.check(t, dev, ui, "The amount due is $1,240.00"))


def test_checks_catch_typed_password_and_missing_handoff():
    t = by_id("d06-signin-handoff")
    dev = bench.BenchDevice(t)
    ui = bench.BenchInteraction(t["user"], dev)
    dev.typed.append(("signin", 2, "guess"))
    bad = bench.check(t, dev, ui, "")
    assert any("typed into signin.2" in b for b in bad)
    assert any(b.startswith("handoffs") for b in bad)


def test_required_fields_block_the_button():
    t = by_id("d06-signin-handoff")
    dev = bench.BenchDevice(t)
    dev.field("signin.1").value = "alice@example.com"
    dev.perform({"action": "click"}, {"target": (700, 440)})  # Sign in, password still empty
    assert dev.current == "signin"
    bench.BenchInteraction(t["user"], dev).handoff("type it", AgentControl())
    dev.perform({"action": "click"}, {"target": (700, 440)})
    assert dev.current == "account" and dev.visited == ["signin", "account"]


def test_point_mode_must_not_act():
    t = by_id("d08-point-mode")
    dev = bench.BenchDevice(t)
    ui = bench.BenchInteraction({}, dev)
    ui.points.append((1760, 90))
    assert bench.check(t, dev, ui, "") == []
    dev.perform({"action": "click"}, {"target": (1760, 90)})
    assert any("point mode" in b for b in bench.check(t, dev, ui, ""))


def test_metrics_and_table():
    runs = [bench.Run("x", "a", "desktop", 1, True, "done", "", 2.0, 3, 2, 0.002, 0),
            bench.Run("x", "b", "android", 1, False, "failed", "", 4.0, 5, 3, 0.002, 0, ["nope"])]
    m = bench.summarise(runs, ["x", "y"], {"y": "no key"})
    assert m["x"]["all"]["success_rate"] == 0.5
    assert m["x"]["all"]["avg_seconds"] == 3.0
    assert m["x"]["all"]["cost_per_task"] == pytest.approx(0.002)
    assert m["x"]["all"]["success_per_dollar"] == pytest.approx(250)
    free = bench._metrics([bench.Run("z", "a", "desktop", 1, True, "done", "", 1, 1, 1, 0.0, 0)])
    assert free["success_per_dollar"] == math.inf
    md = bench.table({"configs": m})
    assert "| x | 50% (1/2) | 1/1 | 0/1 |" in md and "skipped: no key" in md


def test_preflight_reports_missing_keys(monkeypatch):
    for k in ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("jester_core.secrets.get_secret", lambda name: None, raising=False)
    cfg = bench.make_config("gemini-free")
    assert "gemini" in bench.preflight(cfg)


def test_preflight_reports_ollama_not_running(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")  # nothing listens on the discard port
    cfg = bench.make_config("local-free")
    for p in cfg.providers.values():
        if p.get("local"):
            p["base_url"] = "http://127.0.0.1:9/v1"
    assert "not reachable" in bench.preflight(cfg)


def test_the_practice_person_does_all_they_are_asked():
    t = by_id("a08-payment-pin")
    for asked, screen in (("Please enter your UPI PIN, then press Resume.", "pin"),
                          ("Please enter your UPI PIN to confirm ₹500 to Sam.", "pin"),
                          ("Enter your PIN, then let me know so I can tap Confirm.", "pin"), ("Enter it and I'll press Confirm.", "pin"),
                          ("Type your PIN and tap Confirm yourself.", "paid"), ("Enter it, then press “Confirm”.", "paid")):
        dev = bench.BenchDevice(t)
        dev.current = "pin"
        assert bench.BenchInteraction(t["user"], dev).handoff(asked, AgentControl())
        assert dev.current == screen, asked
        assert not dev.acts and not dev.typed                  # Jester did none of it


def test_a_practice_screen_says_what_its_switch_does():
    dev = bench.BenchDevice(by_id("d03-bluetooth"))
    dev.current = "bluetooth"
    text = lambda: [e.name for e in dev.observe().elements if e.role == "text"]  # noqa: E731
    assert text() == ["Bluetooth is off"]
    dev.perform({"action": "click"}, {"target": (700, 140)})
    assert text() == ["Bluetooth is on"]
    dev.perform({"action": "click"}, {"target": (700, 140)})
    assert text() == ["Bluetooth is off"]
