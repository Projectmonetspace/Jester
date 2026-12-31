"""An external agent's own model gives Jester a task: OpenCode with a real model, Jester with a real model, a real page in Chromium.

xvfb-run -a -s "-screen 0 1280x860x24" python bench/agent_task.py --out new.csv        (about a minute a round, well under a cent)

Needs opencode, openbox, Node with Playwright and OPENROUTER_API_KEY; empty homes, a page of its own on this computer. The questions Jester
asks at the computer are answered by this script: the task yes, saving the entry yes, anything else no. The client's output can hold the
session's address, so it is never saved. Says what the page really got, not what the agents say. answered_s: from the client's request to Jester's answer; "seconds" also holds
the client's own start, its model, and any time it takes to go on after the answer.
"""
from __future__ import annotations

import argparse
import csv
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="jester-agent-")
os.environ["JESTER_HOME"] = HOME
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop" / "tests"))
MODEL = "deepseek/deepseek-v4.1-flash-1214"
ASK = ("Use the jester tools: ask Jester to fill in the guest book on the page that is open on the screen with the name Ada and the city Pune "
       "and to save it. Wait until Jester has finished, checking its status. Then answer with one line: what Jester reported.")
PAGE = """<!doctype html><title>Guest book</title><h1>Guest book</h1><form onsubmit="event.preventDefault();(window.saved ||= []).push(n.value + ', ' + c.value);o.textContent='Saved for ' + n.value">
<p><label>Name <input id=n></label><p><label>City <select id=c><option>Berlin<option>Pune<option>Lyon</select></label><p><button>Save entry</button></form><p id=o></p>"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from PySide6.QtWidgets import QMessageBox
    from test_extension import Browser

    from jester_core.config import load
    from jester_desktop.agent_link import DesktopSession, snippet
    from jester_desktop.app import DesktopApp
    from jester_desktop.page import shipped_extension
    from jester_desktop.runner import QtInteraction

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    web_root = Path(HOME) / "web"
    web_root.mkdir()
    (web_root / "book.html").write_text(PAGE)
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(web_root)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL)
    cfg = load(None)
    cfg.log["enabled"] = False
    cfg.browser["port"] = 47961
    app = DesktopApp(cfg, resident=True)
    b = Browser(shipped_extension(), Path(HOME) / "profile")
    rows, calls, real = [], [], DesktopSession.rpc

    def rpc(session, msg):
        if msg.get("method") == "tools/call":
            calls.append(msg["params"]["name"])
            marks.append((time.monotonic(), msg["params"]["name"]))
            if os.environ.get("SHOW"):
                print("   ", round(time.monotonic(), 1), msg["params"]["name"], session.state, flush=True)
        return real(session, msg)

    asked: list[str] = []
    marks: list[tuple[float, str]] = []
    DesktopSession.rpc = rpc
    QtInteraction.approve = lambda self, prompt, *a, **k: (asked.append(prompt), marks.append((time.monotonic(), "yes: " + prompt)), "Save" in prompt)[2]
    try:
        link = app.kit.browser if getattr(app, "kit", None) else None
        for _ in range(100):
            app.qapp.processEvents()
            link = link or getattr(getattr(app, "kit", None), "browser", None)
            if link is not None and link.port:
                break
            time.sleep(0.05)
        print("extension:", b.do("pair", code=link.new_code(), port=link.port))
        b.do("goto", url=f"http://127.0.0.1:{web.server_address[1]}/book.html")
        app.open_tools(agents=True)
        w = app._tools
        w.agent_enable.click()
        agent = w.agent_link
        w.close()
        for n in range(args.rounds):
            calls.clear()
            b.do("goto", url=f"http://127.0.0.1:{web.server_address[1]}/book.html")      # a fresh page: an entry still shown there would change the task
            assert b.js("window.saved || []") == [] and b.js("o.textContent") == ""
            home = Path(HOME) / f"client{n}"
            (home / ".config" / "opencode").mkdir(parents=True)
            settings = json.loads(snippet("OpenCode", agent.address, agent.token))
            settings["provider"] = {"openrouter": {"models": {MODEL: {}}}}
            (home / ".config" / "opencode" / "opencode.json").write_text(json.dumps(settings))
            (home / "empty").mkdir()
            env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "OPENCODE_DISABLE_AUTOUPDATE": "1", "NO_COLOR": "1", "PWD": str(home / "empty")}
            t0 = time.monotonic()
            p = subprocess.Popen([shutil.which("opencode"), "run", "-m", "openrouter/" + MODEL, ASK], env=env, cwd=home / "empty",
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            asked.clear()
            marks.clear()
            while p.poll() is None and time.monotonic() - t0 < 150:
                app.qapp.processEvents()
                box = agent.box
                if box and box.button(QMessageBox.StandardButton.Yes) and box.button(QMessageBox.StandardButton.Yes).isEnabled():
                    asked.append(box.windowTitle())
                    marks.append((time.monotonic(), "yes: " + box.windowTitle()))
                    box.button(QMessageBox.StandardButton.Yes).click()
                time.sleep(0.02)
            if p.poll() is None:
                p.kill()
            out, err = p.communicate()
            got = b.js("window.saved")
            rows.append({"round": n + 1, "client": "OpenCode", "seconds": round(time.monotonic() - t0, 1), "exit_code": p.returncode,
                         "answered_s": round(max(at for at, what in marks if what == "jester_status") - marks[0][0], 1) if len(calls) > 1 else "",
                         "jester_calls": " ".join(calls), "asked_here": "; ".join(asked), "page_got": "; ".join(got), "right": int(got == ["Ada, Pune"])})
            print(rows[-1])
            if os.environ.get("SHOW"):
                print(*(f"{at - t0:6.1f} {what}" for at, what in marks), sep="\n")
                hide = agent.token
                print(out.replace(hide, "***")[-900:], err.replace(hide, "***")[-1500:])
    finally:
        b.do("close")
        app.quit()
        web.shutdown()
        wm.terminate()
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return 0


if __name__ == "__main__":
    code = main()
    shutil.rmtree(HOME, ignore_errors=True)
    os._exit(code)
