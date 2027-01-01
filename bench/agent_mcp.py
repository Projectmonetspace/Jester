"""What an external program waits for when it gives Jester simple work over the real connection (`jester mcp-stdio`).

xvfb-run -a -s "-screen 0 1280x860x24" dbus-run-session -- python bench/agent_mcp.py --label before --out new.csv [--rounds 3] [--direct] [--mode ask|task|session]

Needs openbox, gnome-calculator, mousepad, Node with Playwright, and OPENROUTER_API_KEY for the rows that ask a model. An empty home; a page of its
own on this computer; real programs on a virtual screen. The client is a script that sends what Codex sends: a tool call, then jester_status until
it is over. Questions are answered the moment their button works; the time a question is open is "approval_s", because a person's time isn't
Jester's. "right" is checked on the screen, the disk or the page, never taken from Jester's own report. --direct uses the tools for single steps
where there are any, as a client that read the tool list would. Nothing of a client's key is saved.
"""
from __future__ import annotations

import argparse
import csv
import functools
import http.server
import json
import os
import re
import resource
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
OVER = ("done", "failed", "denied", "cancelled", "unavailable", "expired")


class Client:
    """One MCP client in a process of its own, like an agent's."""

    def __init__(self, command, env, token_name, token):
        self.p = subprocess.Popen(command, env={**env, token_name: token}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True)
        self.n, self.answers, self.room = 0, {}, threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "bench", "version": "1"})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = {t["name"] for t in self.ask("tools/list")["tools"]}

    def _send(self, doc):
        self.p.stdin.write(json.dumps(doc) + "\n")
        self.p.stdin.flush()

    def _read(self):
        for line in self.p.stdout:
            doc = json.loads(line)
            with self.room:
                self.answers[doc.get("id")] = doc
                self.room.notify_all()

    def ask(self, method, **params):
        with self.room:
            self.n += 1
            n = self.n
        self._send({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        with self.room:
            self.room.wait_for(lambda: n in self.answers or self.p.poll() is not None, 120)
            return self.answers.pop(n)["result"]

    def call(self, name, **args):
        got = self.ask("tools/call", name=name, arguments=args)
        return {"state": "refused"} if got.get("isError") else json.loads(got["content"][0]["text"])

    def work(self, name, args, out):
        """A tool, and its status until it is over, as the tool descriptions say."""
        out["first"] = got = self.call(name, **args)
        out["answered"] = time.monotonic()
        while got["state"] not in (*OVER, "refused"):
            got = self.call("jester_status", task_id=got["task_id"])
        out["got"], out["end"] = got, time.monotonic()

    def close(self):
        self.p.stdin.close()
        self.p.wait(5)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--label", required=True)
    ap.add_argument("--direct", action="store_true")
    ap.add_argument("--mode", default="ask")
    ap.add_argument("--only", default="")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from PySide6.QtWidgets import QMessageBox
    from test_extension import Browser

    from jester_core.config import load
    from jester_desktop import agent_link
    from jester_desktop.app import DesktopApp
    from jester_desktop.page import shipped_extension

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    home = Path(HOME)
    web_root, work = home / "web", Path(tempfile.mkdtemp(prefix="bench-")) / "Work"      # not in Jester's own folder, which it never opens
    web_root.mkdir()
    work.mkdir()
    (web_root / "start.html").write_text("<title>Start</title><h1>Start page</h1>")
    (web_root / "news.html").write_text("<title>News</title><h1>News page</h1>")
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(web_root)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    site = f"http://127.0.0.1:{web.server_address[1]}"
    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL)
    subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "toolkit-accessibility", "true"], check=False, stderr=subprocess.DEVNULL)
    cfg = load(None)
    cfg.log["enabled"] = False
    cfg.browser["port"] = 47963
    cfg.files["folders"] = [str(work)]
    app = DesktopApp(cfg, resident=True)
    b = Browser(shipped_extension(), home / "profile")
    asked, opened = [], {}

    def pump(until, limit=150.0):
        """Jester's own event loop, with a person who answers every question at once."""
        end = time.monotonic() + limit
        while not until() and time.monotonic() < end:
            app.qapp.processEvents()
            now = time.monotonic()
            for box in [w for w in app.qapp.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]:
                opened.setdefault(id(box), now)
                yes = box.button(QMessageBox.StandardButton.Yes) or next(iter(box.buttons()), None)
                if yes and yes.isEnabled():
                    asked.append((box.windowTitle(), now - opened.pop(id(box))))
                    yes.click()
            ui = app.session.ui
            if app.session.running and app.hud.view.model.state == "approval":
                if opened.setdefault("card", now) + 0.8 < now:
                    asked.append(("card", now - opened.pop("card")))
                    ui.answers.put(("approve", ""))
            else:
                opened.pop("card", None)
            time.sleep(0.005)
        return until()

    def windows(name):
        got = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True).stdout
        return [x for x in got.splitlines() if name.lower() in x.lower()]

    def hidden(name):
        ids = [x.split()[0] for x in windows(name)]
        return bool(ids) and all("_NET_WM_STATE_HIDDEN" in subprocess.run(["xprop", "-id", i, "_NET_WM_STATE"], capture_output=True, text=True).stdout for i in ids)

    def display():
        """What the calculator shows, read from the program itself, whichever window Jester thinks is in front."""
        from jester_desktop.a11y import Timer
        from jester_desktop.a11y.atspi import ROOT, AtspiBackend
        read, out = AtspiBackend(), []
        for a in read._children(("org.a11y.atspi.Registry", ROOT)):
            if "calculator" in read._name(a).lower():
                for w in read._children(a):
                    out += [f"{e.name} {e.value}" for e in read._walk(w, Timer(2), 500)]
        return " ".join(out)

    def close(*names):
        for n in names:
            for x in windows(n):
                subprocess.run(["wmctrl", "-i", "-c", x.split()[0]])
        subprocess.run(["pkill", "-x", "-u", str(os.getuid()), "gnome-calculato"])
        subprocess.run(["pkill", "-x", "-u", str(os.getuid()), "mousepad"])
        time.sleep(0.5)

    def notes(n):
        return lambda: (work / f"{n}.txt").exists() and (work / f"{n}.txt").read_text().strip() == "hello"

    def seen(number):
        return number in re.sub(r"[^0-9]", "", display())

    # name, words, (direct tool, its arguments), is it right
    tasks = [
        ("calculator", "Open Calculator and calculate 847 × 36.", ("jester_calculate", {"expression": "847 * 36", "show_in": "Calculator"}), lambda r: seen("30492")),
        ("arithmetic", "What is 847 × 36?", ("jester_calculate", {"expression": "847 * 36"}), lambda r: "30492" in re.sub(r"[ ,]", "", json.dumps(r))),
        ("open_app", "Open Mousepad.", ("jester_open_app", {"app": "Mousepad"}), lambda r: bool(windows("mousepad"))),
        ("minimize", "Minimize Mousepad.", ("jester_window", {"action": "minimize", "app": "Mousepad"}), lambda r: hidden("mousepad")),
        ("write_file", "Create a file called notes.txt in the Work folder with the text hello.",
         ("jester_files", {"action": "write", "path": "Work/notes.txt", "text": "hello"}), lambda r: notes("notes")()),
        ("go_to_page", f"Go to {site}/news.html in the browser.", ("jester_browser", {"action": "go_to", "url": f"{site}/news.html"}),
         lambda r: b.js("document.title") == "News"),
    ]
    only = set(filter(None, args.only.split(",")))
    rows = []

    def usage():
        a, c = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
        return a.ru_utime + a.ru_stime + c.ru_utime + c.ru_stime

    def rss():
        return int(re.search(r"VmRSS:\s+(\d+)", Path("/proc/self/status").read_text())[1]) / 1024

    def row(n, name, out, t0, cpu, right, note="", waited=None):
        got = out["got"]
        total, approval = out["end"] - t0, sum(s for _, s in asked) if waited is None else waited
        rows.append({"version": args.label, "approval_mode": args.mode, "tools": "direct" if args.direct else "task", "round": n, "task": name,
                     "state": got["state"], "right": int(bool(right)), "total_s": round(total, 2), "approval_s": round(approval, 2),
                     "work_s": round(total - approval, 2), "approvals": len(asked), "model_calls": got.get("calls", ""), "steps": got.get("steps", ""),
                     "cost_usd": "null" if got.get("cost_usd", 0) is None else got.get("cost_usd", ""), "cpu_s": round(usage() - cpu, 2), "rss_mb": round(rss()), "note": note})
        print(rows[-1], flush=True)
        if os.environ.get("SHOW"):
            r = app.session.result
            print(*(f"      {h.action} -> {h.outcome[:200]}" for h in (r.history if r else [])), sep="\n")
            print("   ", got, asked, "\n   ", display()[:600], flush=True)
            subprocess.run(["import", "-window", "root", os.environ["SHOW"]], check=False)

    try:
        pump(lambda: getattr(getattr(app, "kit", None), "browser", None) is not None and app.kit.browser.port, 20)
        b.do("pair", code=app.kit.browser.new_code(), port=app.kit.browser.port)
        b.do("goto", url=f"{site}/start.html")
        app.open_tools(agents=True)
        w = app._tools
        if args.mode != "ask":
            w.agent_link.bench_policy = args.mode
        w.agent_enable.click()
        agent = w.agent_link
        w.close()
        if args.mode != "ask":
            agent.set_policy(args.mode, minutes=30, capabilities=("calculate", "apps", "windows", "browser", "files"), apps=("Calculator", "Mousepad"))
        command = agent_link.command(agent.address)

        def client():
            box = []
            threading.Thread(target=lambda: box.append(Client(command, dict(os.environ), agent_link.SESSION_ENV, agent.token)), daemon=True).start()
            pump(lambda: box, 20)
            return box[0]

        one, two = client(), client()
        for n in range(1, args.rounds + 1):
            close("calculator", "mousepad")
            for f in work.iterdir():
                f.unlink()
            b.do("goto", url=f"{site}/start.html")
            for name, words, direct, check in tasks:
                if only and name not in only:
                    continue
                asked.clear()
                opened.clear()
                use = direct if args.direct and direct[0] in one.tools else ("jester_task", {"task": words})
                out, cpu, t0 = {}, usage(), time.monotonic()
                threading.Thread(target=one.work, args=(*use, out), daemon=True).start()
                if not pump(lambda: "end" in out):
                    one.call("jester_cancel", task_id=out["first"]["task_id"]) if "first" in out else None
                    out.setdefault("got", {"state": "timeout"})
                    out.setdefault("end", time.monotonic())
                time.sleep(0.3)
                row(n, name, out, t0, cpu, check(out["got"]), use[0])
            if not only or "two_at_once" in only:
                asked.clear()
                opened.clear()
                a, c, cpu, t0 = {}, {}, usage(), time.monotonic()
                threading.Thread(target=one.work, args=("jester_task", {"task": "Create a file called a.txt in the Work folder with the text hello."}, a), daemon=True).start()
                pump(lambda: "first" in a)
                threading.Thread(target=two.work, args=("jester_task", {"task": "Create a file called b.txt in the Work folder with the text hello."}, c), daemon=True).start()
                pump(lambda: "end" in a and "end" in c)
                row(n, "two_at_once_first", a, t0, cpu, notes("a")())
                row(n, "two_at_once_second", c, t0, cpu, notes("b")(), c["got"].get("reason", ""))
            if not only or "cancel" in only:
                asked.clear()
                opened.clear()
                (work / "c.txt").unlink(missing_ok=True)
                out, cpu, t0 = {}, usage(), time.monotonic()
                threading.Thread(target=one.work, args=("jester_task", {"task": "Write a poem of eight lines about rain in Mousepad."}, out), daemon=True).start()
                pump(lambda: "first" in out)
                pump(lambda: app.session.running, 20)
                pump(lambda: False, 1.5)
                box, t1 = [], time.monotonic()
                threading.Thread(target=lambda: box.append(one.call("jester_cancel", task_id=out["first"]["task_id"])), daemon=True).start()
                pump(lambda: not app.session.running and "end" in out and box, 30)
                row(n, "cancel", out, t1, cpu, out.get("got", {}).get("state") == "cancelled" and not app.session.running, "from the cancel to the end", 0)
        one.close()
        two.close()
    finally:
        close("calculator", "mousepad")
        shutil.rmtree(work.parent, ignore_errors=True)
        b.do("close")
        app.quit()
        web.shutdown()
        wm.terminate()
        if rows:
            new = not Path(args.out).exists()
            with open(args.out, "a", newline="", encoding="utf-8") as f:
                out = csv.DictWriter(f, list(rows[0]))
                if new:
                    out.writeheader()
                out.writerows(rows)
    return 0


if __name__ == "__main__":
    code = main()
    shutil.rmtree(HOME, ignore_errors=True)
    os._exit(code)
