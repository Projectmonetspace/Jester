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
    ap.add_argument("--checks", action="store_true", help="no timings: several clients, a lost connection, an expired yes, Stop during a question, one mouse")
    ap.add_argument("--idle", action="store_true", help="no tasks: what Jester uses while two programs are connected and nothing is asked")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from PySide6.QtCore import QEvent, QEventLoop, QTimer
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
    b = Browser(shipped_extension(), home / "profile")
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

    def check_sharing():
        """What a real client sees when it isn't the only one, or not there any more. Every answer is looked up on the disk or the screen."""
        def known():
            return {i for x in agent.sessions for i in x.tickets}

        def start(c, tool, **given):
            """The answer of a single step comes when it is over, so its task id is read here."""
            out, before = {}, known()
            threading.Thread(target=c.work, args=(tool, given, out), daemon=True).start()
            pump(lambda: known() - before or "end" in out, 10)
            out["id"] = next(iter(known() - before), "")
            return out

        def write(c, name):
            return start(c, "jester_files", action="write", path=f"Work/{name}.txt", text="hello")

        def call(c, name, **given):
            box = []
            threading.Thread(target=lambda: box.append(c.call(name, **given)), daemon=True).start()
            pump(lambda: box, 20)
            return box[0]

        def question():
            return any(isinstance(w, QMessageBox) and w.isVisible() for w in app.qapp.topLevelWidgets())

        def there(name):
            return (work / f"{name}.txt").exists()

        def told(check, right, t0, note=""):
            rows.append({"version": args.label, "check": check, "right": int(bool(right)), "seconds": round(time.monotonic() - t0, 2), "note": note})
            print(rows[-1], flush=True)

        def over(*outs):
            return pump(lambda: all("end" in o for o in outs), 30)

        one, two = client(), client()
        t0 = time.monotonic()
        a, c = write(one, "a1"), write(two, "b1")
        ids = a["id"], c["id"]
        mine = [t["task_id"] for t in call(one, "jester_tasks")["tasks"]]
        strange = [call(two, name, task_id=ids[0])["state"] for name in ("jester_status", "jester_cancel")]
        over(a, c)
        told("two clients, each with its own task ids", ids[0] != ids[1] and mine == [ids[0]] and strange == ["refused"] * 2 and there("a1") and there("b1"), t0)

        t0, person["here"] = time.monotonic(), False
        agent.revoke()                          # the first yes covered more of the same
        a, c = write(one, "a2"), write(two, "b2")
        pump(question, 10)
        had = len(agent.peers)
        one.close()
        gone = pump(lambda: len(agent.peers) == had - 1, 10)
        person["here"] = True
        over(c)
        told("a client that leaves during its question takes only its own request along", gone and not there("a2") and there("b2"), t0)

        one, t0 = client(), time.monotonic()
        person["here"] = False
        agent.revoke()                          # the first yes covered more of the same
        a, c = write(one, "a3"), write(two, "b3")
        pump(question, 10)
        app.session.submit("stop everything")
        person["here"] = True
        over(a, c)
        pump(lambda: False, 1)
        told("Stop during a question: nothing of what waited is done", not there("a3") and not there("b3") and not question(), t0,
             "/".join(sorted({a["got"]["state"], c["got"]["state"]})))

        t0 = time.monotonic()
        agent.set_policy("full", 30, CAPS, PROGRAMS)
        asked.clear()
        over(write(one, "a4"))
        first = len(asked)
        agent.trust.until = time.monotonic() + 0.5              # its thirty minutes are nearly up
        pump(lambda: False, 0.7)
        over(write(one, "a5"))
        told("trust that ran out: asked again", first == 0 and len(asked) == 1 and there("a4") and there("a5") and agent.mode == "ask", t0)

        t0 = time.monotonic()
        agent.set_policy("full", 30, CAPS, PROGRAMS)
        asked.clear()
        over(write(one, "a6"))
        agent.revoke()
        over(write(one, "a7"))
        told("trust you took back: asked again", len(asked) == 1 and there("a6") and there("a7"), t0)

        t0 = time.monotonic()
        agent.set_policy("full", 30, CAPS, PROGRAMS)
        asked.clear()
        over(write(one, "a8"))
        over(write(two, "b8"))
        told("full access holds for every program of the session, not for deleting", not asked and there("a8") and there("b8"), t0)
        over(start(one, "jester_files", action="delete", path="Work/a8.txt"))
        told("deleting with full access: asked once", len(asked) == 1, t0)

        t0, most = time.monotonic(), []
        agent.set_policy("full", 30, CAPS, PROGRAMS)
        outs = [start(one, "jester_open_app", app="Mousepad"), start(one, "jester_window", action="minimize", app="Mousepad"), start(two, "jester_calculate", expression="2+2"),
                start(one, "jester_window", action="restore", app="Mousepad")]
        while not all("end" in o for o in outs) and time.monotonic() < t0 + 40:
            pump(lambda: False, 0.02)
            most.append(sum(t.state == "running" and t is agent.on_screen for s in agent.sessions for t in s.tickets.values()))
        told("three steps with the mouse one after the other, a sum at once", max(most) == 1 and [o["got"]["state"] for o in outs] == ["done"] * 4 and not hidden("mousepad")
             and outs[2]["end"] <= min(o["end"] for o in (outs[1], outs[3])), t0)

        t0 = time.monotonic()
        agent.ends = time.time() - 1                            # the hour of the connection is up
        late = []

        def after():
            try:
                late.append(one.call("jester_files", action="write", path="Work/a9.txt", text="hello")["state"])
            except Exception as e:  # noqa: BLE001 - the connection is gone: that is the answer
                late.append(type(e).__name__)

        threading.Thread(target=after, daemon=True).start()
        pump(lambda: late, 20)
        pump(lambda: False, 1)
        told("after the session's hour nothing is done", not there("a9") and not agent.address, t0, late[0] if late else "no answer")
        for c in (one, two):
            with contextlib.suppress(Exception):
                c.close()

    try:
        pump(lambda: getattr(getattr(app, "kit", None), "browser", None) is not None and app.kit.browser.port, 20)
        b.do("pair", code=app.kit.browser.new_code(), port=app.kit.browser.port)
        b.do("goto", url=f"{site}/start.html")
        app.open_tools(agents=True)
        w = app._tools
        w.agent_enable.click()
        agent = w.agent_link
        w.close()
        if args.mode == "auto":
            agent.set_policy("auto")
        command = agent_link.command(agent.address)

        def client():
            box = []
            threading.Thread(target=lambda: box.append(Client(command, dict(os.environ), agent_link.SESSION_ENV, agent.token)), daemon=True).start()
            pump(lambda: box, 20)
            return box[0]

        one = client()
        if args.mode == "full":                  # it holds for one program: this one
            agent.set_policy("full", 30, CAPS, PROGRAMS)
        two = client()
        begin = {}
        if args.mode == "auto":
            for c in (one, two):
                begin.clear()
                threading.Thread(target=c.work, args=("jester_start", {"goal": "Everyday steps", "capabilities": list(CAPS), "apps": list(PROGRAMS)}, begin), daemon=True).start()
                pump(lambda: "end" in begin)
        if args.checks:
            check_sharing()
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
        for n in range(1, 0 if args.checks or args.idle else args.rounds + 1):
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
