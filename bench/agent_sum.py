"""The task people try first, from an agent with a model of its own: OpenCode is told to have Jester open Calculator and work out 847 × 36.

xvfb-run -a -s "-screen 0 1280x860x24" dbus-run-session -- python bench/agent_sum.py --label 0.13 --out new.csv [--mode ask|task|session]
(about 20 s a round, a fraction of a cent)

Needs opencode, openbox, gnome-calculator and OPENROUTER_API_KEY; empty homes. Times apart: client_s is OpenCode's own start, its model and its
waiting; until_first_call_s and after_last_answer_s are the parts of it
before and after all work with Jester. jester_s is from each of its calls to Jester's answer, without the time a question was open (approval_s: a person's time). Questions are
answered here the moment their button works. right: Calculator itself shows 30,492, and the agent's answer has it too. Nothing of a key is saved.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="jester-agent-")
os.environ["JESTER_HOME"] = HOME
MODEL = "deepseek/deepseek-v4.1-flash-1214"
ASK = "Use the jester tools to open Calculator on this computer and calculate 847 × 36 there. Then answer with one line: the result."
OVER = ("done", "failed", "denied", "cancelled", "unavailable", "expired")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--label", required=True)
    ap.add_argument("--mode", default="ask")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QMessageBox

    from jester_core.config import load
    from jester_desktop.agent_link import DesktopSession, snippet
    from jester_desktop.app import DesktopApp
    from jester_desktop.runner import QtInteraction

    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL)
    subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "toolkit-accessibility", "true"], check=False, stderr=subprocess.DEVNULL)
    cfg = load(None)
    cfg.log["enabled"] = False
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        cfg.browser["port"] = free.getsockname()[1]
    app = DesktopApp(cfg, resident=True)
    rows, used, asked, answers, at, real = [], [], [], [], [], DesktopSession.call

    def call(session, name, given):
        used.append(name)
        at.append(time.monotonic())
        got = real(session, name, given)
        answers.append(got)
        at.append(time.monotonic())
        return got

    DesktopSession.call = call
    QtInteraction.approve = lambda self, prompt, *a, **k: (asked.append((prompt, 0.0)), True)[1]

    def shown():
        from jester_desktop.a11y import Timer
        from jester_desktop.a11y.atspi import ROOT, AtspiBackend
        read, out = AtspiBackend(), []
        for a in read._children(("org.a11y.atspi.Registry", ROOT)):
            if "calculator" in read._name(a).lower():
                for w in read._children(a):
                    out += [f"{e.name} {e.value}" for e in read._walk(w, Timer(2), 500)]
        return re.sub(r"[^0-9]", "", " ".join(out))

    try:
        for _ in range(40):
            app.qapp.processEvents()
            time.sleep(0.02)
        app.open_tools(agents=True)
        w = app._tools
        w.agent_enable.click()
        agent = w.agent_link
        w.close()
        for n in range(args.rounds):
            if args.mode != "ask":
                agent.set_policy(args.mode, 30, ("calculate", "apps"), ("Calculator",))
            used.clear(), asked.clear(), answers.clear(), at.clear()
            home = Path(HOME) / "client"            # the same for all rounds: only the first one is OpenCode's first start ever
            (home / ".config" / "opencode").mkdir(parents=True, exist_ok=True)
            settings = json.loads(snippet("OpenCode", agent.address, agent.token))
            settings["provider"] = {"openrouter": {"models": {MODEL: {}}}}
            (home / ".config" / "opencode" / "opencode.json").write_text(json.dumps(settings))
            (home / "empty").mkdir(exist_ok=True)
            env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "OPENCODE_DISABLE_AUTOUPDATE": "1", "NO_COLOR": "1", "PWD": str(home / "empty")}
            out = open(home / "out", "w+")      # a full pipe would stop it
            t0 = time.monotonic()
            p = subprocess.Popen([shutil.which("opencode"), "run", "--format", "json", "-m", "openrouter/" + MODEL, ASK], env=env, cwd=home / "empty",
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, text=True)
            opened, approval, busy, last = None, 0.0, 0.0, t0
            while p.poll() is None and time.monotonic() - t0 < 150:
                app.qapp.processEvents()
                app.qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                now, box = time.monotonic(), agent.box
                open_work = (any(t.state not in OVER for s in agent.sessions for t in s.tickets.values()) if hasattr(agent, "line")
                             else agent.session is not None and agent.session.state in ("pending", "running", "review"))      # 0.12: one at a time
                if box is not None and box.isVisible():
                    opened = opened or now
                    approval += now - last
                    yes = box.button(QMessageBox.StandardButton.Yes)
                    if yes and yes.isEnabled():
                        asked.append((box.windowTitle(), now - opened))
                        opened = None
                        yes.click()
                elif open_work:
                    busy += now - last
                last = now
                time.sleep(0.01)
            if p.poll() is None:
                p.kill()
            total = time.monotonic() - t0
            p.wait()
            out.seek(0)
            said, cost, turns = "", 0.0, 0
            for line in out.read().splitlines():
                try:
                    doc = json.loads(line)
                except ValueError:
                    continue
                part = doc.get("part", {})
                if doc.get("type") == "text":
                    said += part.get("text", "")
                if doc.get("type") == "step_finish":
                    turns, cost = turns + 1, cost + float(part.get("cost") or 0)
            out.close()
            end = [a for a in answers if isinstance(a, dict) and a.get("state") in OVER and "calls" in a]
            calls = {a.get("task_id"): a for a in end}.values()
            on_screen, told = "30492" in shown(), "30492" in re.sub(r"[ ,.\u202f]", "", said)
            rows.append({"version": args.label, "approval_mode": args.mode, "round": n + 1, "client": "OpenCode", "total_s": round(total, 1),
                         "approval_s": round(approval, 1), "jester_s": round(busy, 1), "client_s": round(total - approval - busy, 1),
                         "until_first_call_s": round(at[0] - t0, 1) if at else "", "after_last_answer_s": round(t0 + total - at[-1], 1) if at else "", "approvals": len(asked),
                         "jester_calls": " ".join(used), "jester_model_calls": sum(a["calls"] for a in calls),
                         "jester_cost_usd": "null" if any(a.get("cost_usd", 0) is None for a in calls) else round(sum(a.get("cost_usd", 0) for a in calls), 6),
                         "client_model_calls": turns, "client_cost_usd": round(cost, 6) or "unknown", "states": " ".join(a["state"] for a in calls),
                         "on_screen": int(on_screen), "right": int(on_screen and told)})
            print(rows[-1], flush=True)
            if os.environ.get("SHOW"):
                print(said[-400:], [q for q, _ in asked], flush=True)
            mine = f"DISPLAY={os.environ['DISPLAY']}".encode()
            for f in Path("/proc").glob("[0-9]*"):
                try:
                    if (f / "comm").read_text().strip() == "gnome-calculato" and mine in (f / "environ").read_bytes().split(b"\0"):
                        os.kill(int(f.name), 15)
                except OSError:
                    continue
            time.sleep(0.5)
    finally:
        app.quit()
        wm.terminate()
        if rows:
            new = not Path(args.out).exists()
            with open(args.out, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, list(rows[0]))
                if new:
                    w.writeheader()
                w.writerows(rows)
    return 0


if __name__ == "__main__":
    code = main()
    shutil.rmtree(HOME, ignore_errors=True)
    os._exit(code)
