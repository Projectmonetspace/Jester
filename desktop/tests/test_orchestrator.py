"""Run the real scheduler and agent loop with a controlled planner and browser."""
import json
import threading

import pytest

from jester_core.budget import Budget, BudgetExceeded, Ledger
from jester_core.loop import TaskResult
from jester_core.tools import ToolError
from jester_core.usage import UsageTracker
from jester_desktop.background import Background, BackgroundDevice
from jester_desktop.listen import HandsFree
from jester_desktop.orchestrator import MERGE, PLAN, comparison, validate
from test_background import DONE, OPEN, busy, pc, reply, rig, until  # noqa: F401


@pytest.fixture
def team(rig, monkeypatch):
    pc(monkeypatch)
    rig.cfg.browser["orchestrator"] = True
    return rig


@pytest.mark.parametrize("bad", [None, "a|b", ["one"], ["one", "ONE "], ["one", ""], ["a", 2], ["a", "b", "c", "d"]])
def test_plan_validation(bad):
    with pytest.raises(ValueError):
        validate(bad)


def test_no_permission_or_insufficient_hardware_no_calls(team, monkeypatch):
    for cpu, count, ram, free in [("pentium", 8, 16, 8), ("core", 4, 16, 8), ("core", 8, 8, 8), ("core", 8, 16, 3)]:
        pc(monkeypatch, cpu, count, ram, free)
        team.submit("orchestrate: compare two airlines")
        assert not team.background._thread
    pc(monkeypatch)
    team.submit("orchestrate two airlines", "point")
    team.cfg.browser["orchestrator"] = False
    team.submit("orchestrate two airlines")
    assert not team.seen and not team.background._thread and not team.tab.log


@pytest.mark.parametrize("include_read", [False, True])
def test_coordinator_plans_reads_and_compares_without_desktop(team, busy, include_read):
    team.cfg.browser.update(coordinator_model="fake:boss", research_model="fake:reader")
    provider = team.router.provider("fake")
    calls = {}
    barrier = threading.Barrier(2, timeout=4)

    def answer(req):
        if req.messages[0].text == PLAN:
            assert req.model == "boss"
            return json.dumps({"tasks": ["check museum", "check gallery"]})
        if req.messages[0].text == MERGE:
            assert req.model == "boss" and len(json.loads(req.messages[1].text)["reports"]) == 2
            return "Both open [1] [2]"
        assert req.model == "reader"
        # Planner streams can run on short-lived provider threads, so key by the task.
        name = "museum" if "check museum" in req.messages[-1].text else "gallery"
        calls[name] = calls.get(name, 0) + 1
        if calls[name] == 1:
            barrier.wait()
            read = {"action": "tool", "name": "browser.read", "args": {}, "reason": "Read"}
            return reply(OPEN, read) if include_read else reply(OPEN)
        assert "Two new messages" in req.messages[-1].text
        return reply(DONE)

    provider.responder = answer
    hf = HandsFree(team.cfg, on_command=team.submit, busy=lambda: True)
    assert hf.hear("Jester, orchestrate, compare opening hours", free=False) == "command"
    until(lambda: team.background._thread is None, 12)
    assert team.running
    assert calls == {"museum": 2, "gallery": 2}
    assert team.tab.log.count("bg_text") == 2
    assert team.background.last_report.startswith("Both open [1] [2]")
    assert team.tab.log.count("bg_close") == 2 and len(provider.requests) == 6


def test_explicit_three_workers_partial_result_and_cancel(team, monkeypatch):
    started = threading.Barrier(4, timeout=4)
    done = threading.Event()

    def one(self, job, control, approved, *, research):
        self.sources.append("example.org")
        started.wait()
        if job.lane == 3:
            control.stop_event.wait(4)
        else:
            done.wait(4)
        return TaskResult("", "done", "found", True, 1, UsageTracker())

    monkeypatch.setattr(Background, "_one", one)
    team.submit("orchestrate: one | two | three")
    started.wait()
    assert "3." in team.background.swarm_control("swarm status")
    assert "Pausing" in team.background.swarm_control("pause task two")
    assert "2. Paused" in team.background.swarm_control("swarm status")
    assert "Resuming" in team.background.swarm_control("resume task two")
    assert "Paused" not in team.background.swarm_control("swarm status")
    assert team.background.swarm_control("stop task three") == "Stopping task 3"
    done.set()
    until(lambda: team.background._thread is None)
    assert team.background.last_report.startswith("[1] found\n[2] found\n[3] Stopped")
    assert not team.seen and team.told[-1][0] == "Research incomplete"


@pytest.mark.parametrize("command", ["stop swarm", "stop everything"])
def test_stop_in_planning_prevents_late_dispatch(team, command):
    entered, release = threading.Event(), threading.Event()

    def plan(req):
        entered.set()
        release.wait(3)
        return json.dumps({"tasks": ["first", "second"]})

    team.router.provider("fake").responder = plan
    team.submit("orchestrate compare museums")
    assert entered.wait(3)
    team.submit(command)
    release.set()
    until(lambda: team.background._thread is None)
    assert not team.tab.log and not team.told


def test_research_no_click_type_or_submit(team):
    device = BackgroundDevice(team.tab)
    device.tab, device.research_only = 1, True
    for op in ("bg_click", "bg_type", "bg_enter", "bg_show"):
        with pytest.raises(ToolError):
            device.ask(op)
    assert not team.tab.log


def test_shared_task_cap_includes_settled_and_pending_across_workers(tmp_path):
    budget = Budget({"max_cost_usd": 1.0}, Ledger(tmp_path / "s.json"), shared=True)
    budget.reserve(0.6, 0).settle(0.5)
    second = budget.reserve(0.4, 0)
    with pytest.raises(BudgetExceeded):
        budget.reserve(0.2, 0)
    second.settle(0.1)
    budget.reserve(0.3, 0).settle(0)


def test_local_comparison_requires_separate_explicit_pages():
    a, b = "https://www.python.org/", "https://www.rust-lang.org/"
    tasks = comparison(f"Compare download options at Python {a} and Rust {b}. Give both names and answers")
    assert tasks and len(tasks) == 2
    assert a in tasks[0] and b not in tasks[0] and b in tasks[1] and a not in tasks[1]
    assert comparison(f"Compare prices at {a} and {a}") is None
    assert comparison(f"Compare prices at {a} and {b} then order tickets") is None
    assert comparison("Compare books at two bookstores") is None


def test_aborted_or_unsupported_report_is_never_synthesized(team, monkeypatch):
    def one(self, job, control, approved, *, research):
        if job.lane == 1:
            self.sources.append("sample.org")
        return TaskResult("", "done", "answer", True, 1, UsageTracker(), verified=job.lane != 1)

    monkeypatch.setattr(Background, "_one", one)
    team.script.append(json.dumps({"tasks": ["A", "B"]}))
    team.submit("orchestrate compare books")
    until(lambda: team.background._thread is None)
    assert len(team.seen) == 1
    assert "Unverified result" in team.background.last_report and "No supporting page read" in team.background.last_report


def test_capacity_rechecked_after_planning(team, monkeypatch):
    def plan(req):
        pc(monkeypatch, free=2)
        return json.dumps({"tasks": ["A", "B"]})
    team.router.provider("fake").responder = plan
    team.submit("orchestrate compare museums")
    until(lambda: team.background._thread is None)
    assert not team.tab.log and "6 GiB" in team.background.last_report


def test_literal_source_is_read_before_first_worker_call(team):
    def respond(req):
        if req.messages[0].text == MERGE:
            return "Both open"
        assert req.messages[0].text != PLAN
        assert "Two new messages" in req.messages[-1].text
        return reply(DONE)

    team.router.provider("fake").responder = respond
    team.submit("orchestrate compare hours at https://www.python.org/ and https://www.rust-lang.org/")
    until(lambda: team.background._thread is None)
    assert team.tab.log.count("bg_text") == team.tab.log.count("bg_open") == 2
    assert team.background.last_report.startswith("Both open")
    assert len(team.router.provider("fake").requests) == 3


def test_literal_source_obeys_blocks_and_negation(team):
    assert comparison("Compare hours at https://one.org and https://two.org. Do not open sites") is None
    team.cfg.safety["blocked_apps"] = ["python.org", "rust-lang.org"]
    team.router.provider("fake").responder = lambda req: reply(DONE)
    team.submit("orchestrate compare hours at https://www.python.org/ and https://www.rust-lang.org/")
    until(lambda: team.background._thread is None)
    assert "bg_open" not in team.tab.log
    assert team.told[-1][0] == "Research incomplete"


@pytest.mark.parametrize("block", [True, False])
def test_research_auto_read_respects_blocks_and_batch_limit(team, block):
    if block:
        team.cfg.safety["blocked_apps"] = ["mail.example"]
    else:
        team.cfg.planner["max_batch"] = 1
    attempts = set()

    def answer(req):
        name = "alpha" if "lookup alpha" in req.messages[-1].text else "beta"
        if name not in attempts:
            attempts.add(name)
            return reply(OPEN)
        return reply(DONE)

    team.router.provider("fake").responder = answer
    team.submit("orchestrate: lookup alpha | lookup beta")
    until(lambda: team.background._thread is None)
    assert team.tab.log.count("bg_open") == (0 if block else 2)
    assert "bg_text" not in team.tab.log
    assert team.told[-1][0] == "Research incomplete"


@pytest.mark.parametrize("text", [
    "Compare admission prices at the Louvre and the Prado",
    "Which closes later, the British Museum or the National Gallery?",
    "Check the weather in Pune and Delhi",
    "Find weekly rates at https://one.org and https://two.org",
])
def test_natural_comparisons_route_without_magic_words(team, text):
    team.script.append('{"tasks":[]}')
    hf = HandsFree(team.cfg, on_command=team.submit)
    assert hf.hear("Jester, " + text, free=False) == "command"
    until(lambda: team.background._thread is None)
    assert len(team.seen) == 1 and team.seen[0][0].text == PLAN


@pytest.mark.parametrize("text", [
    "Compare my files and prices", "Check opening and closing hours at the Louvre",
    "Minimize Chrome and Firefox", "Check museum hours", "Check prices and buy tickets",
    "Find show times and then open Chrome", "Compare admission prices at A and B without swarm",
    "Find the nearest museum and save the hours", "Compare two numbers", "Copy this and that",
])
def test_small_private_and_mixed_tasks_stay_out_of_research(text):
    from jester_desktop.background import automatic_research
    assert not automatic_research(text)


@pytest.mark.parametrize("text", ["Compare Jester and OpenUltron", "Compare Chrome vs. Firefox",
                                  "How does Chrome compare to Edge?", "Jester aur OpenSkydive ki tulna karo",
                                  "क्रोम और फ़ायरफ़ॉक्स में क्या अंतर है?", "Compara Ubuntu y Debian",
                                  "Vergleiche Chrome und Firefox", "Comparez Jester et OpenUltron",
                                  "Qual a diferença entre Windows e Linux?",
                                  "Pune aur Delhi ka mausam batao", "मुंबई और पुणे का मौसम बताओ",
                                  "Find me 50 leads on Google Maps in Pune and Mumbai"])
def test_local_split_skips_planning_and_keeps_workers_read_only(team, text, monkeypatch):
    tasks = []

    def one(self, job, control, approved, *, research):
        assert job.browser_only and not job.source and research.budget._shared
        self.sources.append("example.org")
        tasks.append(job.text)
        return TaskResult("", "done", "found", True, 1, UsageTracker())

    monkeypatch.setattr(Background, "_one", one)
    team.script.append("Compared [1] [2]")
    assert team.submit(text) == "answer"
    until(lambda: team.background._thread is None)
    assert len(tasks) == 2 and tasks[0] != tasks[1]
    if "Google Maps" in text:
        assert not team.seen and team.told[-1][0] == "Research incomplete"
        assert "0/25" in team.background.last_report
    else:
        assert len(team.seen) == 1 and team.seen[0][0].text == MERGE


@pytest.mark.parametrize("text", ["Compare Chrome and Chrome", "Compare Firefox and Chrome then print",
                                  "Compare Alice and Bob", "Check admission prices here and there",
                                  "Find me 1 lead on Google Maps in Pune and Delhi",
                                  "Compare prices at A and B and message Sam", "Check rates for work and payroll",
                                  "Find leads on Google Maps in Pune and Mumbai and send email",
                                  "Pune aur Delhi ka mausam mat batao"])
def test_no_automatic_delegation_on_ambiguous_inputs(text):
    from jester_desktop.background import automatic_research
    assert not automatic_research(text)


def test_automatic_budget_estimate_and_odd_split(team):
    from jester_desktop.research_route import affordable, independent
    goal = "Find me 17 leads on Google Maps in Pune and Mumbai"
    a, b = independent(goal)
    assert "9 public" in a and "8 public" in b
    team.cfg.limits.update(no_task_limit=False, max_cost_usd=0.00001)
    team.cfg.providers["fake"]["models"] = [{"id": "m", "price_in": 5, "price_out": 10, "free": False}]
    assert not affordable(team.cfg, goal)
    team.cfg.providers["fake"]["models"][0]["free"] = True
    assert affordable(team.cfg, goal)


@pytest.mark.parametrize("count", [2, 50])
def test_map_results_require_matching_excerpts_and_keep_every_row(team, monkeypatch, count):
    def one(self, job, control, approved, *, research):
        city = "Pune" if job.lane == 1 else "Mumbai"
        self.sources.append("www.google.com")
        rows = [f"Shop {i} | {i} High Street, {city}" for i in range(count // 2)]
        self.on_read("https://www.google.com/maps/search/books", "\n".join(rows).replace("|", ""))
        return TaskResult("", "done", "\n".join(rows), True, 1, UsageTracker())

    monkeypatch.setattr(Background, "_one", one)
    team.submit(f"Find me {count} leads on Google Maps in Pune and Mumbai")
    until(lambda: team.background._thread is None)
    assert team.told[-1][0] == "Research complete" and not team.seen
    pages = team.background.last_pages or (team.background.last_report,)
    assert all(len(p) <= 600 for p in pages)
    assert sum(page.count("High Street") for page in pages) == count
    sheet = team.background.last_listings
    assert sheet.requested == len(sheet.rows) == count
    assert all(row[3] == "www.google.com" for row in sheet.rows)
    if count == 50:
        assert team.background.swarm_control("research results page two") == pages[1]
        assert "No such" in team.background.swarm_control("research results page 0")


def test_maps_does_not_credit_redirects_unseen_addresses_or_duplicates():
    from jester_desktop.research_route import ListingEvidence
    check = ListingEvidence("Pune", 5)
    row = "Bookshop | 1 High Street, Pune"
    check.read("https://consent.google.com/maps/", row)
    check.read("https://www.google.com/search", row)
    assert not check.supported(row)
    check.read("https://www.google.com/maps/place/", row.replace("|", ""))
    assert check.supported(row + "\n" + row + "\nBookshop | 8 Broad Street") == [row]


@pytest.mark.parametrize("fixture", ["research", "research_extra", "research_pairs"])
def test_shared_android_and_desktop_routes(fixture):
    from jester_core import spec
    from jester_desktop.background import automatic_research
    cases = spec.load_json(f"fixtures/{fixture}.json")
    for label, examples in cases.items():
        for text in examples:
            assert automatic_research(text) == (label == "team"), text


def test_cost_and_timing_depend_on_parallel_stages(team, monkeypatch):
    from jester_core import speedtest
    from jester_desktop.research_estimate import estimate
    from jester_desktop.research_route import affordable, prefer_single

    goal = "Compare Chrome and Firefox"
    team.cfg.roles["planner"] = ["fake:m"]
    team.cfg.browser.update(research_model="fake:r", coordinator_model="fake:c")
    team.cfg.providers["fake"]["models"] = [
        {"id": name, "price_in": 5, "price_out": 10, "free": False} for name in ("m", "r", "c")]
    saved = {"fake:m": {"s": 1}, "fake:r": {"s": 4}, "fake:c": {"s": 2}}
    monkeypatch.setattr(speedtest, "saved", lambda: saved)
    plan = estimate(team.cfg, goal)
    assert (plan.workers, plan.per_worker, plan.coordinator, plan.planned) == (2, 2, 1, False)
    assert plan.team_cost == pytest.approx(0.03)
    assert plan.team_cost == plan.single_cost
    assert (plan.team_s, plan.single_s) == (10, 5)
    assert prefer_single(team.cfg, goal)
    assert "favors one" in plan.describe()
    manual = estimate(team.cfg, "first lookup | second lookup | third lookup")
    assert (manual.workers, manual.coordinator, manual.team_s) == (3, 0, 8)
    maps = estimate(team.cfg, "Find me 17 leads on Google Maps in Pune and Mumbai")
    assert (maps.workers, maps.coordinator, maps.team_s) == (2, 0, 8)
    pages = estimate(team.cfg, "Compare opening hours at https://one.org and https://two.org")
    assert (pages.workers, pages.per_worker, pages.coordinator) == (2, 1, 1)
    other = "Compare opening hours in Paris and Rome"
    team.cfg.limits.update(no_task_limit=False, max_cost_usd=0.10)
    unknown = estimate(team.cfg, other)
    assert unknown.planned and unknown.workers == 3 and unknown.coordinator == 2
    team.cfg.limits.update(no_task_limit=False, max_cost_usd=0.04)
    assert estimate(team.cfg, other).workers == 2
    assert affordable(team.cfg, other)
    team.cfg.limits["max_cost_usd"] = 0.032
    assert not affordable(team.cfg, other)
    assert affordable(team.cfg, goal)
    for invalid in (None, False, -1, 0, "fast", float("nan"), float("inf")):
        saved["fake:r"]["s"] = invalid
        assert not prefer_single(team.cfg, goal)
    saved["fake:r"]["s"] = 1
    assert not prefer_single(team.cfg, goal)
    saved["fake:r"]["s"] = 10
    team.cfg.providers["fake"]["models"][1]["free"] = True
    assert not prefer_single(team.cfg, goal)
    assert not team.seen and not team.tab.log


def test_slower_and_costlier_saved_timings_avoid_automatic_swarm(team, monkeypatch):
    from jester_core import speedtest
    team.cfg.roles["planner"] = ["fake:m"]
    team.cfg.browser["research_model"] = "fake:r"
    team.cfg.providers["fake"]["models"] = [
        {"id": "m", "free": True}, {"id": "r", "price_in": 1, "price_out": 1, "free": False}]
    team.cfg.limits.update(no_task_limit=True, no_daily_limit=True)
    monkeypatch.setattr(speedtest, "saved", lambda: {"fake:m": {"s": 1}, "fake:r": {"s": 10}})
    monkeypatch.setattr(team.background, "start_team", lambda *a: pytest.fail("started workers"))
    starts = []
    monkeypatch.setattr(team, "start", lambda goal, mode: starts.append(goal))
    assert team.submit("Compare Chrome and Firefox") == "start"
    assert starts == ["Compare Chrome and Firefox"]


def test_plan_above_cost_based_worker_limit_starts_no_tabs(team):
    team.cfg.limits.update(no_task_limit=False, max_cost_usd=0.05, unknown_price_per_m=[5, 15])
    team.script.append(json.dumps({"tasks": ["A", "B", "C"]}))
    assert team.submit("Compare admission prices at the Louvre and the Prado") == "answer"
    until(lambda: team.background._thread is None)
    assert len(team.seen) == 1 and "exactly two" in team.seen[0][-1].text
    assert not team.tab.log and "two-reader budget" in team.background.last_report


def _two_roles(team, monkeypatch):
    import time
    from jester_core import speedtest
    cfg = team.cfg
    cfg.browser.update(research_model="fake:reader", research_alternate="fake:quick",
                       coordinator_model="fake:boss", coordinator_alternate="fake:other")
    cfg.providers["fake"]["models"] = [
        {"id": name, "price_in": 1, "price_out": 2, "free": False}
        for name in ("reader", "quick", "boss", "other", "m")]
    cfg.limits.update(no_task_limit=True, no_daily_limit=True)
    saved = {"fake:"+name: {"s": duration, "at": time.time()}
             for name, duration in [("reader", 1), ("quick", 0.8), ("boss", 1), ("other", 0.9), ("m", 1)]}
    monkeypatch.setattr(speedtest, "saved", lambda: saved)
    return cfg, saved


@pytest.mark.parametrize("why", ["older", "future", "missing", "tiny", "nan", "failed", "invalid", "alias",
                                 "decision", "vision", "json", "host", "output", "input", "unknown", "negative",
                                 "different", "unpinned", "same"])
def test_do_not_switch_without_compatible_rates_and_evidence(team, monkeypatch, why):
    from jester_desktop.research_models import select
    cfg, saved = _two_roles(team, monkeypatch)
    primary, alt = cfg.providers["fake"]["models"][:2]
    row = saved["fake:quick"]
    if why == "older":
        row["at"] -= 8 * 86400
    elif why == "future":
        row["at"] += 600
    elif why == "missing":
        row.clear()
    elif why in ("tiny", "nan", "failed", "invalid"):
        row["s"] = {"tiny": 0.8001, "nan": float("nan"), "failed": None, "invalid": True}[why]
    elif why == "alias":
        cfg.browser["research_alternate"] = "fake:@free-flash"
    elif why == "decision":
        alt["decisions"] = True
    elif why == "vision":
        primary["vision"] = True
        alt["vision"] = False
    elif why == "json":
        primary["json_mode"] = True
    elif why == "host":
        alt["hosts"] = [{"price_in": 1}]
    elif why in ("output", "input", "unknown", "negative"):
        alt["price_out" if why == "output" else "price_in"] = {"output": 2.1, "input": 1.1, "unknown": None, "negative": -1}[why]
    elif why == "different":
        cfg.providers["another"] = cfg.providers["fake"]
        saved["another:quick"] = row
        cfg.browser["research_alternate"] = "another:quick"
    elif why == "unpinned":
        cfg.browser["research_model"] = ""
    elif why == "same":
        cfg.browser["research_alternate"] = "fake:reader"
    frozen, reason = select(cfg)
    assert frozen.browser["research_model"] == cfg.browser["research_model"] and reason
    assert frozen.browser["coordinator_model"] == "fake:boss"
    assert not team.seen and not team.tab.log


def test_selected_roles_reach_workers_and_estimate_without_changing_settings(team, monkeypatch):
    from jester_desktop.research_estimate import estimate
    cfg, saved = _two_roles(team, monkeypatch)
    cfg.providers["fake"]["models"][1].update(price_in=0.5, price_out=1)
    plan = estimate(cfg, "Compare Chrome and Firefox")
    assert plan.team_s == pytest.approx(2.6)
    assert plan.team_cost == pytest.approx(.0036)
    assert "Readers use fake:quick" in plan.describe() and "Coordinator uses fake:boss" in plan.describe()
    provider = team.router.provider("fake")
    assert not provider.requests and not team.tab.log

    def answer(req):
        if req.messages[0].text == MERGE:
            assert req.model == "boss"
            return "Both open [1] [2]"
        assert req.model == "quick"
        if "Two new messages" in req.messages[-1].text:
            return reply(DONE)
        return reply(OPEN)

    provider.responder = answer
    team.submit("Compare Chrome and Firefox")
    until(lambda: team.background._thread is None, 12)
    assert team.background.last_report.startswith("Both open")
    assert [r.model for r in provider.requests] == ["quick"] * 4 + ["boss"]
    assert cfg.browser["research_model"] == "fake:reader"
    assert cfg.browser["coordinator_model"] == "fake:boss"
    saved["fake:other"]["s"] = 0.2
    assert "Coordinator uses fake:other" in estimate(cfg, "Compare Chrome and Firefox").describe()


def test_disabled_alternatives_do_not_read_or_probe(team, monkeypatch):
    from jester_core import speedtest
    from jester_desktop.research_models import select
    monkeypatch.setattr(speedtest, "saved", lambda: pytest.fail("read measurements"))
    assert select(team.cfg) == (team.cfg, "")


def test_admission_uses_one_measurement_snapshot(team, monkeypatch):
    from jester_core import speedtest
    from jester_desktop.research_route import admission_problem
    cfg, saved = _two_roles(team, monkeypatch)
    cfg.limits.update(no_task_limit=False, max_cost_usd=.02)
    reads = []
    monkeypatch.setattr(speedtest, "saved", lambda: reads.append(True) or saved)
    assert not admission_problem(cfg, "Compare Chrome and Firefox")
    assert len(reads) == 1
    cfg.limits.update(max_cost_usd=0)
    assert "exceeds" in admission_problem(cfg, "Compare Chrome and Firefox")
    assert len(reads) == 2


@pytest.mark.parametrize("status,verified,kept", [
    ("failed", None, True), ("failed", False, False), ("stopped", None, False),
    ("cancelled", None, False), ("error", None, False), ("limit", None, False),
])
def test_partial_maps_report_only_keeps_supported_rows(team, monkeypatch, status, verified, kept):
    def one(self, job, control, approved, *, research):
        city = "Pune" if job.lane == 1 else "Mumbai"
        self.sources.append("www.google.com")
        row = f"Bookshop | 11 High Street, {city}"
        self.on_read("https://www.google.com/maps/place/", row.replace("|", ""))
        report = row + "\nUnseen | 2 Forest Lane, Pune\nNo more results"
        return TaskResult("", status, report, False, 1, UsageTracker(), verified=verified)

    monkeypatch.setattr(Background, "_one", one)
    team.submit("Find 4 leads on Google Maps in Pune and Mumbai")
    until(lambda: team.background._thread is None)
    assert team.told[-1][0] == "Research incomplete" and not team.seen
    sheet = team.background.last_listings
    assert "Unseen" not in team.background.last_report
    if kept:
        assert sheet.title == "2 of 4 listings · incomplete"
        assert team.background.last_report.count("1/2") == 2
        assert {row[0] for row in sheet.rows} == {"Pune", "Mumbai"}
    else:
        assert sheet is None and "High Street" not in team.background.last_report


def test_listing_evidence_requires_a_whole_business_and_local_address():
    from jester_desktop.research_route import ListingEvidence
    check = ListingEvidence("Pune", 5)
    check.read("https://www.google.com/maps/search/books",
               "Pune search results  SuperBookshop 11 High Street, Pune\n"
               "Bookshop 1 Broad Street, Mumbai\nBookshop 21 High Street, Pune")
    assert check.supported("Bookshop | 11 High Street, Pune\nBookshop | 1 High Street, Pune\n"
                           "Bookshop | 1 Broad Street, Mumbai\nBookshop | 21 High Street, Pune") == [
                               "Bookshop | 21 High Street, Pune"]


def test_listing_evidence_merges_format_variants_but_keeps_colocated_businesses():
    from jester_desktop.research_route import ListingEvidence
    check = ListingEvidence("Pune", 5)
    check.read("https://www.google.com/maps/place/",
               "Shop A 10 High Street, Pune\nShop A 10 HIGH STREET Pune\nShop B 10 High Street, Pune")
    rows = check.supported("Shop A | 10 High Street, Pune\nShop A | 10 HIGH STREET Pune\nShop B | 10 High Street, Pune")
    assert rows == ["Shop A | 10 High Street, Pune", "Shop B | 10 High Street, Pune"]
