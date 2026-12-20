"""The `jester` command.

  jester "open the downloads folder"      run a task on this desktop, with the HUD
  jester app                              stay running: Ctrl+Alt+J new task, hold Ctrl+Alt+V to talk
  jester "find X" --point                 show me where, don't click
  jester run --sim "email Sam"            run against the simulated screens with your configured model
  jester run --dry-run --stats "email Sam" fully offline (scripted fake model); --stats shows where time went
  jester --profile local-free run ...     pick a model profile: fast-cheap (default), local-free, max-quality
  jester doctor [--profile P] [--all]     test every key and model (never prints keys)
  jester models [--refresh] [--vision] [--free] [--provider openrouter]
  jester keys set OPENROUTER_API_KEY      store a key in the OS keychain
  jester keys list                        show where each key comes from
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
from typing import Any

from jester_core import config as jconfig
from jester_core import doctor, models, stats
from jester_core.loop import Agent, AgentControl, NullInteraction
from jester_core.secrets import install_log_redaction, secret_source, set_secret

COMMANDS = {"run", "app", "doctor", "models", "keys", "config", "-h", "--help", "--version"}
ICONS = {"ok": "✓", "warn": "!", "fail": "✗", "skip": "–", "?": "?"}


# --------------------------------------------------------------------------- terminal UI

def _timed_input(prompt: str, timeout: float) -> str | None:
    """Read a line from the keyboard with a timeout. None on timeout or when stdin is not a terminal."""
    if not sys.stdin.isatty():
        return None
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
        print()
        return None
    import select

    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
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


# --------------------------------------------------------------------------- commands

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
    return jconfig.load(getattr(args, "config", None), overrides or None, profile=getattr(args, "profile", None))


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
    if args.android:
        print("Driving an Android phone over ADB arrives in Phase 5.")
        return 2
    cfg = _load(args)
    router = None
    if args.dry_run:
        from jester_core.providers.fake import FakeProvider
        from jester_core.providers.router import Router

        cfg.roles["planner"] = ["fake:demo"]
        cfg.roles["grounder"] = []
        router = Router(cfg, providers={"fake": FakeProvider(script=DRY_RUN_SCRIPT)})
    router = _fake_router(args, cfg) or router
    if not (args.sim or args.dry_run):
        return _run_desktop(args, cfg, task, router)
    from jester_core.sim import SimDevice

    device = SimDevice("android" if args.platform == "android" else "desktop")
    ui = TerminalInteraction(args.quiet)
    agent = Agent(cfg, device, ui, router, settle_s=0)
    where = "dry run" if args.dry_run else f"simulated screens, profile {cfg.profile}"
    print(f"Jester │ {task}  ({where}, mode {args.mode or cfg.mode})")
    try:
        res = agent.run(task, mode=args.mode)
    except KeyboardInterrupt:
        agent.control.stop()
        print("\nStopped.")
        return 130
    finally:
        agent.router.close()
    print(f"\nResult: {res.status} — {res.summary}\nSteps: {res.steps} │ {res.usage.summary()}")
    if res.log_dir:
        print(f"Log:    {res.log_dir}")
    if args.stats:
        print("\n" + stats.table(res.timings) if res.timings else "\nNo action steps to time.")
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


def _gui_args(args: argparse.Namespace) -> dict[str, Any]:
    return {"theme": getattr(args, "theme", None), "reduce_motion": getattr(args, "reduce_motion", None)}


def _run_desktop(args: argparse.Namespace, cfg: jconfig.Config, task: str, router: Any) -> int:
    try:
        from .app import run_once
    except ImportError as e:
        print(f"Desktop control needs the desktop extras: pip install jester-desktop ({e})", file=sys.stderr)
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
    if res.log_dir:
        print(f"Log:    {res.log_dir}")
    if args.stats:
        print("\n" + stats.table(res.timings) if res.timings else "\nNo action steps to time.")
    return 0 if res.success else 1


def cmd_app(args: argparse.Namespace) -> int:
    try:
        from .app import run_resident
    except ImportError as e:
        print(f"The desktop app needs PySide6: pip install jester-desktop ({e})", file=sys.stderr)
        return 1
    cfg = _load(args)
    router = _fake_router(args, cfg)
    try:
        return run_resident(cfg, open_bar=args.open, router=router, tee=_hud_printer(args.quiet), **_gui_args(args))
    finally:
        if router is not None:
            router.close()


def cmd_doctor(args: argparse.Namespace) -> int:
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
          "  • fast-cheap (default): an OpenRouter key at openrouter.ai/keys, then  jester keys set OPENROUTER_API_KEY\n"
          "  • Gemini free tier:     a key at aistudio.google.com, then  jester keys set GEMINI_API_KEY\n"
          "  • local-free:           install Ollama, then  ollama pull qwen4:35b-a3b  and  jester --profile local-free ...")
    return 1


def cmd_models(args: argparse.Namespace) -> int:
    cfg = _load(args)
    if args.refresh:
        models.refresh(cfg, [args.provider] if args.provider else None,
                       progress=lambda pid, msg: print(f"  {pid}: {msg}"))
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


def cmd_keys(args: argparse.Namespace) -> int:
    cfg = _load(args)
    names = sorted({p["key_env"] for p in cfg.providers.values() if p.get("key_env")})
    if args.action == "list":
        for n in names:
            print(f"  {n:<24} {secret_source(n) or '-'}")
        return 0
    name = args.name
    if not name:
        print("Usage: jester keys set GROQ_API_KEY")
        return 2
    value = getpass.getpass(f"Paste {name} (input hidden): ").strip()
    if not value:
        print("Nothing entered.")
        return 1
    try:
        set_secret(name, value)
    except ImportError:
        print("The OS keychain needs the keyring package:  pip install 'jester[keyring]'\n"
              f"Or put {name}=... in {jconfig.config_dir() / '.env'}")
        return 1
    print(f"Saved {name} to the OS keychain.")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    path = jconfig.default_path()
    if args.action == "path":
        print(path)
    elif args.action == "init":
        if path.exists() and not args.force:
            print(f"{path} already exists (use --force to overwrite).")
            return 1
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(jconfig.EXAMPLE_TOML, encoding="utf-8")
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
    ap.add_argument("--version", action="version", version="jester 0.1.0")
    ap.add_argument("--config", help="path to config.toml")
    ap.add_argument("--profile", help="model profile: fast-cheap (default), local-free, max-quality")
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

    run = sub.add_parser("run", help="run a task", parents=[common])
    run.add_argument("task", nargs="*")
    run.add_argument("--sim", action="store_true", help="simulated screens, real model")
    run.add_argument("--dry-run", action="store_true", help="simulated screens and a scripted fake model (offline)")
    run.add_argument("--point", dest="mode", action="store_const", const="point", help="show me, don't do it")
    run.add_argument("--android", action="store_true", help="drive an Android phone over ADB (Phase 5)")
    run.add_argument("--platform", choices=["desktop", "android"], default="desktop",
                     help="with --sim/--dry-run: which simulated platform")
    run.add_argument("--model", "--planner", dest="model", action="append",
                     help="planner model provider:model (repeat for a fallback chain)")
    run.add_argument("--grounder", action="append", help="grounder model provider:model (repeatable)")
    run.add_argument("--stats", action="store_true", help="print per-step timing and the slowest part")
    run.add_argument("--max-steps", type=int)
    run.add_argument("--max-cost", type=float)
    run.add_argument("-q", "--quiet", action="store_true")
    run.add_argument("--fake-script", metavar="FILE.json", help=argparse.SUPPRESS)  # replay a scripted model (tests)
    run.set_defaults(func=cmd_run, mode=None)

    appp = sub.add_parser("app", help="stay running with hotkeys, the command bar and push-to-talk", parents=[common])
    appp.add_argument("--open", action="store_true", help="open the command bar right away")
    appp.add_argument("-q", "--quiet", action="store_true")
    appp.add_argument("--fake-script", metavar="FILE.json", help=argparse.SUPPRESS)
    appp.set_defaults(func=cmd_app)

    doc = sub.add_parser("doctor", help="test every key and model", parents=[common])
    doc.add_argument("--all", action="store_true", help="also test providers not used by any profile")
    doc.add_argument("--no-vision", action="store_true", help="skip the image test")
    doc.set_defaults(func=cmd_doctor)

    mod = sub.add_parser("models", help="list models", parents=[common])
    mod.add_argument("--refresh", action="store_true")
    mod.add_argument("--provider")
    mod.add_argument("--vision", action="store_true")
    mod.add_argument("--free", action="store_true")
    mod.add_argument("--json", action="store_true")
    mod.set_defaults(func=cmd_models)

    keys = sub.add_parser("keys", help="manage API keys", parents=[common])
    keys.add_argument("action", choices=["set", "list"])
    keys.add_argument("name", nargs="?")
    keys.set_defaults(func=cmd_keys)

    cfg = sub.add_parser("config", help="config file", parents=[common])
    cfg.add_argument("action", choices=["init", "path", "show"])
    cfg.add_argument("--force", action="store_true")
    cfg.set_defaults(func=cmd_config)
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # `jester "do X"` is shorthand for `jester run "do X"`.
    idx, takes_value = None, {"--config", "--profile", "--record", "--shots", "--theme", "--scale"}
    for i, a in enumerate(argv):
        if a.startswith("-") or (i and argv[i - 1] in takes_value):
            continue
        idx = i
        break
    if idx is not None and argv[idx] not in COMMANDS:
        argv = argv[:idx] + ["run"] + argv[idx:]
    ap = build_parser()
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING, format="%(name)s: %(message)s")
    install_log_redaction()
    if args.demo_hud:
        try:
            from .hud import demo
        except ImportError as e:
            print(f"The HUD needs PySide6: pip install 'jester' ({e})", file=sys.stderr)
            return 1
        return demo.main(args)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
