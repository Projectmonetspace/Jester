"""Record the real Claude Code doing a task through the real Jester, on a desktop of its own. Nothing is cut, sped up or played.

xvfb-run -a -s "-screen 0 1600x900x24" dbus-run-session -- python bench/record_agent.py --out rec --model <id at OpenRouter> --task "…" [--seconds 600]

Needs Linux, claude, ffmpeg, openbox, tint2, xterm, xdotool, LibreOffice, Chromium, and OPENROUTER_API_KEY for Claude Code's model. Jester itself asks no model:
Claude Code has Direct Control, sees the window in front, and has full access, all given before the recording starts. It has none of its own tools, so
everything you see done goes through Jester. Home, settings and browser profile are new and empty. Written down: the video, what each call was and how
long it took, the costs. Look through the video before you show it to anybody. Not as root: programs put a warning on the screen then.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HOME = Path("/tmp/demo")
RC = """<?xml version="1.0"?><openbox_config xmlns="http://openbox.org/3.4/rc"><theme><name>Clearlooks</name><titleLayout>NLIMC</titleLayout></theme>
<desktops><number>1</number><popupTime>0</popupTime></desktops><margins><bottom>44</bottom></margins>
<applications><application class="*" type="normal"><position force="yes"><x>12</x><y>12</y></position><size><width>1040</width><height>800</height></size></application>
<application class="*alculator*"><position force="yes"><x>560</x><y>170</y></position><size><width>380</width><height>520</height></size></application>
<application class="XTerm"><position force="yes"><x>1076</x><y>12</y></position></application></applications></openbox_config>"""
TINT = """panel_items = LC
panel_size = 100% 44
panel_position = bottom center horizontal
background_color = #14171c 100
border_width = 0
panel_background_id = 1
launcher_icon_theme = Papirus-Dark
launcher_icon_size = 30
launcher_padding = 10 4 10
taskbar_mode = single_desktop
task_text = 1
task_icon = 1
task_maximum_size = 220 40
task_font = Inter 10
task_font_color = #d8dce4 100
time1_format = %H:%M
time1_font = Inter 11
clock_font_color = #d8dce4 100
clock_padding = 14 0
"""
APPS = {"chromium": ("Chromium", "{home}/bin/google-chrome %U",
                     "chromium", "x-scheme-handler/http;x-scheme-handler/https;text/html;")}


def desk() -> None:
    """A new home with what a person's desktop has: a browser, a panel, a Documents folder."""
    shutil.rmtree(HOME, ignore_errors=True)
    apps, conf = HOME / ".local/share/applications", HOME / ".config"
    for p in (apps, conf / "openbox", conf / "tint2", conf / "libreoffice/4/user", conf / "gtk-3.0", HOME / "Documents"):
        p.mkdir(parents=True)
    for key, (name, line, icon, kinds) in APPS.items():
        (apps / f"{key}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={line.format(home=HOME)}\nIcon={icon}\nMimeType={kinds}\nStartupWMClass=Chromium\n")
    (conf / "mimeapps.list").write_text("[Default Applications]\n" + "".join(f"{k}=chromium.desktop\n" for k in APPS["chromium"][3].strip(";").split(";")))
    (conf / "openbox/rc.xml").write_text(RC)
    starts = [f"launcher_item_app = {p}\n" for p in (apps / "chromium.desktop", *map(Path, ("/usr/share/applications/libreoffice-calc.desktop", "/usr/share/applications/libreoffice-writer.desktop",
              "/usr/share/applications/org.xfce.mousepad.desktop", "/usr/share/applications/org.gnome.Calculator.desktop"))) if p.exists()]
    (conf / "tint2/tint2rc").write_text("rounded = 0\nborder_width = 0\nbackground_color = #14171c 100\n\n" + "\n".join(x for x in TINT.splitlines() if not x.startswith(("background_color", "border_width"))) + "\n" + "".join(starts))
    (conf / "gtk-3.0/settings.ini").write_text("[Settings]\ngtk-icon-theme-name=Papirus\ngtk-font-name=Inter 10\n")
    item = '<item oor:path="/org.openoffice.{}"><prop oor:name="{}" oor:op="fuse"><value>{}</value></prop></item>'
    (conf / "libreoffice/4/user/registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema">'
        + item.format("Office.Common/Misc", "ShowTipOfTheDay", "false") + item.format("Office.Common/Misc", "FirstRun", "false") + item.format("Setup/Product", "ooSetupLastVersion", "24.2")
        + item.format("Setup/Product", "WhatsNew", "false")     # its window beside the terminal, as you would have put it
        + "".join(item.format(f"Setup/Office/Factories/org.openoffice.Setup:Factory['com.sun.star.{k}']", "ooSetupFactoryWindowAttributes", "12,34,1040,778;1;,,,;")
                  for k in ("sheet.SpreadsheetDocument", "text.TextDocument")) + "</oor:items>")
    if (own := Path.home() / ".pki").is_dir():
        shutil.copytree(own, HOME / ".pki", dirs_exist_ok=True)     # which certificates this machine trusts; no keys of anybody
    (HOME / "bin").mkdir()
    (HOME / "bin/google-chrome").write_text(f"#!/bin/sh\nexec {shutil.which('google-chrome')} --user-data-dir={HOME}/.chromium --no-first-run --no-default-browser-check --test-type "
                                            '--disable-infobars --force-renderer-accessibility --password-store=basic "$@"\n')
    (HOME / "bin/google-chrome").chmod(0o755)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--seconds", type=int, default=600)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    key, size = os.environ.pop("OPENROUTER_API_KEY"), "1600x900"
    desk()
    os.chdir(HOME)                  # what is opened here starts in this home
    os.environ |= {"PATH": f"{HOME}/bin:{os.environ['PATH']}", "HOME": str(HOME), "JESTER_HOME": str(HOME / ".jester"), "XDG_CONFIG_HOME": str(HOME / ".config"), "XDG_DATA_HOME": str(HOME / ".local/share"), "SAL_USE_VCLPLUGIN": "gtk3",
                   "GTK_MODULES": "gail:atk-bridge", "LANG": "C.UTF-8", "XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "XFCE"}
    os.environ.pop("QT_QPA_PLATFORM", None)
    subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "toolkit-accessibility", "true"])
    back = [subprocess.Popen(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for c in (["openbox"], ["tint2"])]
    from PIL import Image
    wall = Image.new("RGB", (2, 3))
    wall.putdata([(38, 46, 66), (58, 52, 84), (30, 40, 58), (44, 48, 76), (20, 26, 38), (28, 34, 52)])
    wall.resize((1600, 900), Image.Resampling.BICUBIC).save(HOME / ".wall.png")
    subprocess.run(["feh", "--no-fehbg", "--bg-fill", str(HOME / ".wall.png")])
    subprocess.run(["xsetroot", "-cursor_name", "left_ptr"])
    from jester_core.config import load
    from jester_desktop import agent_home, agent_work
    from jester_desktop.app import DesktopApp
    from PySide6.QtCore import QTimer
    cfg = load(None)
    cfg.log["enabled"] = False
    cfg.voice["asked"] = True
    app = DesktopApp(cfg, resident=True)
    link = app.agents()
    p = link.connect_program("claude-code")
    link.choose(p, run="direct", share="demand", whole=False)
    link.give(p)
    link.set_policy(p, "full", 60, tuple(agent_work.CAPABILITIES))
    exe, *rest = agent_home.command("claude-code")
    (HOME / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark", "projects": {str(HOME): {"hasTrustDialogAccepted": True}},
                                                   "mcpServers": {"jester": {"type": "stdio", "command": exe, "args": rest}}}))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "GH_", "GITHUB")) and "TOKEN" not in k and "KEY" not in k}
    env |= {"ANTHROPIC_BASE_URL": "https://openrouter.ai/api", "ANTHROPIC_AUTH_TOKEN": key, "ANTHROPIC_MODEL": args.model, "ANTHROPIC_SMALL_FAST_MODEL": args.model,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "IS_SANDBOX": "1", "TERM": "xterm-256color", "COLORTERM": "truecolor"}
    term = subprocess.Popen(["xterm", "-T", "Claude Code", "-class", "XTerm", "-fa", "DejaVu Sans Mono", "-fs", "10", "-bg", "#0f1115", "-fg", "#e6e8ec", "-geometry", "63x45", "-b", "8", "+sb", "-e",
                             "claude", "--tools", "", "--allowedTools", "mcp__jester", "--effort", "medium", "--permission-mode", "default"], env=env, cwd=HOME)
    began, state = [time.monotonic()], {"film": None, "typed": 0.0, "end": 0.0}

    def lines() -> list[dict]:
        got = []
        for f in (HOME / ".claude/projects").rglob("*.jsonl"):
            for x in f.read_text(encoding="utf-8").splitlines():
                try:
                    got.append(json.loads(x))
                except ValueError:
                    pass                # it is being written
        return got

    def over() -> bool:
        said = [x for x in lines() if x.get("type") in ("assistant", "user") and not x.get("isMeta")]
        return bool(said) and said[-1]["type"] == "assistant" and said[-1]["message"].get("stop_reason") == "end_turn"

    def tick() -> None:
        t = time.monotonic() - began[0]
        if state["film"] is None:
            if t > 7:
                state["film"] = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-framerate", "20", "-video_size", size, "-i", os.environ["DISPLAY"], "-c:v", "libx264", "-preset",
                                                  "ultrafast", "-crf", "16", str(out / "raw.mkv")], stdin=subprocess.PIPE)
                began[0] = time.monotonic()
        elif not state["typed"]:
            if t > 2:
                state["typed"] = time.monotonic()
                subprocess.Popen(f"xdotool type --delay 22 -- {json.dumps(args.task)} && sleep 1 && xdotool key Return", shell=True)
        elif not state["end"]:
            if term.poll() is not None or t > args.seconds or (time.monotonic() - state["typed"] > 15 and over()):
                state["end"] = time.monotonic()
                print("ended after", round(state["end"] - state["typed"]), "s", flush=True)
        elif time.monotonic() - state["end"] > 6:
            timer.stop()
            state["film"].send_signal(signal.SIGINT)
            state["film"].wait(20)
            finish()
    timer = QTimer(interval=500)
    timer.timeout.connect(lambda: tick())
    timer.start()

    def finish() -> None:
        calls, rows, said, spent = {}, [], [], {"input": 0, "cached": 0, "output": 0}
        seen = set()
        for x in lines():
            m = x.get("message") or {}
            if x.get("type") == "assistant" and m.get("id") not in seen:
                u = m.get("usage") or {}
                seen.add(m.get("id"))
                spent = {"input": spent["input"] + u.get("input_tokens", 0) + (u.get("cache_creation_input_tokens") or 0), "cached": spent["cached"] + (u.get("cache_read_input_tokens") or 0),
                         "output": spent["output"] + u.get("output_tokens", 0)}
            for c in m.get("content") if isinstance(m.get("content"), list) else ():
                if c.get("type") == "tool_use":
                    calls[c["id"]] = (c["name"].removeprefix("mcp__jester__"), c["input"], x.get("timestamp", ""))
                elif c.get("type") == "text" and x["type"] == "assistant":
                    said.append(c["text"])
                elif c.get("type") == "tool_result" and c["tool_use_id"] in calls:
                    text = " ".join(y.get("text", "") for y in c["content"] if isinstance(y, dict)) if isinstance(c["content"], list) else str(c["content"])
                    state_ = re.search(r'"state": ?"(\w+)"', text)
                    name, given, at = calls[c["tool_use_id"]]
                    rows.append({"tool": name, "at": at[11:19], "done": x.get("timestamp", "")[11:19], "state": state_.group(1) if state_ else "", "given": given, "answer": text[:600]})
        (out / "calls.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
        (out / "said.txt").write_text("\n---\n".join(said))
        files = {str(f.relative_to(HOME)): f.stat().st_size for f in (HOME / "Documents").rglob("*") if f.is_file()}
        shutil.copytree(HOME / "Documents", out / "Documents", dirs_exist_ok=True)
        print(json.dumps({"calls": len(rows), "model_turns": len(seen), "tokens": spent, "documents": files, "jester_asked": dict(link.asked)}), flush=True)
        for q in (term, *back):
            q.kill()
        for p_ in Path("/proc").glob("[0-9]*"):             # what was opened in this home, and nothing else
            try:
                if f"HOME={HOME}".encode() in (p_ / "environ").read_bytes().split(b"\0") and int(p_.name) != os.getpid():
                    os.kill(int(p_.name), signal.SIGKILL)
            except OSError:
                pass
        os._exit(0)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
