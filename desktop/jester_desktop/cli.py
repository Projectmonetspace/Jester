"""The `jester` command.

  jester "open the downloads folder"      run a task on this desktop, with the HUD
  jester setup [--text]                   paste a key: Jester loads the models and picks one
  jester app                              stay running: Ctrl+Alt+J new task, hold Ctrl+Alt+V to talk
  jester "find X" --point                 show me where, don't click
  jester --android "open the clock"       drive a phone over ADB (USB debugging on, nothing installed on it)
  jester run --sim "email Sam"            run against the simulated screens with your configured model
  jester run --dry-run --stats "email Sam" fully offline (scripted fake model); --stats shows where time went
  jester --profile local-free run ...     pick a model profile: instant (default), jester-0.5, fast-cheap, instant-free, local-free, max-quality
  jester doctor [--profile P] [--all]     test every key and model (never prints keys)
  jester bench [--configs instant,fast-cheap]  benchmark: 20 simulated tasks, success, time per step, cost
  jester models [--refresh] [--vision] [--free] [--provider openrouter]
  jester keys set OPENROUTER_API_KEY      store a key in the OS keychain
  jester keys list                        show where each key comes from
  jester tools [allow FOLDER | add SERVER]  what Jester may use besides the screen: files, MCP connections
  jester browser [connect|status|forget]
  jester send FILE                        send a file to your paired phone (jester phone lists them)
  jester skills [add NAME "what to do" | import SKILL.md | export NAME | remove NAME]
  jester config init|path|show
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from jester_core import __version__
from jester_core import config as jconfig
from jester_core import memory, onboard, schedule, stats
from jester_core.memory import Memory
from jester_core.loop import Agent, AgentControl, NullInteraction
from jester_core.schedule import Lock, Schedules
from jester_core.skills import Skills
from jester_core.secrets import (
    get_secret,
    install_log_redaction,
)
from jester_core.tools.kit import Kit

COMMANDS = {"fetch-model", "mcp-stdio", "run", "app", "worker", "schedule", "autostart", "setup", "selftest", "doctor", "models", "keys", "memory", "tools", "browser", "phone", "send", "agents", "update", "skills", "config", "log", "measure", "bench", "-h", "--help", "--version"}
ICONS = {"ok": "✓", "warn": "!", "fail": "✗", "skip": "–", "?": "?"}


# --------------------------------------------------------------------------- terminal UI

def _timed_input(prompt: str, timeout: float, newline_on_timeout: bool = True) -> str | None:
    """Read a line from the keyboard with a timeout. None on timeout or when stdin is not a terminal."""
    if not sys.stdin.isatty():
        return None
    if prompt:
        sys.stdout.write(prompt)
        sys.stdout.flush()
    if os.name == "nt":
        import msvcrt

        end, buf = time.monotonic() + timeout, ""
        while time.monotonic() < end:
            if msvcrt.kbhit():
                ch = msvcrt.getwche()
                if ch in "\r\n":
                    print()
                    return buf
                buf += ch
            time.sleep(0.05)
        if newline_on_timeout:
            print()
        return None
    import select

    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
        if newline_on_timeout:
            print()
        return None
    return sys.stdin.readline().rstrip("\n")


class TerminalInteraction(NullInteraction):
    """HUD as terminal lines. Approvals need a key press at this terminal (never automatic)."""

    def __init__(self, quiet: bool = False) -> None:
        super().__init__()
        self.quiet = quiet
        self._last = ("", "")

    def hud(self, state: dict[str, Any]) -> None:
        super().hud(state)
        key = (state["state"], state.get("text", ""))
        if self.quiet or key == self._last or state["state"] == "approval":
            return
        self._last = key
        extra = ""
        if state["state"] in ("done", "error"):
            extra = f"  [{state.get('model', '')}, {state.get('tokens', 0)} tokens, ${state.get('cost_usd') or 0:.4f}]"
        warn = state.get("warning", "")
        if warn and warn != getattr(self, "_warned", ""):
            self._warned = warn
            print(f"  {'warning':>9} │ {warn}")
        print(f"  {state['state']:>9} │ {state.get('text', '')}{extra}")

    def approve(self, prompt: str, category: str, timeout_s: float, control: AgentControl) -> bool:
        # Terminal runs get more time than the HUD's 5 s ring: reading a terminal is slower.
        t = max(timeout_s, 20)
        ans = _timed_input(f"  ⚠ APPROVAL ({category}) │ {prompt}  Type y + Enter within {t:.0f}s to allow: ", t)
        return (ans or "").strip().lower() in ("y", "yes")

    def handoff(self, prompt: str, control: AgentControl) -> bool:
        ans = _timed_input(f"  ✋ YOUR TURN │ {prompt}\n    Press Enter when done (or type s to stop): ", 600)
        return ans is not None and ans.strip().lower() != "s"

    def ask(self, question: str, control: AgentControl) -> str | None:
        ans = _timed_input(f"  ? {question}\n    > ", 600)
        return ans if ans else None

    def point(self, point: tuple[int, int], label: str, shape: str, control: AgentControl) -> bool:
        ans = _timed_input(f"  👉 {label} (at {point[0]},{point[1]}). Enter = next, s = stop: ", 600)
        return ans is not None and ans.strip().lower() != "s"


class AdbInteraction(TerminalInteraction):
    """The terminal UI for a phone driven over adb. Touching the phone pauses the task (see android/watch.py);
    this asks at the terminal whether to carry on. While it waits on the person (an approval, a handoff, a
    question), touches on the phone are theirs to make and pause nothing."""

    GRACE_S = 1.0  # a finger still on the glass as the person presses Enter is not a takeover

    def __init__(self, quiet: bool = False) -> None:
        super().__init__(quiet)
        self.control: AgentControl | None = None
        self._waiting = 0
        self._free_at = 0.0

    def busy(self) -> bool:
        return self._waiting > 0 or time.monotonic() < self._free_at

    def _wait(self, fn: Any, *a: Any) -> Any:
        self._waiting += 1
        try:
            return fn(*a)
        finally:
            self._waiting -= 1
            self._free_at = time.monotonic() + self.GRACE_S

    def approve(self, prompt: str, category: str, timeout_s: float, control: AgentControl) -> bool:
        return self._wait(super().approve, prompt, category, timeout_s, control)

    def handoff(self, prompt: str, control: AgentControl) -> bool:
        return self._wait(super().handoff, prompt, control)

    def ask(self, question: str, control: AgentControl) -> str | None:
        return self._wait(super().ask, question, control)

    def point(self, point: tuple[int, int], label: str, shape: str, control: AgentControl) -> bool:
        return self._wait(super().point, point, label, shape, control)

    def hud(self, state: dict[str, Any]) -> None:
        super().hud(state)
        c = self.control
        # "paused" also opens handoffs and questions; only a takeover sets the control's pause flag.
        if state["state"] != "paused" or c is None or not c.paused:
            return
        if not sys.stdin.isatty():  # nobody at a keyboard: give the phone back after a moment
            c.sleep(5)
            c.resume()
            return
        print("    Enter = carry on · s + Enter = stop · (Volume-down twice on the phone also stops)", flush=True)
        while c.paused and not c.stopped:
            ans = _timed_input("", 0.25, newline_on_timeout=False)
            if ans is None:
                continue
            if ans.strip().lower() in ("s", "stop"):
                c.stop()
            else:
                c.resume()


# --------------------------------------------------------------------------- commands

def _settle(args: argparse.Namespace) -> None:
    """New installs start with hands-free off; one from before keeps what it had."""
    from jester_core import onboard

    try:
        onboard.settle_hands_free(getattr(args, "config", None))
    except Exception:
        logging.getLogger(__name__).debug("couldn't write the hands-free setting", exc_info=True)


def _load(args: argparse.Namespace) -> jconfig.Config:
    overrides: dict[str, Any] = {}
    planner = (getattr(args, "model", None) or []) + (getattr(args, "planner", None) or [])
    if planner:
        overrides.setdefault("roles", {})["planner"] = planner
    if getattr(args, "grounder", None):
        overrides.setdefault("roles", {})["grounder"] = args.grounder
    if getattr(args, "max_steps", None):
        overrides.setdefault("limits", {})["max_steps"] = args.max_steps
    if getattr(args, "max_cost", None) is not None:
        overrides.setdefault("limits", {})["max_cost_usd"] = args.max_cost
    try:
        moved = onboard.migrate_file_keys()
        if moved:
            logging.getLogger(__name__).info("moved %s from the .env file to the OS keychain", ", ".join(moved))
    except Exception:
        logging.getLogger(__name__).debug("couldn't move keys to the keychain", exc_info=True)
    try:
        if onboard.upgrade_old_default(getattr(args, "config", None)):
            logging.getLogger(__name__).info("config.toml: moved from v0.1's default profile (fast-cheap) to %s", jconfig.DEFAULT_PROFILE)
    except Exception:
        logging.getLogger(__name__).debug("couldn't upgrade the default profile", exc_info=True)
    cfg = jconfig.load(getattr(args, "config", None), overrides or None, profile=getattr(args, "profile", None))
    from jester_core import vault

    vault.use(bool(cfg.log.get("encrypt", True)))
    return cfg


# The offline demo: batched replies, as the real planner sends them.
DRY_RUN_SCRIPT = [
    {"thought": "Mail is on the home screen", "plan": "open Mail, compose, fill in, send",
     "actions": [{"action": "click", "target": {"element": 1}, "reason": "Opening Mail"}]},
    {"thought": "Start a new message", "actions": [{"action": "click", "target": {"element": 1}, "reason": "New message"}]},
    {"thought": "Fill in the message and send it in one go", "actions": [
        {"action": "type", "target": {"element": 1}, "text": "sam@example.com", "reason": "Adding recipient"},
        {"action": "type", "target": {"element": 3}, "text": "Lunch on Friday?", "reason": "Writing message"},
        {"action": "click", "target": {"element": 4}, "reason": "Sending", "risk": "send"}]},
    {"actions": [{"action": "done", "summary": "Sent the email to Sam", "success": True}]},
]


def cmd_run(args: argparse.Namespace) -> int:
    task = " ".join(args.task).strip()
    if not task:
        print("Tell me what to do, e.g.  jester run --sim \"email Sam about lunch\"")
        return 2
    cfg = _load(args)
    reply = Skills().handle(task) if cfg.skills.get("enabled", True) else None
    if reply is None:
        reply = memory.handle(task, Memory() if cfg.memory.get("enabled", True) else None)
    if reply is None and cfg.schedules.get("enabled", True):
        reply = Schedules().handle(task, [str(f) for f in cfg.files.get("folders") or []])
        if reply is not None:
            print(reply + _not_open())
            return 0
    if reply is not None:  # "remember …" is kept here, not run on the screen
        print(reply)
        return 0
    router = None
    if args.dry_run:
        from jester_core.providers.fake import FakeProvider
        from jester_core.providers.router import Router

        cfg.roles["planner"] = ["fake:demo"]
        cfg.roles["grounder"] = []
        router = Router(cfg, providers={"fake": FakeProvider(script=DRY_RUN_SCRIPT)})
    router = _fake_router(args, cfg) or router
    if router is None:
        from jester_core import fastpath, onboard

        quick = fastpath.match(task, "android" if args.android else "desktop") and args.mode != "point"
        if onboard.needs_setup(cfg) and not quick:
            print("No model is set up yet. Run  jester setup  (or open the Jester app) and paste an OpenRouter or "
                  "Gemini key; Jester loads the models and picks one. Offline demo:  jester run --dry-run \"...\"")
            return 2
    if args.android and not (args.sim or args.dry_run):
        return _run_android(args, cfg, task, router)
    if args.android:
        args.platform = "android"
    if not (args.sim or args.dry_run):
        return _run_desktop(args, cfg, task, router)
    from jester_core.sim import SimDevice

    device = SimDevice("android" if args.platform == "android" else "desktop")
    ui = TerminalInteraction(args.quiet)
    agent = Agent(cfg, device, ui, router, settle_s=0)
    kit = Kit(cfg, wait_s=30)
    kit.start()
    agent.tools = kit.box
    where = "dry run" if args.dry_run else f"simulated screens, profile {cfg.profile}"
    print(f"Jester │ {task}  ({where}, mode {args.mode or cfg.mode})")
    try:
        res = agent.run(task, mode=args.mode, think=getattr(args, "think", None))
    except KeyboardInterrupt:
        agent.control.stop()
        print("\nStopped.")
        return 130
    finally:
        agent.router.close()
        kit.close()
    print(f"\nResult: {res.status} — {res.summary}\nSteps: {res.steps} │ {res.usage.summary()}")
    print("Models: " + "\n        ".join(res.models))
    if res.log_dir:
        print(f"Log:    {res.log_dir}")
    if args.stats:
        _times(res)
    return 0 if res.success else 1


def _fake_router(args: argparse.Namespace, cfg: jconfig.Config) -> Any:
    """--fake-script FILE.json: replay scripted planner replies (end-to-end tests without a model)."""
    if not getattr(args, "fake_script", None):
        return None
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router

    with open(args.fake_script, encoding="utf-8") as fh:
        script = json.load(fh)
    cfg.roles["planner"] = ["fake:script"]
    cfg.roles["grounder"] = []
    return Router(cfg, providers={"fake": FakeProvider(script=script)})


def _hud_printer(quiet: bool) -> Any:
    """Echo HUD states to the terminal while the HUD runs (approvals are answered on the HUD only)."""
    last: list[tuple[str, str]] = [("", "")]

    def tee(state: dict[str, Any]) -> None:
        st, text = state.get("state", ""), state.get("text", "")
        if quiet or (st, text) == last[0] or st in ("hidden", "listening"):
            return
        last[0] = (st, text)
        if st == "approval":
            text = f"{(state.get('approval') or {}).get('prompt') or text}  (approve or cancel on the HUD)"
        print(f"  {st:>9} │ {text}", flush=True)

    return tee


# Never "pip install jester": that name on PyPI is another project.
MISSING_PARTS = ("some parts are missing. In a clone of Jester run: uv sync --all-packages. "
                 "Other ways to install: https://github.com/Projectmonetspace/Jester/blob/main/docs/SETUP.md")


def _gui_args(args: argparse.Namespace) -> dict[str, Any]:
    return {"theme": getattr(args, "theme", None), "reduce_motion": getattr(args, "reduce_motion", None)}


def _run_desktop(args: argparse.Namespace, cfg: jconfig.Config, task: str, router: Any) -> int:
    try:
        from .app import run_once
    except ImportError as e:
        print(f"Desktop control can't start: {MISSING_PARTS} ({e})", file=sys.stderr)
        return 1
    mode = args.mode or None
    print(f"Jester │ {task}  (this desktop, profile {cfg.profile}, mode {mode or cfg.mode})")
    print("        Esc twice stops · moving the mouse pauses · approvals happen on the HUD")
    res = run_once(cfg, task, mode, router=router, tee=_hud_printer(args.quiet), **_gui_args(args))
    if router is not None:
        router.close()
    if res is None:
        print("\nStopped.")
        return 130
    print(f"\nResult: {res.status} — {res.summary}\nSteps: {res.steps} │ {res.usage.summary()}")
    print("Models: " + "\n        ".join(res.models))
    if res.log_dir:
        print(f"Log:    {res.log_dir}")
    if args.stats:
        _times(res)
    return 0 if res.success else 1


def _run_android(args: argparse.Namespace, cfg: jconfig.Config, task: str, router: Any) -> int:
    """Drive a phone over adb: nothing installed on it, approvals at this terminal."""
    from .android.adb import Adb, AdbError, find_adb, pick_device
    from .android.device import AdbDevice
    from .android.watch import PhoneWatch

    path = find_adb()
    if not path:
        print("adb not found. Install Android platform-tools (developer.android.com/tools/releases/platform-tools)\n"
              "and put it on PATH, or set JESTER_ADB to the adb binary.", file=sys.stderr)
        return 1
    try:
        devices = Adb(None, path).devices()
    except AdbError as e:
        print(f"adb failed: {e}", file=sys.stderr)
        return 1
    serial, problem = pick_device(devices, args.serial)
    if serial is None:
        print(problem, file=sys.stderr)
        return 1
    adb = Adb(serial, path)
    device = AdbDevice(adb)
    ui = AdbInteraction(args.quiet)
    agent = Agent(cfg, device, ui, router, settle_s=0.5)
    ui.control = agent.control
    watch = PhoneWatch(adb, agent.control, ui.busy)
    watching = watch.start()
    viewer = _scrcpy(path, serial) if args.view else None
    model = next((d.model for d in devices if d.serial == serial), "") or serial
    print(f"Jester │ {task}  (Android: {model}, profile {cfg.profile}, mode {args.mode or cfg.mode})")
    print("        " + ("touching the phone pauses · Volume-down twice stops · " if watching else
                        "can't watch the phone's touchscreen, so touching it won't pause me · ")
          + "Ctrl+C stops · approvals happen here")
    try:
        res = agent.run(task, mode=args.mode, think=getattr(args, "think", None))
    except KeyboardInterrupt:
        agent.control.stop()
        print("\nStopped.")
        return 130
    finally:
        watch.stop()
        if viewer is not None:
            viewer.terminate()
        device.close()
        agent.router.close()
    print(f"\nResult: {res.status} — {res.summary}\nSteps: {res.steps} │ {res.usage.summary()}")
    print("Models: " + "\n        ".join(res.models))
    if res.log_dir:
        print(f"Log:    {res.log_dir}")
    if args.stats:
        _times(res)
    return 0 if res.success else 1


def _scrcpy(adb_path: str, serial: str) -> Any:
    """A view-only mirror of the phone in a window (scrcpy, if installed). Jester never sends input through it."""
    import shutil
    import subprocess

    exe = shutil.which("scrcpy")
    if not exe:
        print("        (--view needs scrcpy: github.com/Genymobile/scrcpy; carrying on without a mirror)")
        return None
    env = dict(os.environ, ADB=adb_path)
    try:
        return subprocess.Popen([exe, "-s", serial, "--no-control", "--window-title", "Jester: phone"],
                                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        print(f"        (couldn't start scrcpy: {e})")
        return None


def cmd_inbound(args: argparse.Namespace) -> int:
    from .mcp_stdio import run
    return run(args)


def cmd_app(args: argparse.Namespace) -> int:
    try:
        from .app import run_resident
    except ImportError as e:
        print(f"The desktop app can't start: {MISSING_PARTS} ({e})", file=sys.stderr)
        return 1
    cfg = _load(args)
    router = _fake_router(args, cfg)
    try:
        return run_resident(cfg, open_bar=args.open, tools_page=args.open_tools, router=router,
                            tee=_hud_printer(args.quiet), **_gui_args(args))
    finally:
        if router is not None:
            router.close()


def _not_open() -> str:
    """Said after changing schedules when no Jester is there to run them."""
    lock = Lock()
    if not lock.take():
        return ""
    lock.release()
    return "\nJester isn't open: schedules only run while it is. Start it with  jester app  (or  jester autostart on)."


def cmd_schedule(args: argparse.Namespace) -> int:
    """Tasks and reminders for later."""
    plan, text = Schedules(), " ".join(args.text).strip()
    if args.action == "list":
        print("\n".join(f"  {n}. {line}" for n, line in enumerate(plan.lines(), 1))
              or "Nothing is scheduled. For example:  jester schedule add \"every day at 9 check my email\"")
        if plan.items:
            print(("\n  Paused: nothing runs until  jester schedule resume" if plan.paused else "") + _not_open())
        return 0
    if args.action == "add":
        got = schedule.parse(text, plan.now())
        if got is None or got.intent not in ("add", "unclear"):
            print("I couldn't find a time in that. For example:  jester schedule add \"every day at 9 check my email\"")
            return 2
        before = {i["id"] for i in plan.items}
        print(plan.handle(text, [str(f) for f in _load(args).files.get("folders") or []]))
        if not {i["id"] for i in plan.items} - before:
            return 1
        print(_not_open().strip())
        return 0
    if args.action in ("pause", "resume") and not text:
        plan.set_paused(args.action == "pause")
        print("Paused." if plan.paused else "Running again." + _not_open())
        return 0
    found = [plan.items[int(text) - 1]] if text.isdigit() and 0 < int(text) <= len(plan.items) else plan.find(text)
    if len(found) != 1:
        print("Which one? Give its number from  jester schedule list" if found or not text else f"No schedule like “{text}”.")
        return 1
    item = found[0]
    if args.action == "remove":
        plan.remove({item["id"]})
    elif args.action == "run":
        if plan.paused:
            print("Schedules are paused:  jester schedule resume")
            return 1
        if not item["on"]:
            print("That one is off:  jester schedule resume " + text)
            return 1
        plan.run_now(item["id"])
    else:
        plan.switch(item["id"], args.action == "resume")
    print({"remove": "Removed", "run": "Starting soon", "pause": "Off", "resume": "On"}[args.action] + f": {item['text']}"
          + (_not_open() if args.action in ("run", "resume") else ""))
    return 0


def cmd_autostart(args: argparse.Namespace) -> int:
    from . import autostart

    if args.action != "status":
        try:
            autostart.turn(args.action == "on")
        except OSError as e:
            print(f"Couldn't change that: {e}", file=sys.stderr)
            return 1
    print("Jester starts when you sign in." if autostart.enabled() else "Jester doesn't start by itself.")
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    """A screen for another Jester (started by it, see workers.py), or a try-out of one you set up."""
    from . import workers

    if args.check is not None:
        cfg = _load(args)
        known = workers.available(cfg)
        name = args.check.lower()
        if name not in known:
            print(f"No worker called {args.check!r}. " + (f"There are: {', '.join(known)}." if known else
                  "Add one to config.toml, see docs/BACKGROUND.md."), file=sys.stderr)
            return 1
        t0 = time.monotonic()
        try:
            dev = workers.WorkerDevice(name, known[name])
            try:
                obs = dev.observe()
            finally:
                dev.close()
        except Exception as e:  # noqa: BLE001
            print(f"✗ {e}", file=sys.stderr)
            return 1
        out = os.path.abspath(f"worker-{name}.jpg")
        obs.image.save(out)
        print(f"✓ {name}: {obs.width}x{obs.height}, ready in {time.monotonic() - t0:.1f} s. What it shows: {out}")
        return 0
    if sys.stdin is None or sys.stdin.isatty():
        print("This is started by another Jester, with a command like: ssh me@box jester worker --virtual\n"
              "Set it up in config.toml ([workers.box] command = \"…\"), then try it: jester worker --check box",
              file=sys.stderr)
        return 1
    return workers.serve(virtual=args.virtual, size=args.size)


def cmd_setup(args: argparse.Namespace) -> int:
    """Paste a key; Jester checks it, loads the models and picks one (window, or --text in a terminal)."""
    cfg = _load(args)
    if not args.text:
        try:
            from .setup_window import run_setup
        except ImportError as e:
            print(f"The setup window needs PySide6 ({e}); using the terminal instead.")
        else:
            return run_setup(cfg)
    return _setup_text(cfg, args.measure)


def _setup_text(cfg: jconfig.Config, measure: bool = False) -> int:
    """Paste a key, then choose the planner from the top picks. Only --measure asks models to answer."""
    from jester_core import catalogue, onboard, picks, slots, speedtest

    key = get_secret("OPENROUTER_API_KEY")
    if key:
        print(f"OpenRouter key saved (…{key[-4:]}). Press Enter to keep it, or paste a key (any provider).")
    value = getpass.getpass("Paste an API key, input hidden: ").strip()
    if value:
        name = onboard.detect_key(value)
        if name is None:
            print("I can't tell which provider that key is for. Use:  jester keys set NAME_API_KEY  (jester keys list shows the names).")
            return 1
        pid = next((p for p, d in cfg.providers.items() if d.get("key_env") == name), "")
        label = catalogue.provider_name(pid, cfg.providers.get(pid))
        if sys.stdin.isatty() and input(f"It looks like a key for {label}. Save it for {label}? [Y/n] ").strip().lower() in ("n", "no"):
            print("Nothing saved. Use:  jester keys set NAME_API_KEY")
            return 1
        if name != "OPENROUTER_API_KEY":
            print(f"Saved {label}'s key ({_store_key(name, value)}). Your other keys are unchanged.")
            if name == "GEMINI_API_KEY" and not key:
                onboard.save_roles(onboard.gemini_only_roles(), cfg.source or None)
            print(slots.line(jconfig.load(cfg.source or None)))
            return 0
        key = value
    if not key:
        print("No key entered.")
        return 1
    info = picks.key_info(key)
    if not info["ok"]:
        print(info["error"])
        return 1
    if value:
        print(f"Key saved ({_store_key('OPENROUTER_API_KEY', key)}).")
    print("Loading the model lists (free: no model is asked to answer)…")
    cat = catalogue.refresh(cfg)
    top = catalogue.top_picks(cat.models, speedtest.saved(), info["has_credits"])
    if not top:
        print("No usable model found." + (f" ({cat.problems})" if cat.problems else ""))
        return 1
    if measure:
        ms = [m for _, m in top]
        print(f"Measuring speed: one tiny request to each of {len(ms)} models ({speedtest.estimate_text(ms)})…")
        speedtest.run(cfg, [m.ref for m in ms])
        top = catalogue.top_picks(cat.models, speedtest.saved(), info["has_credits"])
    if not info["has_credits"]:
        print("This account has no credits, so only free models work (daily request limit). "
              "Add credits at https://openrouter.ai/credits for the others.")
    want = "recommended" if info["has_credits"] else "free"
    default = next((i for i, (labels, _) in enumerate(top) if want in labels), 0)
    took = speedtest.saved()
    for i, (labels, m) in enumerate(top, 1):
        print(f"  {i}. {m.maker} {m.name}: {', '.join(labels)}; {catalogue.cost_text(m)}; {catalogue.speed_text(m, took)}"
              f"{'   ← default' if i - 1 == default else ''}")
    ans = input(f"Choose the planner, 1-{len(top)} (Enter = default): ").strip() if sys.stdin.isatty() else ""
    m = top[int(ans) - 1 if ans.isdigit() and 1 <= int(ans) <= len(top) else default][1]
    path = slots.choose(cfg, "planner", m.ref)
    print(f"{slots.line(jconfig.load(path))}\n(saved in {path}). Try:  jester \"open the downloads folder\"")
    if not (cfg.voice or {}).get("hands_free"):
        print("Hands-free is off. To talk without a key: jester app, then tray icon → Hands-free listening.")
    return 0


def _times(res: Any) -> None:
    print("\n" + stats.table(res.timings) if res.timings else "\nNo action steps to time.")
    if line := res.moments.line():
        print(f"From the task to the screen: {line}")


def cmd_measure(args: argparse.Namespace) -> int:
    """How fast Jester starts here and what it uses while it waits. No model is called."""
    import tempfile

    from jester_core import vault

    from . import measure

    vault.leave_alone()
    cfg = _load(args)
    lines: list[str] = []

    def say(text: str) -> None:
        lines.append(text)
        if sys.stdout is not None:
            print(text, flush=True)
    before = os.environ.get("JESTER_HOME")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:      # your memory and tasks are left alone
        os.environ["JESTER_HOME"] = d
        cfg.browser["port"] = 0
        try:
            got = measure.run(cfg, args.idle, say)
        finally:
            os.environ.pop("JESTER_HOME") if before is None else os.environ.update(JESTER_HOME=before)
    if args.hear and (ears := measure.hear(args.hear)) is not None:
        got["hear_cpu"] = round(ears, 2)
        say(f"listening    {ears:.1f}% of one core while somebody speaks")
    if args.open:
        got.update(measure.opening(args.open, say))
    say(json.dumps(got))
    if args.out:
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


def cmd_selftest(args: argparse.Namespace) -> int:
    """Hidden: check that a packaged build has everything (CI runs it inside each download)."""
    lines: list[str] = []
    failed = 0

    def check(name: str, fn: Any, critical: bool = True) -> None:
        nonlocal failed
        try:
            lines.append(f"ok    {name}: {fn()}")
        except Exception as e:  # noqa: BLE001  (report every failure, then fail)
            lines.append(f"{'FAIL' if critical else 'warn'}  {name}: {type(e).__name__}: {e}")
            failed += critical

    from jester_core import onboard, picks, spec, vault, voice

    vault.leave_alone()

    check("spec", lambda: f"{len(spec.actions())} actions from {spec.spec_dir()}")
    check("catalogue", lambda: f"{len(spec.catalog()['providers'])} providers, picks for {picks.rules()['profile']}")
    check("config", lambda: f"profile {jconfig.load().profile}, setup needed: {onboard.needs_setup(jconfig.load())}")
    check("keyring", lambda: type(__import__('keyring').get_keyring()).__name__, critical=False)
    check("pynput", lambda: (__import__("pynput.keyboard"), __import__("pynput.mouse"), "keyboard + mouse")[-1])
    check("mss", lambda: __import__("mss").__version__ if hasattr(__import__("mss"), "__version__") else "loaded")
    check("microphone", lambda: __import__("sounddevice").get_portaudio_version()[1].split(",")[0],
          critical=False)
    check("voice", lambda: voice.describe(jconfig.load()), critical=False)

    def wake_word() -> str:
        import wave

        from jester_core import wake
        ears, heard = wake.LocalEars(), []
        for f in getattr(args, "hear", []):
            with wave.open(f) as w:
                heard.append(ears.hear(w.readframes(w.getnframes())).kind or "nothing")
        ears.close()
        return "ready, on this computer" + (f"; heard {', '.join(heard)}" if heard else "")
    check("wake word", wake_word, critical=bool(getattr(sys, "frozen", False)))

    def accessibility() -> str:
        from . import a11y
        return type(a11y.backend()).__name__
    check("accessibility", accessibility, critical=False)

    def office() -> str:
        import tempfile

        from jester_core.tools.files import Files

        from . import runner  # noqa: F401 - it says how PDFs are drawn
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            f = Files([d], Path(d) / "bin")
            for kind in ("docx", "xlsx", "pptx", "pdf"):
                f.make_doc({"path": f"{d}/a.{kind}", "text": "# नमस्ते\n\nHello"})
                assert "Hello" in f.read({"path": f"{d}/a.{kind}"}), kind
        return "Word, Excel, PowerPoint and PDF files made and read back"
    check("documents", office)

    def calendar_probe() -> str:
        import tempfile
        from pathlib import Path
        from datetime import datetime, timezone

        from .briefing import read
        local = datetime(2026, 12, 30, 5, 0, tzinfo=timezone.utc).astimezone()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            path = Path(d) / "example.ics"
            path.write_text("BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:sample\n"
                            "DTSTART;TZID=Asia/Kolkata:20261223T103000\nRRULE:FREQ=WEEKLY\n"
                            "SUMMARY:Check\nEND:VEVENT\nEND:VCALENDAR\n", encoding="utf-8")
            assert read(path, local.date()).entries == (local.strftime("%H:%M") + "    Check",)
        return "local calendar, time zone and weekly meeting"
    check("briefing", calendar_probe)

    def windows() -> str:
        from .app import ensure_qapp
        from .commandbar import CommandBar
        from .hud.window import HudWindow
        from jester_core.tools.kit import Kit

        from .setup_window import SetupWindow
        from .tools_window import ToolsWindow
        app = ensure_qapp()
        cfg = jconfig.load()
        kit = Kit(cfg)
        made = [HudWindow(True, True), CommandBar(True, True), SetupWindow(), ToolsWindow(lambda: cfg, lambda: kit, lambda: None)]
        app.processEvents()
        for w in made:
            w.close()
        return f"Qt {__import__('PySide6').__version__}: HUD, command bar, setup and tools windows"
    check("windows", windows)

    def whole_app() -> str:  # everything `jester app` puts together, on an empty data folder so yours stays as it is
        import tempfile

        from .app import DesktopApp
        before = os.environ.get("JESTER_HOME")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.environ["JESTER_HOME"] = d
            try:
                app = DesktopApp(jconfig.load(), resident=True)
                app.add_tray()
                app.open_tools()
                app.open_setup()
                app.reload_tools()
                app.session.show_ready()
                for _ in range(10):
                    app.qapp.processEvents()
                    time.sleep(0.02)
                if not app.hud.isVisible():
                    raise RuntimeError("the pill doesn't show")
                # Exercise the same Settings entry and sibling executable
                # that a user of this particular package will get.
                app._setup.open_agents()
                tools = app._tools
                if tools.shell.pages.currentIndex() != tools.agents_index:
                    raise RuntimeError("Settings did not open External agents")
                # A program connected once reaches this Jester through the command its configuration would hold.
                import threading

                from . import clients
                link = app.agents()
                try:
                    link.connect_program("x-selftest", "Self-test")
                    deadline = time.monotonic() + 10
                    while not link.address and time.monotonic() < deadline:
                        app.qapp.processEvents()
                        time.sleep(.01)
                    said: list[str] = []
                    asking = threading.Thread(target=lambda: said.append(clients.bridge("x-selftest")), daemon=True)
                    asking.start()
                    deadline = time.monotonic() + 30
                    while asking.is_alive() and time.monotonic() < deadline:
                        app.qapp.processEvents()
                        time.sleep(.01)
                    if said != [""]:
                        raise RuntimeError(f"the packaged connector for programs didn't answer: {said}")
                finally:
                    link.remove_program("x-selftest")
                if link.address:
                    raise RuntimeError("the connection for programs stayed open without any program")
                app._tools.close()
                app._setup.close()
                app.kit.close()
            finally:
                os.environ.pop("JESTER_HOME") if before is None else os.environ.__setitem__("JESTER_HOME", before)
        return "starts, with its tray menu, windows and MCP relay"
    check("the app", whole_app)

    def extension() -> str:
        from .page import extension_version, install_extension
        folder = install_extension()
        need = {"manifest.json", "background.js", "page.js", "popup.html", "popup.js", "popup.css", "icon48.png"}
        gone = need - {p.name for p in folder.iterdir()}
        if gone or not extension_version(folder):
            raise RuntimeError(f"missing {', '.join(sorted(gone)) or 'version'}")
        return f"{extension_version(folder)} in {folder}"
    check("browser extension", extension)

    def update_keys() -> str:   # what a later update is checked with is in this package
        from . import update_proof
        from cryptography import x509
        keys = json.loads(update_proof.KEYS.read_text(encoding="utf-8"))
        for a in keys["authorities"]:
            for c in a["chain"]:
                x509.load_der_x509_certificate(__import__("base64").b64decode(c))
        return f"{len(keys['logs'])} public logs known"
    check("update check", update_keys)

    def phone_link() -> str:   # keys and certificate, a listening port, a code
        import tempfile

        from .peer import Peers
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            p = Peers(port=0, folder=Path(d), name="selftest")
            code = p.open_pairing()
            p.stop()
        if not code:
            raise RuntimeError(p.error)
        return "encrypted link ready"
    check("phone link", phone_link)

    def offline_task() -> str:  # the real loop on simulated screens, with a scripted model
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, "script.json")
            with open(script, "w", encoding="utf-8") as f:
                json.dump([{"actions": [{"action": "scroll", "direction": "down", "reason": "look"}]},
                           {"actions": [{"action": "done", "summary": "checked", "success": True}]}], f)
            code = main(["run", "--sim", "-q", "--fake-script", script, "check the inbox"])
        if code != 0:
            raise RuntimeError(f"exit code {code}")
        return "scripted task finished"
    check("offline task", offline_task)

    report = f"jester selftest ({sys.platform}, frozen={getattr(sys, 'frozen', False)})\n" + "\n".join(lines) + "\n"
    print(report, end="")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report + ("PASS\n" if not failed else "FAIL\n"))
    return 1 if failed else 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from jester_core import doctor
    cfg = _load(args)
    scope = f"profile {args.profile}" if args.profile else "every profile"
    print(f"Config: {cfg.source or '(defaults; run `jester config init` to customise)'} │ active profile: {cfg.profile}")
    print(f"Checking {scope} (keys are never shown)…\n")

    def show(c: doctor.Check) -> None:
        lat = f" {c.latency_ms:.0f} ms" if c.latency_ms is not None else ""
        host = f" via {c.served_by}" if c.served_by else ""
        vis = " 👁" if c.vision else ""
        where = "/".join(c.roles) + (f" in {', '.join(c.profiles)}" if c.profiles else " (config)")
        print(f"  {ICONS.get(c.status, '?')} {c.ref}{vis}{lat}{host}  [{where}]  {c.price}")
        print(f"      key: {c.key or '-'} │ {c.detail}")
        for label, val in (("coords", c.coords), ("choice", c.choice)):
            if val:
                print(f"      {label}: {val}")

    try:
        results = doctor.run(cfg, profile=args.profile, include_all=args.all, vision=not args.no_vision,
                             progress=show)
    except ValueError as e:
        print(e)
        return 2
    working = {c.ref for c in results if c.status in ("ok", "warn")}
    first = next((f"{p}:{m}" for p, m in cfg.chain("planner") if f"{p}:{m}" in working), None)
    print()
    if first:
        g = next((f"{p}:{m}" for p, m in cfg.chain("grounder") if f"{p}:{m}" in working), None)
        print(f"Ready ({cfg.profile}): the planner will use {first} first"
              + (f", the grounder {g}." if g else "; no working grounder (canvas apps and games will be harder)."))
        return 0
    print(f"No working planner for profile {cfg.profile} yet. Options:\n"
          "  • instant (default) and fast-cheap: an OpenRouter key at openrouter.ai/keys, then  jester keys set OPENROUTER_API_KEY\n"
          "  • Gemini free tier:     a key at aistudio.google.com, then  jester keys set GEMINI_API_KEY\n"
          f"  • local-free:           install Ollama, then  ollama pull {_local_model()}  and  jester --profile local-free ...")
    return 1


def _local_model() -> str:
    return str(jconfig.profiles()["local-free"]["roles"]["planner"][0]).split(":", 1)[1]


def cmd_bench(args: argparse.Namespace) -> int:
    from jester_core import bench

    names = [c.strip() for c in args.configs.split(",") if c.strip()]
    unknown = [c for c in names if c not in bench.CONFIGS]
    if unknown:
        print(f"Unknown config {', '.join(unknown)}; choose from {', '.join(bench.CONFIGS)}")
        return 2
    tasks = bench.load_tasks(Path(args.tasks) if args.tasks else None)
    if args.only:
        want = {t.strip() for t in args.only.split(",")}
        tasks = [t for t in tasks if t["id"] in want or t["id"].split("-")[0] in want or t["platform"] in want]
    out = Path(args.out) if args.out else None
    print(f"Benchmark │ {len(tasks)} tasks × {args.repeat} on {', '.join(names)}"
          + ("  (dry run: scripted model, checks the harness)" if args.dry_run else ""))
    report = bench.run(names, tasks, repeat=args.repeat, out=out, base_config=getattr(args, "config", None),
                       dry_run=args.dry_run)
    print("\n" + bench.table(report))
    if out:
        print(f"\nWrote {out / 'report.md'} and {out / 'results.json'}")
    if args.dry_run:  # every task must be solvable with its scripted replies
        return 0 if all(r["success"] for r in report["runs"]) else 1
    return 0


def cmd_fetch_model(args: argparse.Namespace) -> int:
    from .model_download import run
    return run(args)


def cmd_models(args: argparse.Namespace) -> int:
    from jester_core import models
    cfg = _load(args)
    from jester_core import slots
    if args.preset:
        from jester_core import config as jconf
        known = [*jconf.profiles(), *slots.saved_presets()]
        if args.preset not in known:
            print(f"Unknown preset {args.preset!r}. Choose one of: {', '.join(known)}", file=sys.stderr)
            return 2
        cfg = jconf.load(slots.use_preset(cfg, args.preset))
    if args.slots or args.preset:
        print(f"Preset: {slots.current_preset(cfg)}")
        for name in slots.SLOTS:
            s = slots.now(cfg, name)
            rest = [r for r in s.chain if r != s.ref]
            print(f"  {s.title:<15} {s.name}" + (f"  ({s.ref})" if s.ref else "")
                  + (f"\n{'':<18}then {', '.join(rest)}" if rest else ""))
        last = slots.last()
        if last is not None:
            print("Last task:\n  " + "\n  ".join(slots.ran_lines(last) or ["No model was needed."]))
        return 0
    if args.refresh:
        models.refresh(cfg, [args.provider] if args.provider else None,
                       progress=lambda pid, msg: print(f"  {pid}: {msg}"))
        print("  Profile models, catalogue → live:")
        for r in models.profile_check(cfg):
            if not r["listed"]:
                print(f"    ✗ {r['ref']} ({r['role']}): not in the live list")
                continue
            def usd(v):
                return "?" if v is None else f"${v:.3g}"
            same = (r["seed_in"] is not None and r["live_in"] is not None and abs(r["seed_in"] - r["live_in"]) < 1e-9
                    and abs((r["seed_out"] or 0) - (r["live_out"] or 0)) < 1e-9)
            eyes = "takes images" if r["live_vision"] else "text only"
            if r["seed_vision"] is not None and bool(r["seed_vision"]) != bool(r["live_vision"]):
                eyes += f" (catalogue says {'images' if r['seed_vision'] else 'text only'})"
            kind = "decision" if r["decisions"] else "chat"
            was = "" if same else " (catalogue %s/%s)" % (usd(r["seed_in"]), usd(r["seed_out"]))
            mark = "✓" if same else "≠"
            print(f"    {mark} {r['ref']} ({r['role']}, {kind}): {usd(r['live_in'])}/{usd(r['live_out'])} "
                  f"per 1M{was}, {eyes}")
        for hit in models.watchlist_hits(cfg):
            print(f"  ★ {hit['name']} is now listed: {', '.join(hit['refs'][:4])}. "
                  f"Add it to the front of roles.grounder in config.toml ({hit['intended_role']}).")
    rows = models.listing(cfg, args.provider, args.vision, args.free)
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    for r in rows:
        dated = "".join(f", {c.get('price_in')}/{c.get('price_out')} from {c['effective_from']}" for c in r["price_changes"])
        hosts = f", hosts: {', '.join(r['hosts'])}" if r["hosts"] else ""
        print(f"  {'👁' if r['vision'] else '  '} {r['provider']}:{r['model']}  ({r['price']}{dated}, "
              f"coords {r['coords']}, {r['style']}{hosts})")
    print(f"\n{len(rows)} models. 👁 = can see images. Refresh live lists with --refresh.")
    return 0


def _store_key(name: str, value: str, to_file: bool = False) -> str:
    """Save a key and say where it went; without an OS keychain, ask before writing it to a file."""
    from jester_core import onboard

    where = onboard.save_key(name, value, "file" if to_file else "auto")
    if where != "session":
        return "OS keychain" if where == "keychain" else f"{where}, a private file"
    print("There's no working OS keychain here, so the key is kept only until Jester closes.")
    try:
        yes = input("Save it in a private file instead (readable by anyone with access to your account)? [y/N] ")
    except EOFError:
        yes = ""
    if yes.strip().lower() in ("y", "yes"):
        return f"{onboard.save_key(name, value, 'file')}, a private file"
    return "this session only"


def cmd_keys(args: argparse.Namespace) -> int:
    """One key per provider: list, set, test or remove. A key is only ever sent to its own provider."""
    from jester_core import catalogue, keys, slots

    cfg = _load(args)
    if args.action == "list":
        main, more = keys.rows(cfg)
        for r in main + [r for r in more if r.source]:
            print(f"  {r.id:<18} {r.key_env or '-':<24} {r.status}")
        print("\n  Others: " + ", ".join(r.id for r in more if not r.source))
        return 0
    if not args.name:
        print(f"Usage: jester keys {args.action} groq")
        return 2
    want = args.name.strip()
    pid = want.lower() if want.lower() in cfg.providers else next(
        (k for k, p in cfg.providers.items() if p.get("key_env") == want), "")
    if not pid or not cfg.providers[pid].get("key_env") and args.action != "test":
        print(f"There is no provider or key called {want!r}. See: jester keys list")
        return 2
    name, env = catalogue.provider_name(pid, cfg.providers[pid]), str(cfg.providers[pid].get("key_env") or "")
    if args.action == "sign-in":
        return _sign_in(cfg, pid, name)
    if args.action == "test":
        got = keys.test(cfg, pid)
        print(f"{name}: {got.text}")
        return 0 if got.ok else 1
    if args.action == "set" and pid == "chatgpt":
        print("There is no key for this. Use: jester keys sign-in chatgpt")
        return 2
    if args.action == "remove":
        uses = {s: refs for s, refs in slots.uses_of(cfg, pid).items() if slots.now(cfg, s).ref in refs}
        for s in uses:
            then = slots.replacements(cfg, s, pid, catalogue.cached())
            print(f"  {slots.TITLES[s]} uses it now. Afterwards: {then[0][1] if then and not then[0][0] else 'nothing, until you choose a model'}")
        ask = f"Sign out of your {name}?" if pid == "chatgpt" else f"Remove the {name} key?"
        if input(f"{ask} [y/N] ").strip().lower() != "y":
            print("Kept it.")
            return 1
        left = keys.remove(cfg, pid)
        print(f"A copy remains in {left}: remove it there." if left else f"{name} key removed.")
        return 1 if left else 0
    value = getpass.getpass(f"Paste your {name} key (input hidden): ").strip()
    if not value:
        print("Nothing entered.")
        return 1
    other = keys.suggest(cfg, value)
    if other and other != pid:
        theirs = catalogue.provider_name(other, cfg.providers[other])
        if input(f"This looks like a key for {theirs}. Save it for {name} anyway? [y/N] ").strip().lower() != "y":
            print(f"Not saved. Use: jester keys set {other}")
            return 1
    print(f"Saved the {name} key: {_store_key(env, value, bool(getattr(args, 'file', False)))}.")
    return 0


def _sign_in(cfg: jconfig.Config, pid: str, name: str) -> int:
    """The provider's own page in your browser; Ctrl+C stops waiting."""
    import webbrowser

    from jester_core import keys, sign_in

    def browse(url: str) -> None:
        print(f"Your browser opens {name}'s sign-in page. If it doesn't, open this address on this computer:\n{url}\n")
        webbrowser.open(url)
    try:
        if pid == "openrouter":
            print(f"Saved the {name} key: {keys.save(cfg, pid, sign_in.openrouter(browse))}.")
        elif pid == "chatgpt":
            print("If you agree on that page, OpenAI gets what you ask Jester and what is on the screen, within your plan's limits.")
            me = sign_in.chatgpt(browse)
            print(f"Signed in{f' as {me.email}' if me.email else ''}{'' if me.kept else ' (no keychain here, so only until this ends)'}. "
                  f"Manage usage: {sign_in.USAGE}")
        else:
            print(f"{name} has no sign-in for apps like this one. {keys.CLAUDE if pid == 'anthropic' else ''}\nUse: jester keys set {pid}")
            return 2
    except KeyboardInterrupt:
        print("Stopped. Nothing was changed.")
        return 1
    except sign_in.SignInError as e:
        print(e)
        return 1
    return 0


def cmd_memory(args: argparse.Namespace) -> int:
    """What you asked Jester to remember, on this device."""
    cfg = _load(args)
    if args.action in ("export-reminders", "clear-reminders"):
        from jester_core.reminders import Reminders
        store = Reminders()
        if args.action == "export-reminders" and len(args.text) != 1:
            print("Give one new file path for the plaintext export.")
            return 2
        try:
            if args.action == "export-reminders":
                store.export(Path(args.text[0]))
                print("Saved local reminders as plaintext.")
            elif input("Clear all local reminders? [y/N] ").strip().lower() == "y":
                store.clear()
                print("Cleared local reminders.")
            else:
                return 1
        except (OSError, ValueError):
            print("Could not access reminders or create a new export file.")
            return 1
        return 0
    mem = Memory()
    text = " ".join(args.text).strip()
    if args.action == "list":
        if not mem.facts:
            print("Nothing yet. Say or type “remember that …”." + ("" if cfg.memory.get("enabled", True)
                                                                    else " (Memory is off in config.toml.)"))
        for i, f in enumerate(mem.facts, 1):
            print(f"  {i:>3}. {f['text']}")
        print(f"\n  File: {mem.path}")
        return 0
    if args.action == "add":
        ok, msg = mem.add(text) if text else (False, "Usage: jester memory add \"my sister is Priya\"")
        print(msg)
        return 0 if ok else 1
    if args.action == "forget":
        if not text:
            print("Usage: jester memory forget sister")
            return 2
        gone = mem.forget(text)
        print("Forgot: " + "; ".join(gone) if gone else f"Nothing matched “{text}”.")
        return 0 if gone else 1
    if input(f"Forget all {len(mem.facts)} things? [y/N] ").strip().lower() != "y":
        print("Kept everything.")
        return 1
    print(f"Forgot {mem.clear()} things.")
    return 0


def cmd_browser(args: argparse.Namespace) -> int:
    """Connect Chrome or Edge, so Jester sees and uses pages directly."""
    from jester_core.tools.browser import Link

    from .page import prepare

    cfg = _load(args)
    link = Link(int(cfg.browser.get("port", 47831)))
    if args.action == "forget":
        link.forget_all()
        print("Unpaired every browser." + ("" if link.start() else " Restart Jester for it to take effect."))
        link.stop()
        return 0
    folder = prepare(link)
    print(f"Extension folder: {folder}\nPaired: {', '.join(link.paired) or 'none yet'}")
    if not (cfg.tools.get("enabled", True) and cfg.browser.get("enabled", True)):
        print("Turned off in config.toml ([browser] or [tools] enabled = false).")
    if args.action == "status":
        return 0
    if not link.start():
        print(f"Can't pair here: {link.error}. If Jester is running, use its tray icon → Tools → Browser.")
        return 1
    print("\n1. Open chrome://extensions (Edge: edge://extensions) and turn on Developer mode."
          "\n2. Press Load unpacked and choose the folder above."
          f"\n3. Click Jester's icon in the browser and type this code: {link.new_code()}\n\nWaiting (Ctrl+C stops)…")
    before, end = set(link._keys), time.monotonic() + 300
    try:
        while not set(link._keys) - before and time.monotonic() < end:
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    ok = bool(set(link._keys) - before)
    print("Connected. Jester uses it from the next task on." if ok else "No browser connected.")
    time.sleep(0.5 if ok else 0)
    link.stop()
    return 0 if ok else 1


def cmd_phone(args: argparse.Namespace) -> int:
    """The phones paired with this computer."""
    from .peer import Peers, addresses

    phones = Peers().phones
    print("Paired: " + (", ".join(phones.values()) or "none yet") + f"\nThis computer: {', '.join(addresses()) or 'no network'}")
    print("Connect or forget one in the running app: tray icon → Tools → Phone.")
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    """Send files to your phone. The running app does it, now or as soon as the phone connects."""
    from .peer import Peers
    from .together import queue_file

    peers = Peers()
    who = peers.pick(args.to)
    if not who:
        print(f"No paired phone is called {args.to}." if args.to else "No phone is connected yet: tray icon → Tools → Phone.")
        return 1
    files = [Path(f).expanduser().resolve() for f in args.files]
    bad = [str(f) for f in files if not f.is_file()]
    if bad:
        print("Not a file: " + ", ".join(bad))
        return 1
    for f in files:
        queue_file(f, who)
    print(f"{', '.join(f.name for f in files)} → {peers.phones[who]}, as soon as it is connected (Jester must be open).")
    return 0


def cmd_agents(args: argparse.Namespace) -> int:
    """The programs connected in Tools → External agents. Nothing can be connected or given access from here: that takes your click."""
    from . import agent_home, clients
    have = agent_home.programs()
    if args.action == "list":
        for client in have:
            s = clients.status(client)
            print(f"{client}: {s.why or clients.STATES[s.state]}")
        if not have:
            print("No program is connected. Connect one in Jester: Tools → External agents.")
        return 0
    if not args.names and not args.all:
        print("Say which one: jester agents remove codex, or --all.")
        return 2
    bad = 0
    for client in list(have) if args.all else args.names:
        if client not in have:
            print(f"{client}: not connected")
            bad = 1
            continue
        try:
            clients.remove(client).apply()
            print(f"{client}: taken out of its configuration")
        except (clients.Trouble, OSError) as e:             # without its key the entry opens nothing
            print(f"{client}: its key is gone, but its configuration couldn't be changed: {e}")
            bad = 1
        agent_home.forget(client)
    if args.leaving:                    # Jester is being uninstalled: its bridges end, the programs that started them go on
        agent_home.leave()
    return bad


def cmd_update(args: argparse.Namespace) -> int:
    """Is there a newer version? Asks GitHub, installs nothing. --back is for a version that doesn't open."""
    from jester_core import updates

    from . import updater
    if args.swap:                       # started by Jester itself, from the copy that comes in
        return updater.swap(args.swap)
    if args.recover:                    # at the sign-in after the computer went down in the middle of that
        return updater.recover()
    if args.back:
        try:
            v = updater.go_back()
        except updater.UpdateError as e:
            print(e)
            return 1
        print(f"Going back to {v}. It opens in about half a minute.")
        return 0
    text, page = updates.check()
    print(text + (f"\n{page}" if page else ""))
    return 0


def cmd_skills(args: argparse.Namespace) -> int:
    """Tasks you saved under a name."""
    from jester_core import skills

    store, rest = Skills(), args.args
    if args.action == "list":
        for s in store.items:
            how = f"{len(s.get('steps') or [])} steps" + (", from a file" if s.get("guide") else "") + (", with a check" if s.get("check") else "")
            print(f"  {s['name']:<28} {(s.get('task') or '(asks for nothing by itself)')[:70]}  ({how})")
        print(f"{'' if store.items else store._names()}\n  File: {store.path}")
        return 0
    if not rest:
        print(f"Usage: jester skills {args.action} " + {"add": 'NAME "what to do, in your words"', "import": "SKILL.md"}
              .get(args.action, "NAME"))
        return 2
    if args.action == "add":
        ok, msg = store.save(rest[0], " ".join(rest[1:]), check=args.check)
    elif args.action == "import":
        p = Path(rest[0]).expanduser()
        p = p / "SKILL.md" if p.is_dir() else p
        try:
            d = skills.from_markdown(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            print(f"Couldn't read {p}: {e}")
            return 1
        ok, msg = store.save(d["name"] or p.parent.name, "", guide=d["body"], check=d["check"])
        msg += (" It came from a file, so it only guides Jester: say what you want along with its name"
                f" (“run the {d['name'] or p.parent.name} skill and email Sam the result”).") if ok else ""
    elif args.action == "export":
        s = store._find(" ".join(rest))
        ok, msg = s is not None, skills.to_markdown(s) if s else "No skill with that name."
    else:
        gone = store.forget(" ".join(rest))
        ok, msg = gone is not None, f"Deleted “{gone}”." if gone else "No skill with that name."
    print(msg)
    return 0 if ok else 1


def cmd_tools(args: argparse.Namespace) -> int:
    """What Jester can use besides the screen: folders and MCP connections."""
    from jester_core.tools import mcp

    cfg = _load(args)
    act, rest = args.action, args.args
    cfg_path = cfg.source or None
    folders = [str(f) for f in cfg.files.get("folders") or []]
    try:
        servers = mcp.load()
        if act == "allow":
            if not rest:
                print("Usage: jester tools allow ~/Documents")
                return 2
            new = [str(Path(f).expanduser().resolve()) for f in rest]
            for f in new:
                if not Path(f).is_dir():
                    print(f"{f} is not a folder.")
                    return 1
            onboard.save_folders(list(dict.fromkeys(folders + new)), cfg_path)
            print("Jester may now read, create and tidy files in:\n  " + "\n  ".join(dict.fromkeys(folders + new))
                  + "\nWhat it reads there is sent to the model you chose. Replacing and deleting files still asks you.")
            return 0
        if act == "add":
            if not rest:
                print("Usage: jester tools add \"npx -y @modelcontextprotocol/server-everything\"   (or a web address, or "
                      "the JSON from the server's README)")
                return 2
            for name, server in mcp.parse_paste(" ".join(rest), args.name or "").items():
                server, moved = mcp.hide_keys(server, onboard.keychain_save)
                servers[name] = server
                left = [k for k, v in (server.get("env") or {}).items() if mcp.is_key(k, v)]
                print(f"Added {name}." + (f" {', '.join(moved)} went to your keychain." if moved else "")
                      + (f" No keychain here, so {', '.join(left)} stays in the file (only you can read it)." if left else ""))
            print(f"Saved in {mcp.save(servers)}. Every use of its tools asks you first; "
                  "`jester tools` lists them.")
            return 0
        if act in ("remove", "readonly"):
            if not rest:
                print(f"Usage: jester tools {act} NAME" + (" TOOL…" if act == "readonly" else ""))
                return 2
            if act == "remove" and (gone := str(Path(rest[0]).expanduser().resolve())) in folders or rest[0] in folders:
                onboard.save_folders([f for f in folders if f not in (gone, rest[0])], cfg_path)
                print(f"Jester no longer opens files in {rest[0]}.")
                return 0
            if rest[0] not in servers:
                print(f"No connection or folder called {rest[0]!r}.")
                return 1
            if act == "remove":
                del servers[rest[0]]
            else:
                servers[rest[0]]["readOnly"] = rest[1:]
            mcp.save(servers)
            mcp.forget_pins(rest[0])
            print(f"Removed {rest[0]}." if act == "remove" else
                  f"{rest[0]}: " + (f"{', '.join(rest[1:])} may run without asking." if rest[1:] else "every tool asks you first."))
            return 0
    except ValueError as e:
        print(e)
        return 1
    if not cfg.tools.get("enabled", True):
        print("Tools are off ([tools] enabled = false in config.toml).")
    print("Folders:" if folders else "Folders: none (jester tools allow ~/Documents)")
    for f in folders:
        print(f"  {f}" + ("" if Path(f).expanduser().is_dir() else "   (not found)"))
    print("Connections:" if servers else "Connections: none (jester tools add …)")
    if servers:
        kit = Kit(cfg)
        kit.start()
        kit.mcp.wait(120)
        for name, sv in servers.items():
            s = kit.mcp.servers.get(name)
            if s is None:
                print(f"  - {name}: turned off")
                continue
            print(f"  {ICONS['ok' if s.state == 'on' else 'fail']} {name}: "
                  + (f"{len(s.raw_tools)} tools" if s.state == "on" else s.error or s.state))
            for t in s.raw_tools:
                asks = "runs without asking" if t["name"] in s.free else "asks you"
                claim = " (the server says it only reads)" if mcp.says_read_only(t) and asks == "asks you" else ""
                if t["name"] in s.changed:
                    claim = f" (it changed since you let it run without asking; if that is fine: jester tools readonly {name} …)"
                print(f"      {t['name']:<28} {asks}{claim}")
        kit.close()
    print(f"\n  File: {mcp.path()}")
    return 0


def cmd_log(args: argparse.Namespace) -> int:
    """The logs are encrypted on disk; this shows one."""
    from jester_core import log

    cfg = _load(args)
    root = Path(cfg.log.get("dir") or log.log_dir())
    tasks = sorted((d for d in root.iterdir() if (d / "steps.jsonl").is_file()), reverse=True) if root.is_dir() else []
    if args.task:
        tasks = [d for d in tasks if d.name.startswith(args.task)] if args.task != "last" else tasks[:1]
        if not tasks:
            print("No such task. `jester log` lists them.", file=sys.stderr)
            return 1
        for rec in log.read(tasks[0]):
            print(json.dumps(rec, ensure_ascii=False))
        return 0
    for d in tasks[:30]:
        first = next((r for r in log.read(d) if r.get("task") or r.get("message")), {})
        print(f"{d.name}  {str(first.get('task') or first.get('message') or '')[:80]}")
    print("`jester log last`, or the start of a name, shows every step." if tasks else "No logs are kept.")
    return 0


def _settings_cli(args: argparse.Namespace) -> int:
    """`jester config …`: the same settings, checks and file as the window."""
    from jester_core import settings

    from . import autostart

    settings.external["startup.autostart"] = (autostart.enabled, autostart.turn)
    cfg = _load(args)
    name, words = args.name or "", " ".join(args.value or [])
    try:
        if args.action == "list":
            items = settings.search(name + " " + words) if name else settings.all_settings()
            page = ""
            for s in items:
                if s["page"] != page:
                    page = s["page"]
                    print(f"\n{next(p['title'] for p in settings.pages() if p['id'] == page)}")
                star = "*" if settings.changed(cfg, s["key"]) else " "
                print(f"{star} {s['key']:<36} {settings.show(s, settings.value(cfg, s['key'])):<24} {s['label']}")
            print("\n* changed by you. `jester config get NAME` explains one." if items else "No setting has these words.")
            return 0 if items else 1
        if args.action == "export":
            text = json.dumps(settings.export(cfg), indent=1, ensure_ascii=False) + "\n"
            if name:
                Path(name).write_text(text, encoding="utf-8")
                print(f"Wrote {name}. Keys, folders and devices are not in it.")
            else:
                print(text, end="")
            return 0
        if args.action == "import":
            if not name:
                raise settings.SettingError("Which file? jester config import FILE")
            good, left = settings.read_export(Path(name).read_text(encoding="utf-8"))
            for k, v in good.items():
                print(f"{k} = {settings.show(settings.find(k), v)}")
            for line in left:
                print(f"left out  {line}")
            settings.save(cfg, good)
            print(f"{len(good)} settings taken over.")
            return 0
        if not name:
            raise settings.SettingError(f"Which setting? `jester config list` shows them; then: jester config {args.action} NAME")
        s = settings.find(name)
        if args.action == "set":
            value: Any = " ".join(args.value or [])
            if s["type"] == "map":
                value = {**settings.value(cfg, name), **dict(p.split("=", 1) for p in args.value if "=" in p)}
            elif s.get("no_limit") and str(value).lower() in ("none", "no limit", "off"):
                value = None
            settings.save(cfg, {name: value})
        elif args.action == "reset":
            settings.reset(cfg, [name])
        cfg = _load(args)
        print(f"{name} = {settings.show(s, settings.value(cfg, name))}")
        if args.action == "get":
            print(f"{s['label']}. {s['help']}".strip())
            print(f"default: {settings.show(s, s['default'])}"
                  + (f"; one of {', '.join(str(o) or 'empty' for o, _ in s['options'])}" if s.get("options") else "")
                  + (f"; {s['min']} to {s['max']}" if "min" in s else ""))
        elif "After a restart" in s["help"]:
            print("It applies after Jester is started again.")
        return 0
    except (settings.SettingError, OSError) as e:
        print(e, file=sys.stderr)
        return 1


def cmd_config(args: argparse.Namespace) -> int:
    path = jconfig.default_path()
    if args.action == "path":
        print(path)
    elif args.action in ("list", "get", "set", "reset", "export", "import"):
        return _settings_cli(args)
    elif args.action == "init":
        if path.exists() and not args.force:
            print(f"{path} already exists (use --force to overwrite).")
            return 1
        from jester_core import onboard

        keep = not path.exists() and onboard.used_before()       # hands-free was on before it was in the file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(jconfig.EXAMPLE_TOML, encoding="utf-8")
        if keep:
            onboard.save_values("voice", {"hands_free": True}, path)
        print(f"Wrote {path}")
    else:
        cfg = _load(args)
        print(json.dumps({"source": cfg.source, "profile": cfg.profile, "roles": cfg.roles, "limits": cfg.limits,
                          "planner": cfg.planner, "observation": cfg.observation, "voice": cfg.voice,
                          "safety": cfg.safety, "mode": cfg.mode}, indent=1))
    return 0


# --------------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="jester", description="Jester: sees your screen and does what you ask.")
    ap.add_argument("--version", action="version", version=f"jester {__version__}")
    ap.add_argument("--config", help="path to config.toml")
    ap.add_argument("--profile", help="model profile: instant (default), jester-0.5, fast-cheap, instant-free, local-free, max-quality")
    ap.add_argument("-v", "--verbose", action="store_true")
    demo = ap.add_argument_group("HUD demo")
    demo.add_argument("--demo-hud", action="store_true",
                      help="play every HUD state live on screen (sends no clicks or keys)")
    demo.add_argument("--record", metavar="FILE.mp4", help="with --demo-hud: render the demo to a video (needs ffmpeg)")
    demo.add_argument("--shots", metavar="DIR", help="with --demo-hud: render each state to PNG")
    demo.add_argument("--theme", choices=["auto", "dark", "light"], default="auto")
    demo.add_argument("--reduce-motion", action="store_const", const=True, default=None,
                      help="no springs, pulses or orbiting (default: follow the OS setting)")
    demo.add_argument("--scale", type=float, default=1.0, help="pixel ratio for --record")
    demo.add_argument("--once", action="store_true", help="live demo: quit after one loop")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="path to config.toml")
    common.add_argument("--profile", default=argparse.SUPPRESS, help="model profile")
    sub = ap.add_subparsers(dest="cmd")
    inbound = sub.add_parser("mcp-stdio", help="local MCP server over private pipes, session information only by default")
    inbound.add_argument("--allow-window-requests", action="store_true", help="show a local confirmation for each minimize request")
    inbound.add_argument("--require-launcher", metavar="PATH", help="require the direct parent to run this executable (absolute path)")
    inbound.add_argument("--client", metavar="NAME", help="a program connected in Tools → External agents; that is what its configuration starts")
    inbound.add_argument("--at", metavar="FOLDER", help="with --client: where that Jester keeps its connected programs, if not in the usual place")
    inbound.add_argument("--keep-key", metavar="REF", help=argparse.SUPPRESS)        # macOS: Jester itself calls this, with the key on the standard input
    inbound.add_argument("--desktop-session", help=argparse.SUPPRESS)               # until 0.13
    inbound.set_defaults(func=cmd_inbound)

    run = sub.add_parser("run", help="run a task", parents=[common])
    run.add_argument("task", nargs="*")
    run.add_argument("--sim", action="store_true", help="simulated screens, real model")
    run.add_argument("--dry-run", action="store_true", help="simulated screens and a scripted fake model (offline)")
    run.add_argument("--point", dest="mode", action="store_const", const="point", help="show me, don't do it")
    run.add_argument("--android", action="store_true",
                     help="drive an Android phone over ADB (USB debugging on; nothing is installed on the phone)")
    run.add_argument("--serial", help="with --android: which device, when several are connected (see adb devices)")
    run.add_argument("--view", action="store_true", help="with --android: mirror the phone in a window (needs scrcpy)")
    run.add_argument("--platform", choices=["desktop", "android"], default="desktop",
                     help="with --sim/--dry-run: which simulated platform")
    run.add_argument("--model", "--planner", dest="model", action="append",
                     help="planner model provider:model (repeat for a fallback chain)")
    run.add_argument("--grounder", action="append", help="grounder model provider:model (repeatable)")
    run.add_argument("--stats", action="store_true", help="print per-step timing and the slowest part")
    run.add_argument("--think", choices=["off", "low"],
                     help="let the planner think briefly for this task (low), only for hard planning; default off")
    run.add_argument("--max-steps", type=int)
    run.add_argument("--max-cost", type=float)
    run.add_argument("-q", "--quiet", action="store_true")
    run.add_argument("--fake-script", metavar="FILE.json", help=argparse.SUPPRESS)  # replay a scripted model (tests)
    run.set_defaults(func=cmd_run, mode=None)

    appp = sub.add_parser("app", help="stay running with hotkeys, the command bar and push-to-talk", parents=[common])
    entry = appp.add_mutually_exclusive_group()
    entry.add_argument("--open", action="store_true", help="open the command bar right away")
    entry.add_argument("--open-tools", choices=("external-agents", "parallel"),
                       help="open a Tools page after setup without granting permissions")
    appp.add_argument("-q", "--quiet", action="store_true")
    appp.add_argument("--after", type=int, metavar="PID", help=argparse.SUPPRESS)       # elevate.py: the Jester that is closing
    appp.add_argument("--home", help=argparse.SUPPRESS)
    appp.add_argument("--fake-script", metavar="FILE.json", help=argparse.SUPPRESS)
    appp.set_defaults(func=cmd_app)

    sch = sub.add_parser("schedule", help="tasks and reminders for later", parents=[common])
    sch.add_argument("action", choices=["list", "add", "remove", "pause", "resume", "run"], nargs="?", default="list")
    sch.add_argument("text", nargs="*", help='add: "every day at 9 check my email"; otherwise its number or a few of its words')
    sch.set_defaults(func=cmd_schedule)

    aut = sub.add_parser("autostart", help="start Jester when you sign in", parents=[common])
    aut.add_argument("action", choices=["on", "off", "status"], nargs="?", default="status")
    aut.set_defaults(func=cmd_autostart)

    wrk = sub.add_parser("worker", help="lend this computer's screen (or a virtual one) to another Jester", parents=[common])
    wrk.add_argument("--virtual", action="store_true", help="a screen of its own that nobody sees (Linux, needs Xvfb)")
    wrk.add_argument("--size", default="1280x800", help="of the virtual screen")
    wrk.add_argument("--check", metavar="NAME", help="try a worker from your config.toml and save what it shows")
    wrk.set_defaults(func=cmd_worker)

    stp = sub.add_parser("setup", help="paste a key; Jester loads the models and picks one", parents=[common])
    stp.add_argument("--text", action="store_true", help="in the terminal instead of a window")
    stp.add_argument("--measure", action="store_true",
                     help="with --text: time the top picks with one tiny paid request each (at most five)")
    stp.set_defaults(func=cmd_setup)

    mea = sub.add_parser("measure", help="how fast Jester starts on this computer and what it uses while it waits", parents=[common])
    mea.add_argument("--idle", type=float, default=15.0, metavar="SECONDS", help="how long to watch it doing nothing (default 15)")
    mea.add_argument("--hear", nargs="*", default=[], metavar="WAV", help="recordings to measure the wake word with")
    mea.add_argument("--open", metavar="APP", help="also open this app, and measure how long that takes")
    mea.add_argument("--out", help="also write the result to this file")
    mea.set_defaults(func=cmd_measure)

    slf = sub.add_parser("selftest", parents=[common])  # hidden: checks a packaged build
    slf.add_argument("--out", help="also write the report here")
    slf.add_argument("--hear", nargs="+", default=[], metavar="WAV", help="what the on-device wake word hears in these")
    slf.set_defaults(func=cmd_selftest)

    doc = sub.add_parser("doctor", help="test every key and model", parents=[common])
    doc.add_argument("--all", action="store_true", help="also test providers not used by any profile")
    doc.add_argument("--no-vision", action="store_true", help="skip the image test")
    doc.set_defaults(func=cmd_doctor)

    ben = sub.add_parser("bench", help="benchmark model configurations on simulated tasks", parents=[common])
    ben.add_argument("--configs", "--config-set", dest="configs", default="instant,fast-cheap,instant-free,local-free,max-quality,gemini-free",
                     help="comma-separated: instant, fast-cheap, instant-free, local-free, max-quality, gemini-free")
    ben.add_argument("--only", help="task ids, prefixes (d01) or a platform (desktop, android), comma-separated")
    ben.add_argument("--repeat", type=int, default=1, help="runs per task (models are not deterministic)")
    ben.add_argument("--tasks", help="tasks file (default bench/tasks.json)")
    ben.add_argument("--out", help="write report.md, results.json and step logs here")
    ben.add_argument("--dry-run", action="store_true", help="scripted model, no keys: checks the harness")
    ben.set_defaults(func=cmd_bench)

    download = sub.add_parser("fetch-model", help="verify and save one public GGUF from Hugging Face")
    download.add_argument("repo", help="owner/repository")
    download.add_argument("filename", help="top-level .gguf filename")
    download.add_argument("--revision", required=True, help="full 40-character repository commit")
    download.add_argument("--sha256", required=True, help="trusted SHA-256 of the file")
    download.add_argument("--bytes", required=True, type=int, help="exact file size in bytes")
    download.add_argument("--out", required=True, type=Path, help="destination .gguf file")
    download.set_defaults(func=cmd_fetch_model)

    mod = sub.add_parser("models", help="list models", parents=[common])
    mod.add_argument("--refresh", action="store_true")
    mod.add_argument("--provider")
    mod.add_argument("--vision", action="store_true")
    mod.add_argument("--free", action="store_true")
    mod.add_argument("--json", action="store_true")
    mod.add_argument("--slots", action="store_true", help="which model does each job, and what ran last")
    mod.add_argument("--preset", help="switch to a preset, e.g. jester-0.5: the models version 0.5.0 used")
    mod.set_defaults(func=cmd_models)

    keys = sub.add_parser("keys", help="manage API keys", parents=[common])
    keys.add_argument("action", choices=["set", "sign-in", "list", "test", "remove"])
    keys.add_argument("name", nargs="?", help="a provider (groq) or its key's name (GROQ_API_KEY)")
    keys.add_argument("--file", action="store_true",
                      help="store in a private .env file instead of the OS keychain (only if you have no keychain)")
    keys.set_defaults(func=cmd_keys)

    mem = sub.add_parser("memory", help="what you asked Jester to remember", parents=[common])
    mem.add_argument("action", choices=["list", "add", "forget", "clear", "export-reminders", "clear-reminders"], nargs="?", default="list")
    mem.add_argument("text", nargs="*")
    mem.set_defaults(func=cmd_memory)

    brw = sub.add_parser("browser", help="connect Chrome or Edge, so Jester uses pages directly", parents=[common])
    brw.add_argument("action", choices=["connect", "status", "forget"], nargs="?", default="connect")
    brw.set_defaults(func=cmd_browser)

    phn = sub.add_parser("phone", help="the phones paired with this computer", parents=[common])
    phn.set_defaults(func=cmd_phone)

    snd = sub.add_parser("send", help="send files to your phone", parents=[common])
    snd.add_argument("files", nargs="+")
    snd.add_argument("--to", default="", help="which phone, by name")
    snd.set_defaults(func=cmd_send)

    agt = sub.add_parser("agents", help="the programs connected in Tools → External agents: list, or remove", parents=[common])
    agt.add_argument("action", choices=["list", "remove"], nargs="?", default="list")
    agt.add_argument("names", nargs="*", help="remove: codex, claude-code, cursor, opencode, openclaw, or a name you gave")
    agt.add_argument("--all", action="store_true", help="remove: every one")
    agt.add_argument("--leaving", action="store_true", help=argparse.SUPPRESS)      # the uninstaller
    agt.set_defaults(func=cmd_agents)

    upd = sub.add_parser("update", help="is there a newer version? (asks GitHub, installs nothing)", parents=[common])
    upd.add_argument("--back", action="store_true", help="go back to the version before the last update (close Jester first)")
    upd.add_argument("--recover", action="store_true", help=argparse.SUPPRESS)
    upd.add_argument("--swap", metavar="FILE", default="", help=argparse.SUPPRESS)
    upd.set_defaults(func=cmd_update)

    skl = sub.add_parser("skills", help="tasks you saved under a name", parents=[common])
    skl.add_argument("action", choices=["list", "add", "import", "export", "remove"], nargs="?", default="list")
    skl.add_argument("args", nargs="*")
    skl.add_argument("--check", default="", help="with add: how to see that it worked, e.g. \"the mail is in the Sent folder\"")
    skl.set_defaults(func=cmd_skills)

    tls = sub.add_parser("tools", help="folders and MCP connections Jester may use", parents=[common])
    tls.add_argument("action", choices=["list", "allow", "add", "remove", "readonly"], nargs="?", default="list")
    tls.add_argument("--name", help="what to call the connection")
    tls.add_argument("args", nargs="*")
    tls.set_defaults(func=cmd_tools)

    lg = sub.add_parser("log", help="what Jester did: the last tasks, or every step of one", parents=[common])
    lg.add_argument("task", nargs="?", help="“last”, or the start of a name from the list")
    lg.set_defaults(func=cmd_log)

    cfg = sub.add_parser("config", help="every setting: list, get, set, reset, export, import", parents=[common])
    cfg.add_argument("action", choices=["list", "get", "set", "reset", "export", "import", "init", "path", "show"])
    cfg.add_argument("name", nargs="?", help="a setting (limits.max_steps), words to look for (list), or a file (export, import)")
    cfg.add_argument("value", nargs="*", help="set: the new value; “none” for no limit")
    cfg.add_argument("--force", action="store_true")
    cfg.set_defaults(func=cmd_config)
    return ap


def shorthand(argv: list[str]) -> list[str]:
    """`jester "do X"` is shorthand for `jester run "do X"`; run's own options may come first
    (`jester --android "do X"`)."""
    top = {"--config", "--profile", "--record", "--shots", "--theme", "--scale"}
    idx, takes_value = None, top | {"--serial", "--model", "--planner", "--grounder", "--max-steps", "--max-cost",
                                    "--platform", "--fake-script", "--think"}
    for i, a in enumerate(argv):
        if a.startswith("-") or (i and argv[i - 1] in takes_value):
            continue
        idx = i
        break
    if idx is None or argv[idx] in COMMANDS:
        return argv
    head, run_opts, i = [], [], 0
    top_flags = top | {"-v", "--verbose", "--demo-hud", "--reduce-motion", "--once"}
    while i < idx:
        a = argv[i]
        dest = head if a.split("=", 1)[0] in top_flags else run_opts
        dest.append(a)
        if a in takes_value and i + 1 < idx:
            dest.append(argv[i + 1])
            i += 1
        i += 1
    return head + ["run"] + run_opts + argv[idx:]


def _utf8_stdio() -> None:
    """Jester prints │ ✓ → and other symbols. A Windows pipe, file or old console uses a legacy code page that
    can't encode them (and a packaged build ignores PYTHONUTF8), which would crash the command: write UTF-8,
    replacing anything still unencodable."""
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if stream is not None and enc != "utf8" and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def _frozen_stdio() -> None:
    """A windowed build (double-clicked Jester.exe / Jester.app) has no console: send output to a log file."""
    if sys.stdout is not None and sys.stderr is not None:
        _utf8_stdio()
        return
    from jester_core.paths import log_dir

    try:
        log_dir().mkdir(parents=True, exist_ok=True)
        f = open(log_dir() / "jester-app.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        import io

        f = io.StringIO()
    sys.stdout = sys.stdout or f
    sys.stderr = sys.stderr or f
    _utf8_stdio()


def main(argv: list[str] | None = None) -> int:
    _frozen_stdio()
    if argv is None and getattr(sys, "frozen", False) and len(sys.argv) == 1:
        argv = ["app"]  # double-clicked: stay running (setup opens first when no model is set up)
    argv = shorthand(list(sys.argv[1:] if argv is None else argv))
    ap = build_parser()
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose and args.cmd != "fetch-model" else logging.WARNING, format="%(name)s: %(message)s")
    install_log_redaction()
    if args.demo_hud:
        try:
            from .hud import demo
        except ImportError as e:
            print(f"The HUD can't start: {MISSING_PARTS} ({e})", file=sys.stderr)
            return 1
        return demo.main(args)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    if getattr(args, "home", None):
        os.environ["JESTER_HOME"] = args.home
    if getattr(args, "after", None):
        from .updater import _wait_gone
        _wait_gone(args.after, 30)
    if args.func not in (cmd_inbound, cmd_fetch_model) and not (args.func is cmd_config and args.action in ("path", "init")):
        _settle(args)      # before anything else leaves files here
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
