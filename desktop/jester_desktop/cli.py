"""The `jester` command.

  jester "open the downloads folder"      run a task (desktop control arrives in Phase 3; use --sim now)
  jester run --sim "email Sam"            run against the simulated screens with your configured model
  jester run --dry-run "email Sam"        fully offline: simulated screens + a scripted fake model
  jester doctor [--all]                   test every key and model (never prints keys)
  jester models [--refresh] [--vision] [--free] [--provider groq]
  jester keys set GROQ_API_KEY            store a key in the OS keychain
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
from jester_core import doctor, models
from jester_core.loop import Agent, AgentControl, NullInteraction
from jester_core.secrets import install_log_redaction, secret_source, set_secret

COMMANDS = {"run", "doctor", "models", "keys", "config", "-h", "--help", "--version"}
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
    if getattr(args, "model", None):
        overrides.setdefault("roles", {})["actor"] = args.model
    if getattr(args, "planner", None):
        overrides.setdefault("roles", {})["planner"] = args.planner
    if getattr(args, "max_steps", None):
        overrides.setdefault("limits", {})["max_steps"] = args.max_steps
    if getattr(args, "max_cost", None) is not None:
        overrides.setdefault("limits", {})["max_cost_usd"] = args.max_cost
    return jconfig.load(getattr(args, "config", None), overrides or None)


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

        cfg.roles["actor"] = ["fake:demo"]
        cfg.roles["planner"] = []
        script = [
            {"thought": "Mail is on the home screen", "action": "click", "target": {"element": 1}, "reason": "Opening Mail"},
            {"thought": "Start a new message", "action": "click", "target": {"element": 1}, "reason": "New message"},
            {"action": "type", "target": {"element": 1}, "text": "sam@example.com", "reason": "Adding recipient"},
            {"action": "type", "target": {"element": 3}, "text": "Lunch on Friday?", "reason": "Writing message"},
            {"action": "click", "target": {"element": 4}, "reason": "Sending", "risk": "send"},
            {"action": "done", "summary": "Sent the email to Sam", "success": True},
        ]
        router = Router(cfg, providers={"fake": FakeProvider(script=script)})
    if not (args.sim or args.dry_run):
        print("Desktop control (screen capture + input) arrives in Phase 3.\n"
              "For now:  jester run --sim \"...\"  (your model, simulated screens)  or  --dry-run  (offline).")
        return 2
    from jester_core.sim import SimDevice

    device = SimDevice("android" if args.platform == "android" else "desktop")
    ui = TerminalInteraction(args.quiet)
    agent = Agent(cfg, device, ui, router, settle_s=0)
    print(f"Jester │ {task}  ({'dry run' if args.dry_run else 'simulated screens'}, mode {args.mode or cfg.mode})")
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
    return 0 if res.success else 1


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = _load(args)
    print(f"Config: {cfg.source or '(defaults; run `jester config init` to customise)'}")
    print("Checking models (keys are never shown)…\n")

    def show(c: doctor.Check) -> None:
        lat = f" {c.latency_ms:.0f} ms" if c.latency_ms is not None else ""
        vis = " 👁" if c.vision else ""
        role = f"[{c.role}] " if c.role else ""
        print(f"  {ICONS.get(c.status, '?')} {role}{c.ref}{vis}{lat}\n      key: {c.key or '-'} │ {c.detail}")

    results = doctor.run(cfg, include_all=args.all, vision=not args.no_vision, progress=show)
    ok = [c for c in results if c.status in ("ok", "warn") and c.role == "actor"]
    print()
    if ok:
        print(f"Ready: the actor will use {ok[0].ref} first.")
        return 0
    print("No working actor model yet. Easiest free options:\n"
          "  • Gemini:  get a key at aistudio.google.com, then  jester keys set GEMINI_API_KEY\n"
          "  • Groq:    console.groq.com/keys, then  jester keys set GROQ_API_KEY\n"
          "  • Local:   install Ollama, then  ollama pull qwen3-vl:8b")
    return 1


def cmd_models(args: argparse.Namespace) -> int:
    cfg = _load(args)
    if args.refresh:
        models.refresh(cfg, [args.provider] if args.provider else None,
                       progress=lambda pid, msg: print(f"  {pid}: {msg}"))
    rows = models.listing(cfg, args.provider, args.vision, args.free)
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    for r in rows:
        price = "free" if r["free"] else (f"${r['price_in']:.2f}/${r['price_out']:.2f} per M" if r["price_in"] is not None else "price ?")
        print(f"  {'👁' if r['vision'] else '  '} {r['provider']}:{r['model']}  ({price}, coords {r['coords']}, {r['style']})")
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
        print(json.dumps({"source": cfg.source, "roles": cfg.roles, "limits": cfg.limits,
                          "observation": cfg.observation, "safety": cfg.safety, "mode": cfg.mode}, indent=1))
    return 0


# --------------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="jester", description="Jester: sees your screen and does what you ask.")
    ap.add_argument("--version", action="version", version="jester 0.1.0")
    ap.add_argument("--config", help="path to config.toml")
    ap.add_argument("-v", "--verbose", action="store_true")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="path to config.toml")
    sub = ap.add_subparsers(dest="cmd")

    run = sub.add_parser("run", help="run a task", parents=[common])
    run.add_argument("task", nargs="*")
    run.add_argument("--sim", action="store_true", help="simulated screens, real model")
    run.add_argument("--dry-run", action="store_true", help="simulated screens and a scripted fake model (offline)")
    run.add_argument("--point", dest="mode", action="store_const", const="point", help="show me, don't do it")
    run.add_argument("--android", action="store_true", help="drive an Android phone over ADB (Phase 5)")
    run.add_argument("--platform", choices=["desktop", "android"], default="desktop", help="simulated platform")
    run.add_argument("--model", action="append", help="actor model provider:model (repeat for a fallback chain)")
    run.add_argument("--planner", action="append", help="planner model provider:model")
    run.add_argument("--max-steps", type=int)
    run.add_argument("--max-cost", type=float)
    run.add_argument("-q", "--quiet", action="store_true")
    run.set_defaults(func=cmd_run, mode=None)

    doc = sub.add_parser("doctor", help="test every key and model", parents=[common])
    doc.add_argument("--all", action="store_true", help="also test providers not used by a role")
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
    idx, takes_value = None, {"--config"}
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
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
