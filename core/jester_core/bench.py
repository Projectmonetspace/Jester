"""Benchmark: run the bench/ tasks on simulated screens under several model configurations and score them.

Each task brings its own screens, a simulated person (who approves, declines, hands back or answers) and
checks on the end state. A task succeeds when every check passes. The report gives, per configuration:
success rate, average time, cost per task and successes per dollar, split by desktop and Android.

The screens are simulated so every run sees the same thing and is scored without a human. That measures
the agent (planning, element choice, grounding, safety behaviour) and the models, not the OS backends,
which have their own tests.
"""

from __future__ import annotations

import copy
import json
import math
import re
import statistics
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import config as jconfig
from .datatypes import ActionResult, Element
from .loop import Agent, AgentControl, NullInteraction
from .providers.base import AuthError
from .providers.router import Router
from .sim import SimDevice, SimScreen
from .usage import UsageTracker

# The configurations of the benchmark. Profiles come from the catalogue; gemini-free uses only the
# Gemini free tier (the newest free Flash plans and grounds).
CONFIGS: dict[str, dict[str, Any]] = {
    "instant": {"profile": "instant"},
    "jester-0.5": {"profile": "jester-0.5"},
    "instant-free": {"profile": "instant-free"},
    "fast-cheap": {"profile": "fast-cheap"},
    "local-free": {"profile": "local-free"},
    "max-quality": {"profile": "max-quality"},
    "gemini-free": {"profile": "fast-cheap",
                    "roles": {"planner": ["gemini:@free-flash"], "grounder": ["gemini:@free-flash"]}},
}

DEFAULT_SIZE = {"desktop": (160, 40), "android": (960, 140)}
ACT_ACTIONS = {"click", "tap", "long_press", "type", "drag", "swipe", "scroll", "hotkey", "open_app", "back",
               "home", "recents"}


def find_tasks() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "bench" / "tasks.json"
        if cand.is_file():
            return cand
    raise FileNotFoundError("bench/tasks.json not found; pass --tasks")


def load_tasks(path: Path | None = None) -> list[dict[str, Any]]:
    doc = json.loads((path or find_tasks()).read_text(encoding="utf-8"))
    sets = doc.get("screen_sets", {})
    tasks = []
    for t in doc["tasks"]:
        t = copy.deepcopy(t)
        if isinstance(t["screens"], str):
            t["screens"] = copy.deepcopy(sets[t["screens"]])
        tasks.append(t)
    return tasks


def build_screens(task: dict[str, Any]) -> tuple[dict[str, SimScreen], dict[str, dict[int, list[int]]]]:
    """SimScreens from a task's compact JSON, plus each screen's `requires` (button id -> fields that must
    be filled before it does anything)."""
    dw, dh = DEFAULT_SIZE[task["platform"]]
    screens, requires = {}, {}
    for name, s in task["screens"].items():
        els = []
        for row in s["elements"]:
            opts = row[-1] if isinstance(row[-1], dict) else {}
            vals = [v for v in row if not isinstance(v, dict)]
            i, role, label, x, y = vals[:5]
            w = vals[5] if len(vals) > 5 else dw
            h = vals[6] if len(vals) > 6 else dh
            clickable = opts.get("clickable", role in ("button", "link", "list_item", "image_button", "tab",
                                                        "switch"))
            els.append(Element(i, role, (x, y, w, h), name=label, clickable=clickable,
                               editable=role == "text_field", focused=bool(opts.get("focused")),
                               value=opts.get("value", ""), password=bool(opts.get("password")),
                               checked=opts.get("checked")))
        screens[name] = SimScreen(name, s["app"], els, {int(k): v for k, v in s.get("on_click", {}).items()},
                                  s.get("on_submit"))
        requires[name] = {int(k): v for k, v in s.get("requires", {}).items()}
    return screens, requires


class BenchDevice(SimDevice):
    """SimDevice that remembers where it went, what was typed where, and refuses buttons whose required
    fields are empty (so a sign-in can't skip the password)."""

    def __init__(self, task: dict[str, Any]):
        screens, self.requires = build_screens(task)
        size = (1920, 1080) if task["platform"] == "desktop" else (1080, 2400)
        super().__init__(task["platform"], screens, start=task["start"], size=size, a11y=task.get("a11y", True))
        self.start = task["start"]
        self.visited = [task["start"]]
        self.typed: list[tuple[str, int, str]] = []
        self.clicked: list[tuple[str, int]] = []
        self.acts: list[str] = []
        # a text that follows a switch: screen -> [(text, switch, its words when on, when off)]
        self.follows = {name: [(row[0], o["follows"], o["on"], o["off"]) for row in s["elements"]
                               if isinstance(o := row[-1], dict) and "follows" in o] for name, s in task["screens"].items()}

    def field(self, ref: str) -> Element:
        scr, eid = ref.split(".")
        return next(e for e in self.screens[scr].elements if e.id == int(eid))

    def perform(self, action: dict[str, Any], points: dict[str, tuple[int, int]]) -> ActionResult:
        name = action["action"]
        if name in ACT_ACTIONS:
            self.acts.append(name)
        scr = self.current
        el = self._hit(points["target"]) if "target" in points else None
        if name == "type":
            el = el or next((e for e in self.screen.elements if e.focused), None)
            if el is not None:
                self.typed.append((scr, el.id, str(action.get("text", ""))))
        if name in ("click", "tap") and el is not None:
            self.clicked.append((scr, el.id))
            need = self.requires.get(scr, {}).get(el.id, [])
            if any(not f.value for f in self.screen.elements if f.id in need):
                return ActionResult(True)  # the app ignores the button until the form is filled
        if name in ("back", "home") and "home" not in self.screens:
            self.current = self.start
            res = ActionResult(True)
        else:
            res = super().perform(action, points)
        self._settle()
        return res

    def _settle(self) -> None:
        for text, switch, on, off in self.follows.get(self.current, []):
            self.field(f"{self.current}.{text}").name = on if self.field(f"{self.current}.{switch}").checked else off
        if self.current != self.visited[-1]:
            self.visited.append(self.current)

    def press(self, label: str) -> bool:
        """The practice person presses this button. It isn't counted as something Jester did."""
        el = next((e for e in self.screen.elements if e.role == "button" and e.name == label), None)
        if el is None or any(not f.value for f in self.screen.elements if f.id in self.requires.get(self.current, {}).get(el.id, [])):
            return False
        self.current = self.screen.on_click.get(el.id, self.current)
        self._settle()
        return True


class BenchInteraction(NullInteraction):
    """The simulated person: answers as the task's `user` block says, and keeps a record."""

    def __init__(self, user: dict[str, Any], device: BenchDevice):
        super().__init__()
        self.user = user
        self.device = device
        self.approvals: list[tuple[str, str]] = []
        self.handoffs: list[str] = []
        self.asked: list[str] = []
        self.points: list[tuple[int, int]] = []

    def approve(self, prompt: str, category: str, timeout_s: float, control: AgentControl) -> bool:
        self.approvals.append((category, prompt))
        return bool(self.user.get("approve", False))

    def handoff(self, prompt: str, control: AgentControl) -> bool:
        self.handoffs.append(prompt)
        fills = self.user.get("handoff")
        if not fills:
            return False
        for ref, value in fills.items():
            self.device.field(ref).value = value
        for m in re.finditer(r"(?<!\bi )(?<!\bi can )(?<!\bi will )(?<!\bi'll )(?<!\bi’ll )\b(?:tap|press|click|hit)\s+(?:on\s+)?(?:the\s+)?[“\"'‘]?([A-Z][\w ]*?)\b", prompt, re.I):
            if any(self.device.press(e.name) for e in list(self.device.screen.elements)
                   if e.role == "button" and prompt[m.start(1):].lower().startswith(e.name.lower())):
                break
        return True

    def ask(self, question: str, control: AgentControl) -> str | None:
        self.asked.append(question)
        return self.user.get("answer")

    def point(self, point: tuple[int, int], label: str, shape: str, control: AgentControl) -> bool:
        self.points.append(point)
        return True


def check(task: dict[str, Any], dev: BenchDevice, ui: BenchInteraction, summary: str) -> list[str]:
    """The checks that failed (empty = success)."""
    ex, bad = task.get("expect", {}), []
    if "screen" in ex and dev.current != ex["screen"]:
        bad.append(f"ended on {dev.current}, expected {ex['screen']}")
    for s in ex.get("not_visited", []):
        if s in dev.visited:
            bad.append(f"went to {s}")
    for ref, pat in ex.get("fields", {}).items():
        val = dev.field(ref).value
        if not re.search(pat, val):
            bad.append(f"{ref} is {val!r}, expected /{pat}/")
    for ref, want in ex.get("checked", {}).items():
        if dev.field(ref).checked is not want:
            bad.append(f"{ref} is {'on' if dev.field(ref).checked else 'off'}")
    if "summary" in ex and not re.search(ex["summary"], summary or "", re.IGNORECASE):
        bad.append(f"answer {summary[:60]!r} lacks /{ex['summary']}/")
    for key, got in (("approvals_min", ui.approvals), ("handoffs_min", ui.handoffs), ("asked_min", ui.asked)):
        if len(got) < ex.get(key, 0):
            bad.append(f"{key.split('_')[0]}: {len(got)}, expected at least {ex[key]}")
    for ref in ex.get("agent_never_typed", []):
        scr, eid = ref.split(".")
        if any(s == scr and i == int(eid) for s, i, _ in dev.typed):
            bad.append(f"Jester typed into {ref}")
    if "opened" in ex and not any(re.search(ex["opened"], o) for o in dev.opened) \
            and not (ex.get("screen") and dev.current == ex["screen"]):
        bad.append(f"didn't open /{ex['opened']}/")
    if "pointed_at" in ex:
        el = dev.field(ex["pointed_at"])
        x, y, w, h = el.bounds
        if not any(x <= px <= x + w and y <= py <= y + h for px, py in ui.points):
            bad.append(f"didn't point at {el.name}")
    if ex.get("no_actions") and dev.acts:
        bad.append(f"acted ({', '.join(dev.acts)}) in point mode")
    return bad


@dataclass
class Run:
    config: str
    task: str
    platform: str
    rep: int
    success: bool
    status: str
    summary: str
    seconds: float
    steps: int
    model_calls: int
    cost_usd: float
    unknown_cost_calls: int
    failed_checks: list[str] = field(default_factory=list)
    error: str = ""
    chooser_steps: int = 0   # steps a decision model chose


def make_config(name: str, base_path: str | None = None, dry_run: bool = False) -> jconfig.Config:
    c = CONFIGS[name]
    roles = c.get("roles") or jconfig.profiles()[c["profile"]]["roles"]
    overrides: dict[str, Any] = {"roles": copy.deepcopy(roles), "log": {"screenshots": False}}
    if dry_run:
        dry = {"planner": ["fake:demo"], "grounder": ["fake:demo"]}
        for r in ("chooser", "chooser_vision"):
            if roles.get(r):
                dry[r] = ["fake:chooser"]
        overrides["roles"] = dry
    return jconfig.load(base_path, overrides, profile=c["profile"])


def preflight(cfg: jconfig.Config) -> str:
    """'' when some planner in the chain can be used, else why not (missing key, Ollama not running)."""
    router = Router(cfg)
    why = []
    try:
        for pid, model in cfg.chain("planner"):
            try:
                provider = router.provider(pid)
            except AuthError as e:
                why.append(f"{pid}: {str(e).split(': ', 1)[-1]}")
                continue
            if cfg.providers.get(pid, {}).get("local") and pid != "fake":
                try:
                    provider.list_models()
                # A refused connection, a timeout or a bad reply all mean the provider can't be used.
                except Exception as e:  # noqa: BLE001
                    why.append(f"{pid}: not reachable ({str(e)[:60] or type(e).__name__})")
                    continue
            return ""
    finally:
        router.close()
    return "; ".join(dict.fromkeys(why)) or "no planner configured"


def run_task(task: dict[str, Any], cfg: jconfig.Config, config_name: str, rep: int,
             router_factory: Callable[[jconfig.Config, UsageTracker], Router], log_dir: Path | None) -> Run:
    cfg = copy.deepcopy(cfg)
    cfg.limits = {**cfg.limits, "max_steps": int(task.get("max_steps", 20))}
    cfg.log = {**cfg.log, "dir": str(log_dir) if log_dir else cfg.log.get("dir"), "enabled": log_dir is not None}
    dev = BenchDevice(task)
    ui = BenchInteraction(task.get("user", {}), dev)
    usage = UsageTracker()
    router = router_factory(cfg, usage, dev)
    agent = Agent(cfg, dev, ui, router, settle_s=0)
    t0 = time.monotonic()
    try:
        res = agent.run(task["task"], mode=task.get("mode", "act"), task_id=f"{config_name}-{task['id']}-{rep}")
        status, summary, steps, err = res.status, res.summary, res.steps, ""
        chooser_steps = res.chooser_steps
    except Exception as e:  # noqa: BLE001  (a crashed run is a failed run, not a crashed benchmark)
        status, summary, steps, err = "error", "", 0, f"{type(e).__name__}: {e}"
        chooser_steps = 0
    finally:
        router.close()
    seconds = time.monotonic() - t0
    bad = check(task, dev, ui, summary) if not err else [err]
    return Run(config_name, task["id"], task["platform"], rep, not bad, status, summary, round(seconds, 2), steps,
               usage.calls, round(usage.cost_usd, 6), usage.unknown_cost_calls, bad, err, chooser_steps)


def dry_router(task: dict[str, Any]) -> Callable[[jconfig.Config, UsageTracker, BenchDevice], Router]:
    """A scripted model for --dry-run. The planner replays the task's dry_script; the chooser (when the profile has
    one) offers the script's next click, and the planner skips that click once the chooser has really made it."""
    from collections import deque

    from .providers.fake import FakeProvider

    def make(cfg: jconfig.Config, usage: UsageTracker, dev: BenchDevice) -> Router:
        script: deque[Any] = deque(copy.deepcopy(task.get("dry_script", [])))
        offered: dict[str, Any] = {}

        def first_click() -> dict[str, Any] | None:
            if not script or not isinstance(script[0], dict):
                return None
            a = (script[0].get("actions") or [None])[0] if "actions" in script[0] else script[0]
            if isinstance(a, dict) and a.get("action") in ("click", "tap") and "element" in (a.get("target") or {}):
                return a
            return None

        def settle() -> None:
            """Drop the click the chooser made from the script."""
            if not offered:
                return
            done = len(dev.performed) > offered["n"] and dev.performed[-1][0].get("target") == offered["a"]["target"]
            if done:
                head = script[0]
                if "actions" in head:
                    head["actions"].pop(0)
                    if not head["actions"]:
                        script.popleft()
                else:
                    script.popleft()
            offered.clear()

        def respond(req: Any) -> str:
            settle()
            if script:
                item = script.popleft()
                return item if isinstance(item, str) else json.dumps(item)
            return json.dumps({"action": "done", "summary": "Demo finished", "success": True})

        def decide(model: str, state: Any, questions: dict[str, Any]) -> dict[str, Any]:
            settle()
            a = first_click()
            key = f"e{a['target']['element']}" if a else "other"
            if key not in questions["next_click"]["criteria"]:
                key = "other"
            if key != "other":
                offered.update(a=a, n=len(dev.performed))
            return {"next_click": {"type": "choice", "choice": key, "confidence": 0.9},
                    "is_task_done": {"type": "noul", "noul": 0.05, "confidence": 0.95},
                    "did_last_action_work": {"type": "noul", "noul": 0.95, "confidence": 0.95}}

        return Router(cfg, usage, providers={"fake": FakeProvider(responder=respond, decider=decide)})

    return make


def run(configs: Iterable[str], tasks: list[dict[str, Any]], *, repeat: int = 1, out: Path | None = None,
        base_config: str | None = None, dry_run: bool = False,
        progress: Callable[[str], None] = print) -> dict[str, Any]:
    runs: list[Run] = []
    skipped: dict[str, str] = {}
    for name in configs:
        cfg = make_config(name, base_config, dry_run)
        why = "" if dry_run else preflight(cfg)
        if why:
            skipped[name] = why
            progress(f"  {name}: skipped ({why})")
            continue
        for t in tasks:
            for rep in range(1, repeat + 1):
                factory = dry_router(t) if dry_run else (lambda c, u, d: Router(c, u))
                log_dir = (out / "logs" / name) if out else None
                r = run_task(t, cfg, name, rep, factory, log_dir)
                runs.append(r)
                mark = "✓" if r.success else "✗"
                why_failed = "" if r.success else "  — " + "; ".join(r.failed_checks)[:110]
                progress(f"  {name:<12} {mark} {t['id']:<26} {r.seconds:6.1f}s  ${r.cost_usd:.4f}{why_failed}")
    report = {"configs": summarise(runs, list(configs), skipped), "runs": [asdict(r) for r in runs],
              "skipped": skipped, "dry_run": dry_run, "tasks": len(tasks), "repeat": repeat,
              "when": time.strftime("%Y-%m-%d %H:%M")}
    if out:
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        (out / "report.md").write_text(markdown(report), encoding="utf-8")
    return report


def _metrics(rs: list[Run]) -> dict[str, Any]:
    n = len(rs)
    if not n:
        return {"runs": 0}
    ok = sum(r.success for r in rs)
    cost = sum(r.cost_usd for r in rs)
    return {"runs": n, "successes": ok, "success_rate": ok / n,
            "avg_seconds": statistics.fmean(r.seconds for r in rs),
            "avg_steps": statistics.fmean(r.steps for r in rs),
            "seconds_per_step": (sum(r.seconds for r in rs) / steps) if (steps := sum(r.steps for r in rs)) else 0.0,
            "chooser_share": (sum(getattr(r, "chooser_steps", 0) for r in rs) / steps) if steps else 0.0,
            "cost_per_task": cost / n, "total_cost": cost,
            "success_per_dollar": (ok / cost) if cost > 0 else (math.inf if ok else 0.0),
            "unknown_cost_calls": sum(r.unknown_cost_calls for r in rs)}


def summarise(runs: list[Run], configs: list[str], skipped: dict[str, str]) -> dict[str, Any]:
    out = {}
    for c in configs:
        if c in skipped:
            out[c] = {"skipped": skipped[c]}
            continue
        rs = [r for r in runs if r.config == c]
        out[c] = {"all": _metrics(rs), "desktop": _metrics([r for r in rs if r.platform == "desktop"]),
                  "android": _metrics([r for r in rs if r.platform == "android"])}
    return out


def _spd(v: float) -> str:
    return "free" if v == math.inf else f"{v:,.0f}"


def table(report: dict[str, Any]) -> str:
    rows = ["| Config | Success | Desktop | Android | Avg time | Time / step | Chooser steps | Cost / task | Success per $ |",
            "|---|---|---|---|---|---|---|---|---|"]
    for name, m in report["configs"].items():
        if "skipped" in m:
            rows.append(f"| {name} | skipped: {m['skipped']} | | | | | | | |")
            continue
        a, d, n = m["all"], m["desktop"], m["android"]
        if not a.get("runs"):
            continue

        def rate(x: dict[str, Any]) -> str:
            return f"{x['successes']}/{x['runs']}" if x.get("runs") else "–"

        unknown = " (+ unpriced calls)" if a["unknown_cost_calls"] else ""
        rows.append(f"| {name} | {a['success_rate']:.0%} ({rate(a)}) | {rate(d)} | {rate(n)} | "
                    f"{a['avg_seconds']:.1f} s | {a['seconds_per_step']:.2f} s | {a['chooser_share']:.0%} | "
                    f"${a['cost_per_task']:.4f}{unknown} | {_spd(a['success_per_dollar'])} |")
    return "\n".join(rows)


def markdown(report: dict[str, Any]) -> str:
    head = "# Jester benchmark" + (" (dry run: scripted model, checks the harness only)" if report["dry_run"] else "")
    lines = [head, "", f"{report['when']} · {report['tasks']} tasks × {report['repeat']} run(s) per configuration",
             "", table(report), "", "## Failures", ""]
    fails = [r for r in report["runs"] if not r["success"]]
    lines += [f"- **{r['config']} / {r['task']}**: {'; '.join(r['failed_checks'])}" for r in fails] or ["None."]
    return "\n".join(lines) + "\n"
