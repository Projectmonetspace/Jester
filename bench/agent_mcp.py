"""What an external program waits for when it gives Jester simple work over the real connection (`jester mcp-stdio`).

xvfb-run -a -s "-screen 0 1280x860x24" dbus-run-session -- python bench/agent_mcp.py --label before --out new.csv [--rounds 3] [--direct] [--mode ask|auto|full]

Needs openbox, gnome-calculator, mousepad, Node with Playwright, and OPENROUTER_API_KEY for the rows that ask a model. An empty home; a page of its
own on this computer; real programs on a virtual screen. The client is a script that sends what Codex sends: a tool call, then jester_status until
it is over. Questions are answered the moment their button works; the time a question is open is "approval_s", because a person's time isn't
Jester's. "right" is checked on the screen, the disk or the page, never taken from Jester's own report. --direct uses the tools for single steps
where there are any, as a client that read the tool list would. Nothing of a client's key is saved.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import functools
import http.server
import json
import os
import re
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="jester-agent-")
os.environ["JESTER_HOME"] = HOME
os.environ["XDG_DATA_HOME"], os.environ["XDG_CONFIG_HOME"] = f"{HOME}/data", f"{HOME}/config"       # an editor's leftovers of one run never ask questions in the next
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop" / "tests"))
CAPS, PROGRAMS = ("calculate", "apps", "windows", "control", "browser", "files"), ("Calculator", "Mousepad", "browser")
OVER = ("done", "failed", "denied", "cancelled", "unavailable", "expired")


class Client:
    """One MCP client in a process of its own, like an agent's."""

    def __init__(self, command, name):
        self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True)
        self.n, self.answers, self.room = 0, {}, threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": name, "version": "1"})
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
        self.p.wait()
        with self.room:                     # it is gone: nobody waits for an answer any more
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
    ap.add_argument("--steps", action="store_true", help="only the single steps that are new: type, hotkey, click (needs --direct)")
    ap.add_argument("--mode", default="ask")
    ap.add_argument("--only", default="")
    ap.add_argument("--web", action="store_true", help="a program that builds a web page tries it, finds the error its console reports, mends the file and tries again")
    ap.add_argument("--idle", action="store_true", help="no tasks: what Jester uses while two programs are connected and nothing is asked")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from PySide6.QtCore import QEvent, QEventLoop, QTimer
    from PySide6.QtWidgets import QMessageBox
    from test_extension import Browser

    from jester_core.config import load
    from jester_desktop import agent_home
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
    (web_root / "press.html").write_text("<title>Press</title><button onclick='document.title=\"Pressed\"'>Press here</button>")
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(web_root)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    site = f"http://127.0.0.1:{web.server_address[1]}"
    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL)
    subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "toolkit-accessibility", "true"], check=False, stderr=subprocess.DEVNULL)
    cfg = load(None)
    cfg.log["enabled"] = False
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        cfg.browser["port"] = free.getsockname()[1]
    cfg.files["folders"] = [str(work)]
    app = DesktopApp(cfg, resident=True)
    b = Browser(shipped_extension(), work.parent / "profile")       # Chromium puts this path into the name of its windows, and Jester never shows its own
    asked, opened, person = [], {}, {"here": True}

    def pump(until, limit=150.0):
        """Jester's own event loop, with a person who answers every question at once."""
        end = time.monotonic() + limit
        while not until() and time.monotonic() < end:
            app.qapp.processEvents()
            app.qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)         # processEvents alone keeps what the real app lets go of
            now = time.monotonic()
            for box in [w for w in app.qapp.topLevelWidgets() if person["here"] and isinstance(w, QMessageBox) and w.isVisible()]:
                opened.setdefault(id(box), now)
                yes = box.button(QMessageBox.StandardButton.Yes) or next(iter(box.buttons()), None)
                if yes and yes.isEnabled():
                    asked.append((box.windowTitle(), opened.pop(id(box)), now))
                    if os.environ.get("SHOW"):
                        print("    question:", " ".join(box.text().split())[:400], flush=True)
                    yes.click()
            ui = app.session.ui
            if app.session.running and app.hud.view.model.state == "approval":
                if opened.setdefault("card", now) + 0.8 < now:
                    asked.append(("card", opened.pop("card"), now))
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

    def display(name="calculator"):
        """What this program shows, read from the program itself, whichever window Jester thinks is in front."""
        from jester_desktop.a11y import Timer
        from jester_desktop.a11y.atspi import ROOT, AtspiBackend
        read, out = AtspiBackend(), []
        for a in read._children(("org.a11y.atspi.Registry", ROOT)):
            if name in read._name(a).lower():
                for w in read._children(a):
                    out += [f"{e.name} {e.value}" for e in read._walk(w, Timer(2), 500)]
        return " ".join(out)

    def close(*names):
        for n in names:
            for x in windows(n):
                subprocess.run(["wmctrl", "-i", "-c", x.split()[0]])
        mine = f"DISPLAY={os.environ['DISPLAY']}".encode()               # another run on another screen keeps its own
        for p in Path("/proc").glob("[0-9]*"):
            try:
                if (p / "comm").read_text().strip() in ("gnome-calculato", "mousepad") and mine in (p / "environ").read_bytes().split(b"\0"):
                    os.kill(int(p.name), 15)
            except OSError:
                continue
        time.sleep(0.5)
        shutil.rmtree(f"{HOME}/data/Mousepad", ignore_errors=True)
        subprocess.run(["gsettings", "reset-recursively", "org.xfce.mousepad"], check=False, stderr=subprocess.DEVNULL)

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
         lambda r: "News" in b.do("titles")),
    ]
    typed = f"hello from a program {os.getpid()}"
    # Single steps that had no tool before: measured beside the others, never compared with an earlier version.
    steps = [
        ("type_text", "", ("jester_type", {"app": "Mousepad", "text": typed}), lambda r: typed in display("mousepad")),
        ("hotkey", "", ("jester_hotkey", {"app": "Mousepad", "keys": ["ctrl", "n"]}), lambda r: bool(windows("Untitled 2"))),
        ("click", "", ("jester_click", {"app": "browser", "control": "Press here"}), lambda r: "Pressed" in b.do("titles")),
    ]
    if args.steps:
        tasks = [next(t for t in tasks if t[0] == "open_app"), *steps[:2], ("open_page", "", ("jester_browser", {"action": "go_to", "url": f"{site}/press.html"}), lambda r: "Press" in b.do("titles")), steps[2]]
    only = set(filter(None, args.only.split(",")))
    rows = []

    def usage():
        a, c = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
        return a.ru_utime + a.ru_stime + c.ru_utime + c.ru_stime

    def rss():
        """(now, the most since the last call), in MB. For Jester itself, not for the programs it works with."""
        said = Path("/proc/self/status").read_text()
        Path("/proc/self/clear_refs").write_text("5")
        return [int(re.search(rf"{k}:\s+(\d+)", said)[1]) / 1024 for k in ("VmRSS", "VmHWM")]

    def row(n, name, out, t0, cpu, right, note="", waited=None):
        got = out["got"]
        mine = [(k, max(a, t0), min(z, out["end"])) for k, a, z in asked if a < out["end"] and z > t0] if waited is None else []
        total, approval = out["end"] - t0, sum(z - a for _, a, z in mine)
        kinds = [("card" if k == "card" else "share" if "hare this" in k else "task") for k, *_ in mine]
        (now, most) = rss()
        rows.append({"version": args.label, "approval_mode": args.mode, "tools": "direct" if args.direct else "task", "round": n, "task": name,
                     "state": got["state"], "right": int(bool(right)), "total_s": round(total, 2), "approval_s": round(approval, 2),
                     "work_s": round(total - approval, 2), "approvals": len(mine), "model_calls": got.get("calls", ""), "steps": got.get("steps", ""),
                     "cost_usd": "null" if got.get("cost_usd", 0) is None else got.get("cost_usd", ""), "cpu_s": round(usage() - cpu, 2), "rss_mb": round(now),
                     "peak_mb": round(most), "calls_without_a_price": got.get("calls_without_a_price", ""), "asked_to_do": kinds.count("task"),
                     "asked_to_share": kinds.count("share"), "asked_by_card": kinds.count("card"), "note": note})
        print(rows[-1], flush=True)
        if os.environ.get("SHOW"):
            r = app.session.result
            print(*(f"      {h.action} -> {h.outcome[:200]}" for h in (r.history if r else [])), sep="\n")
            print("   ", got, asked, windows("mousepad"), b.do("titles"), "\n   ", display()[:600], flush=True)
            subprocess.run(["import", "-window", "root", os.environ["SHOW"]], check=False)

    def web_page(one, p):
        """What a coding agent does with the page it has just written. The program's part (which step next, the repair) is a script; everything else is real."""
        agent.choose(p, run="direct", share="after", console=True)
        agent.set_policy(p, "full", 30, CAPS, ())                # as the button does where you name no programs
        page = web_root / "shop.html"
        text = "<title>Shop</title><label>Name <input id=n></label><button onclick='add()'>Add to list</button><ul id=l></ul><script>function add(){{const i=document.createElement('li');i.textContent={}.value;document.getElementById('l').append(i)}}</script>"
        page.write_text(text.format("document.getElementById('name')"))             # the bug: there is no such id

        def ask(step, tool, **given):
            box, t0, had = [], time.monotonic(), len(asked)

            def work():
                got = one.ask("tools/call", name=tool, arguments=given)
                said = json.loads(next(c["text"] for c in got["content"] if c["type"] == "text")) if not got.get("isError") else {"state": "refused", "why": got["content"][0]["text"]}
                while said.get("state") in ("queued", "running", "waiting", "asking"):
                    got = one.ask("tools/call", name="jester_status", arguments={"task_id": said["task_id"]})
                    said = json.loads(next(c["text"] for c in got["content"] if c["type"] == "text"))
                box.append((said, sum(len(c.get("data", "")) for c in got["content"] if c["type"] == "image")))
            threading.Thread(target=work, daemon=True).start()
            pump(lambda: box, 60)
            said, picture = box[0]
            if os.environ.get("SHOW"):
                print("   ", json.dumps(said, ensure_ascii=False)[:900], flush=True)
            rows.append({"version": args.label, "step": step, "tool": tool, "state": said.get("state", ""), "seconds": round(time.monotonic() - t0, 2), "questions": len(asked) - had,
                         "text_bytes": len(json.dumps(said)), "picture_bytes": picture * 3 // 4, "model_calls": said.get("calls", 0), "right": ""})
            return said

        def right(ok):
            rows[-1]["right"] = int(bool(ok))
            print(rows[-1], flush=True)

        def number(said, role, name):
            return next(int(re.match(r"\[(\d+)\]", c)[1]) for c in said["controls"] if role in c and name in c)
        got = ask("opens its page", "jester_browser", action="go_to", url=f"{site}/shop.html")
        right("Shop" in b.do("titles"))
        got = ask("listens for errors", "jester_page", what="errors")
        right("404" not in json.dumps(got) and got.get("state") != "refused")
        got = ask("sees the page", "jester_observe", detail="elements")
        right(any("Add to list" in c for c in got.get("controls", ())))
        got = ask("fills in and presses", "jester_act", steps=[{"do": "click", "element": number(got, "field", "Name")}, {"do": "type", "text": "Milk"}, {"do": "click", "element": number(got, "button", "Add to list")}], observe="elements")
        right(not any("Milk" in c and "field" not in c for c in got.get("controls", ())))                # nothing was added: that is the bug
        got = ask("reads the console", "jester_page", what="errors")
        right("null" in json.dumps(got) or "undefined" in json.dumps(got))
        page.write_text(text.format("document.getElementById('n')"))                # the program mends its own file
        got = ask("loads it again", "jester_browser", action="reload")
        right(got.get("state") == "done")
        got = ask("sees the page again", "jester_observe", detail="elements")
        right(any("Add to list" in c for c in got.get("controls", ())))
        got = ask("tries again", "jester_act", steps=[{"do": "click", "element": number(got, "field", "Name")}, {"do": "type", "text": "Milk"}, {"do": "click", "element": number(got, "button", "Add to list")}], observe="both")
        right(got.get("state") == "done" and rows[-1]["picture_bytes"] > 0)
        got = ask("reads the page", "jester_page", what="snapshot")
        right("Milk" in json.dumps(got))

    try:
        pump(lambda: getattr(getattr(app, "kit", None), "browser", None) is not None and app.kit.browser.port, 20)
        b.do("pair", code=app.kit.browser.new_code(), port=app.kit.browser.port)
        b.do("goto", url=f"{site}/start.html")
        agent = app.agents()

        def client(name, says):
            """A program that is connected, in Hybrid, with an hour of access."""
            p, box = agent.connect_program(name), []
            agent.choose(p, run="hybrid")
            agent.give(p)
            if args.mode == "auto":
                agent.set_policy(p, "auto")
            threading.Thread(target=lambda: box.append(Client(agent_home.command(name), says)), daemon=True).start()
            pump(lambda: box, 20)
            if args.mode == "full" and name == "codex":                  # it holds for one program: this one
                agent.set_policy(p, "full", 30, CAPS, PROGRAMS)
            return box[0]

        one, two = client("codex", "codex-mcp-client"), client("cursor", "cursor-vscode")
        begin = {}
        if args.mode == "auto":
            for c in (one, two):
                if "jester_start" not in c.tools:           # since 0.14 only offered where a yes for several steps is of use
                    continue
                begin.clear()
                threading.Thread(target=c.work, args=("jester_start", {"goal": "Everyday steps", "capabilities": list(CAPS), "apps": list(PROGRAMS)}, begin), daemon=True).start()
                pump(lambda: "end" in begin)
        if args.web:
            web_page(one, agent.programs["codex"])
        if args.idle:
            for what in ("connected", "after a request"):
                if what != "connected":
                    got = {}
                    threading.Thread(target=one.work, args=("jester_task", {"task": "Create a file called a.txt in the Work folder with the text hello."}, got), daemon=True).start()
                    if not pump(lambda: "end" in got, 30):
                        raise SystemExit("the request between the two looks was never answered")
                    pump(lambda: False, 2)
                loop = QEventLoop()                 # not the app's own: leaving that one ends Jester
                QTimer.singleShot(20_000, loop.quit)
                used, t0 = resource.getrusage(resource.RUSAGE_SELF), time.monotonic()
                loop.exec()                                     # it sleeps until something happens
                now, took = resource.getrusage(resource.RUSAGE_SELF), time.monotonic() - t0
                rows.append({"version": args.label, "while": what, "seconds": round(took), "mb": round(rss()[0]), "woken": now.ru_nvcsw - used.ru_nvcsw,
                             "cpu_percent": round(100 * (now.ru_utime + now.ru_stime - used.ru_utime - used.ru_stime) / took, 2)})
        for n in range(1, 0 if args.idle or args.web else args.rounds + 1):
            close("calculator", "mousepad")
            for f in work.iterdir():
                f.unlink()
            b.do("only", url=f"{site}/start.html")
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
            if not args.steps and (not only or "two_at_once" in only):
                asked.clear()
                opened.clear()
                a, c, cpu, t0 = {}, {}, usage(), time.monotonic()
                threading.Thread(target=one.work, args=("jester_task", {"task": "Create a file called a.txt in the Work folder with the text hello."}, a), daemon=True).start()
                pump(lambda: "first" in a or "end" in a or len(asked) or bool(agent.box))
                threading.Thread(target=two.work, args=("jester_task", {"task": "Create a file called b.txt in the Work folder with the text hello."}, c), daemon=True).start()
                pump(lambda: "end" in a and "end" in c)
                # Both wait for the same person, one question after the other: each row has the questions of both.
                row(n, "two_at_once_first", a, t0, cpu, notes("a")())
                row(n, "two_at_once_second", c, t0, cpu, notes("b")(), c["got"].get("reason", ""))
            if not args.steps and (not only or "cancel" in only):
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
        for c in (one, two):
            with contextlib.suppress(Exception):
                c.close()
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
