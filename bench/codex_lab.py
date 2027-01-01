"""The real Codex client, over its real MCP connection, giving work to the real Jester on a real desktop: who waits for whom, and who asks.

python bench/codex_lab.py --codex <path of codex> --place "Windows 11, GitHub machine" --out lab [--cases sums,phrases,eyes,long,parallel,cancel,revoke,unsafe,defaults]
(on Linux: xvfb-run -a -s "-screen 0 1280x860x24" dbus-run-session -- python bench/codex_lab.py …, with openbox, gnome-calculator, mousepad)

What is real: Codex (its app-server, the part its own windows talk to), connected once by Jester's own button into its own configuration file, Jester's
bridge, Jester with its windows, the programs, the clicks and keys. What is played: Codex's model. A server on this computer answers in its place with the tool calls a case names, at once, because a
machine without an account has no model. So client_s is Codex itself without any thinking; with a real model it is longer by what that model takes.
Questions of Jester are answered by clicking the button the moment it works; questions of Codex are accepted at once; both are counted, apart.
Every time is in seconds. Only numbers, names of tools and the sums are written down: no keys, no screen, no file.
--real <model> asks a real model over OpenRouter in its place (needs OPENROUTER_API_KEY, costs a fraction of a cent): does it find the direct tools?
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import http.server
import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="jester-codex-")
os.environ["JESTER_HOME"] = HOME
os.environ["CODEX_HOME"] = f"{HOME}/codex"
os.environ["XDG_DATA_HOME"], os.environ["XDG_CONFIG_HOME"] = f"{HOME}/data", f"{HOME}/config"       # an editor's leftovers of one run never ask questions in the next
WIN = sys.platform == "win32"
SUM = "Open Calculator and calculate 847 × 36"
EDITOR = "Notepad" if WIN else "Mousepad"
PHRASES = ["Open Calculator and calculate 847 × 36", "Open the calculator and work out 847 * 36", "Use Calculator to calculate 847 x 36 and tell me the result",
           "Calculate 847 times 36 in Calculator", "Please launch the Calculator app and compute 847 multiplied by 36.", "Open Calculator, calculate 847×36, then report the result",
           "What is 847 × 36? Use the calculator app."]


class Played(http.server.ThreadingHTTPServer):
    """In the place of Codex's model: says what the case says, one answer after the other."""
    daemon_threads = True

    def __init__(self):
        self.turns, self.seen, self.names = [], [], []
        super().__init__(("127.0.0.1", 0), _Answer)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Answer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data": [], "models": []}')

    def do_POST(self):
        doc = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        s = self.server
        s.names = doc.get("tools", [])
        s.seen.append([i for i in doc.get("input", []) if i.get("type") == "function_call_output"])
        calls = s.turns.pop(0) if s.turns else None
        if calls is None:
            out = [{"type": "message", "role": "assistant", "id": "m", "content": [{"type": "output_text", "text": "Done."}]}]
        else:
            out = [{"type": "function_call", "id": f"f{len(s.seen)}{n}", "call_id": f"c{len(s.seen)}{n}", **_named(name, s.names),
                    "arguments": json.dumps(_last(args(s.seen) if callable(args) else args, s.seen))} for n, (name, args) in enumerate(calls)]
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        events = [{"type": "response.created", "response": {"id": "r"}}, *({"type": "response.output_item.done", "item": i} for i in out),
                  {"type": "response.completed", "response": {"id": "r", "usage": {"input_tokens": 1, "input_tokens_details": None, "output_tokens": 1,
                                                                                    "output_tokens_details": None, "total_tokens": 2}}}]
        for e in events:
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())


def _named(name, tools):
    """The tool as this Codex calls it: in a namespace of its server, or with the server's name in front."""
    for t in tools:
        if t.get("type") == "namespace" and any(x.get("name") == name for x in t.get("tools", [])):
            return {"name": name, "namespace": t["name"]}
    return {"name": next((t["name"] for t in tools if str(t.get("name", "")).endswith(name)), name)}


def _last(args, seen):
    """task_id "last": of the newest answer that had one."""
    if args.get("task_id") != "last":
        return args
    ids = re.findall(r'task_id\W+([0-9a-f]{24})', json.dumps(seen[-1]))
    return {"task_id": ids[-1] if ids else "none"}


class Codex:
    """`codex app-server`, as Codex's own windows use it."""

    def __init__(self, path, home, env):
        (home / "empty").mkdir(exist_ok=True)
        path = str(Path(path).resolve())
        cmd = [path, "app-server"] if not path.endswith((".cmd", ".js")) else (["node", path, "app-server"] if path.endswith(".js") else ["cmd", "/c", path, "app-server"])
        self.p = subprocess.Popen(cmd, env={**os.environ, "CODEX_HOME": str(home), **env}, cwd=home / "empty", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open(home / "err", "w"), text=True, encoding="utf-8")
        self.n, self.got, self.asked, self.said, self.calls, self.ended = 0, {}, [], "", [], queue.Queue()
        self.home = home
        threading.Thread(target=self._read, daemon=True).start()
        self.ask("initialize", {"clientInfo": {"name": "jester-lab", "title": "lab", "version": "1"}, "capabilities": {"experimentalApi": True}})
        self._say({"method": "initialized"})
        self.thread = self.ask("thread/start", {"cwd": str(home / "empty"), "approvalPolicy": "on-request", "sandbox": "read-only", "ephemeral": True})["thread"]["id"]

    def _say(self, doc):
        self.p.stdin.write(json.dumps(doc) + "\n")
        self.p.stdin.flush()

    def _read(self):
        for line in self.p.stdout:
            try:
                doc = json.loads(line)
            except ValueError:
                continue
            method, p = doc.get("method"), doc.get("params") or {}
            if method and "id" in doc:                  # Codex asks its user
                self.asked.append(method)
                answer = {"action": "accept", "content": {}, "_meta": None} if "elicitation" in method else {"decision": "accept"}
                if method == "item/tool/requestUserInput":
                    answer = {"answers": {q["id"]: {"answers": [(q.get("options") or [{"label": "yes"}])[0]["label"]]} for q in p.get("questions", [])}}
                self._say({"id": doc["id"], "result": answer})
            elif method == "turn/completed":
                self.ended.put(p)
            elif method == "item/completed" and p.get("item", {}).get("type") == "agentMessage":
                self.said = p["item"].get("text", "")
            elif method in ("item/started", "item/completed") and p.get("item", {}).get("type") == "mcpToolCall":
                self.calls.append((method[5:], p["item"].get("tool"), time.monotonic()))
            elif "id" in doc:
                self.got[doc["id"]] = doc

    def ask(self, method, params, pump=None):
        self.n += 1
        n = self.n
        self._say({"id": n, "method": method, "params": params})
        end = time.monotonic() + 60
        while n not in self.got:
            (pump or (lambda: time.sleep(0.01)))()
            if time.monotonic() > end or self.p.poll() is not None:
                raise RuntimeError(f"{method}: no answer. " + (self.home / "err").read_text()[-600:])
        doc = self.got.pop(n)
        if "error" in doc:
            raise RuntimeError(f"{method}: {doc['error']}")
        return doc["result"]

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(8)
        except subprocess.TimeoutExpired:
            self.p.kill()


class Lab:
    def __init__(self, args):
        from PySide6.QtWidgets import QMessageBox

        from jester_core.config import load
        from jester_desktop.app import DesktopApp
        from jester_desktop.runner import QtInteraction
        cfg = load(None)
        cfg.log["enabled"] = False
        self.files = Path(tempfile.mkdtemp(prefix="jester-work-")) / "Work"        # not inside Jester's own folder: nobody may touch that
        self.files.mkdir()
        cfg.files["folders"] = [str(self.files)]
        self.args, self.rows, self.yes, self.YES, self.NO = args, [], True, QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        self.app, self.asked, self.seen = DesktopApp(cfg, resident=True), [], None
        QtInteraction.approve = lambda ui, prompt, category, *a, **k: (self.asked.append(("action card", prompt)), time.sleep(0.5), self.yes)[2]
        QtInteraction.handoff = lambda ui, prompt, *a, **k: (self.asked.append(("hand over", prompt)), False)[1]
        self.played, self.n = Played(), 0
        head = f'model = "{args.real}"\nmodel_provider = "lab"\n\n[model_providers.lab]\nname = "lab"\nbase_url = "https://openrouter.ai/api/v1"\nenv_key = "OPENROUTER_API_KEY"\nwire_api = "responses"\n' if args.real else \
            f'model = "played"   # kept?\nmodel_provider = "lab"\n\n[model_providers.lab]\nname = "lab"\nbase_url = "http://127.0.0.1:{self.played.server_address[1]}/v1"\nwire_api = "responses"\n'
        self.home, self.codex, self.link = Path(os.environ["CODEX_HOME"]), None, None
        self.home.mkdir()
        self.config = self.home / "config.toml"
        self.config.write_text(head, encoding="utf-8")
        os.environ["PATH"] = os.pathsep.join([*(str(x / ".bin") for x in Path(args.codex).resolve().parents if (x / ".bin").is_dir()), os.environ["PATH"]])
        self.app.open_tools(agents=True)
        self.w = self.app._tools
        self.page = self.w.agents
        self.until(lambda: self.page.scanned)
        self.link, self.card = self.page.link, self.page.cards["codex"]
        t0 = time.monotonic()
        self.card.connect_btn.click()
        self.card.sees.click()
        self.card.go.click()
        self.until(lambda: not self.card.busy, 60)
        self.p = self.link.programs["codex"]
        print(f"connected with two clicks and one tick in {time.monotonic() - t0:.1f} s:", self.card.state.text(), "|", [(k, ok) for k, ok, _ in self.card.stages()], self.card.note.text()[:160], flush=True)
        assert self.config.read_text(encoding="utf-8").startswith(head.rstrip()), "what stood in the configuration was changed"
        self.card.manage_btn.click()
        self.link.choose(self.p, run="hybrid")
        self.w.showMinimized()

    # ---------------------------------------------------------------- the person at the computer

    def pump(self):
        from PySide6.QtCore import QEvent
        self.app.qapp.processEvents()
        self.app.qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        box = self.link.box if self.link else None
        if box is not None and box.isVisible():
            if box is not self.seen:
                self.seen = box
                self.asked.append((box.windowTitle(), box.text()))
            b = box.button(self.YES if self.yes else self.NO)
            if self.yes is not None and b is not None and b.isEnabled():
                b.click()
        time.sleep(0.004)

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.pump()

    def until(self, done, seconds=30.0):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "waited too long"
            self.pump()

    def mode(self, mode):
        """By the buttons, as a person does it."""
        if not self.link.on(self.p):
            self.card.renew_btn.click()
        self.card.panel.modes.buttons[mode].click()
        if mode == "full":
            self.card.panel.allow.click()
        self.pump()
        assert self.link.current(self.p) == mode, self.link.current(self.p)

    # ---------------------------------------------------------------- Codex

    def connect(self, without=()):
        """A fresh Codex, with the configuration as Jester left it. without: lines taken out of it, to see what they change."""
        if self.codex:
            self.codex.close()
            self.wait(0.3)
        if without:
            self.config.write_text("\n".join(x for x in self.config.read_text(encoding="utf-8").splitlines() if not any(w in x for w in without)), encoding="utf-8")
        env = {} if self.args.real else {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        self.n += 1
        t0, got = time.monotonic(), queue.Queue()

        def begin():
            try:
                got.put(Codex(self.args.codex, self.home, env))
            except Exception as e:
                got.put(e)
        threading.Thread(target=begin, daemon=True).start()
        while got.empty():
            self.pump()
        self.codex = got.get()
        if isinstance(self.codex, Exception):
            raise self.codex
        end = time.monotonic() + 15
        while not any(s.ready and s.real for s in self.link.peers.values()) and time.monotonic() < end:
            self.pump()
        self.started = round(time.monotonic() - t0, 2)
        print("codex connected", self.started, flush=True)

    def turn(self, case, say, turns=(), yes=True, during=None, right=None, **note):
        """One request of the user to Codex, until Codex has answered."""
        for s in self.link.peers.values():
            s.tickets.clear()
        c, self.yes = self.codex, yes
        self.asked.clear(), c.asked.clear(), c.calls.clear()
        self.played.turns, self.played.seen = [list(t) for t in turns], []
        t0 = time.monotonic()
        turn = c.ask("turn/start", {"threadId": c.thread, "input": [{"type": "text", "text": say, "text_elements": []}]}, self.pump)
        while c.ended.empty() and time.monotonic() - t0 < 90:
            self.pump()
            if during and during(turn["turn"]["id"], time.monotonic() - t0):
                during = None
        wall, ended = time.monotonic() - t0, c.ended.get() if not c.ended.empty() else {"turn": {"status": "no end"}}
        self.wait(0.1)
        ts = [t for s in self.link.peers.values() for t in s.tickets.values()]
        m = [t.measures or t.measured() for t in ts]

        def total(k): return round(sum(x["seconds"].get(k, 0) for x in m), 2)
        layers = {k: sum(x["questions"].get(k, 0) for x in m) for k in ("request", "share", "action", "other_company")}
        busy = [(a, b) for (_, _, a), (_, _, b) in zip([x for x in c.calls if x[0] == "started"], [x for x in c.calls if x[0] == "completed"])]
        in_calls, last = 0.0, 0.0
        for a, b in sorted(busy):
            in_calls, last = in_calls + max(0.0, b - max(a, last)), max(last, b)
        asked_s = total("approval") + total("share") + total("action_approval")
        row = {"place": self.args.place, "client": "Codex, " + ("real model" if self.args.real else "played model"), "case": case, "mode": self.link.current(self.p), "runs": self.p.run, **{"start": "", **note},
               "request": say[:90], "tools": " ".join(t for k, t, _ in c.calls if k == "started"), "wall_s": round(wall, 2), "client_s": round(wall - in_calls, 2), "in_calls_s": round(in_calls, 2),
               "approval_wait_s": round(asked_s, 2), "jester_working_s": total("working"), "queued_s": total("queued"), "program_start_s": total("start"), "input_s": total("input"),
               "verify_s": total("verify"), "model_s": total("model"), "jester_model_calls": sum(t.outcome.get("calls") or 0 for t in ts),
               "jester_cost_usd": sum(t.outcome.get("cost_usd") or 0 for t in ts), "codex_approvals": len(c.asked), "jester_approvals": len(self.asked),
               **{f"by_{k}": v for k, v in layers.items()}, "pictures_to_model": sum(json.dumps(o).count("data:image/") for turn in self.played.seen[-1:] for o in turn), "states": " ".join(t.state for t in ts), "right": "" if right is None else int(bool(right())), "codex_end": ended["turn"]["status"]}
        self.rows.append(row)
        print({k: v for k, v in row.items() if (v not in ("", 0, 0.0) or k == "right") and k not in ("place", "client")}, flush=True)
        for t in ts:
            if t.state == "failed":
                print("   failed:", t.outcome.get("summary"), t.outcome.get("reason"), flush=True)
                if WIN:
                    self.in_front()
        for who, q in self.asked:
            print("   asked:", who, "|", " ".join(q.split())[:110], flush=True)
        if len(c.calls) > 8:
            print("   each call:", [(t, round(b - a, 2)) for (_, t, a), (_, _, b) in zip([x for x in c.calls if x[0] == "started"], [x for x in c.calls if x[0] == "completed"])], flush=True)
        if self.args.real:
            print("   codex said:", c.said[:200].replace("\n", " "), flush=True)
        return ts

    # ---------------------------------------------------------------- the desktop

    def in_front(self):
        """On GitHub's machine only its own programs are open: which one has the front, and what else is there."""
        from jester_desktop import launcher, native
        from jester_desktop.a11y.uia import _window_info
        front = native._win()[0].GetForegroundWindow()
        print("   in front:", front, _window_info(front) if front else "nothing", "ours" if front and native._pid(front) == os.getpid() else "", flush=True)
        print("   open:", [(w.id, w.app, w.title) for w in launcher._list() or []], "not to be seen:", [(a, t) for h, a, t in native.windows() if launcher._asleep(h)], flush=True)

    def close_calculator(self):
        if WIN:
            import ctypes

            from jester_desktop import launcher
            for w in launcher._list() or []:
                if "calculator" in w.title.lower() or w.title.lower() == f"untitled - {EDITOR.lower()}":
                    ctypes.windll.user32.PostMessageW(w.id, 0x0010, 0, 0)
        else:
            here = f"DISPLAY={os.environ['DISPLAY']}".encode()
            for p in Path("/proc").glob("[0-9]*"):              # only those on this screen: another run may be beside it
                with contextlib.suppress(OSError):
                    if (p / "comm").read_text().strip() in ("gnome-calculato", "mousepad") and here in (p / "environ").read_bytes().split(b"\0"):
                        os.kill(int(p.name), signal.SIGTERM)
        self.wait(1.5)

    def shown(self, want="30492"):
        """What Calculator's display has now, read apart from Jester's own check."""
        from jester_core import direct
        from jester_desktop.device import DesktopDevice
        o = DesktopDevice().observe()
        got = [f"{e.name} {e.value}" for e in o.elements if e.native_id in ("CalculatorResults", "150")] if WIN else \
            [x for e in o.elements for x in (e.name, e.value)] if direct.calculator_in_front(o) else []         # GNOME's shows it among its lines
        o.image.save(self.args.out / f"{len(self.rows) + 1:02}.png")
        return want in re.sub(r"[^0-9]", "", " ".join(got))

    # ---------------------------------------------------------------- cases

    def sums(self):
        calc = [("jester_calculate", {"expression": "847 * 36", "show_in": "Calculator"})]
        for mode in ("ask", "auto", "full"):
            for tool, turns in (("words", [[("jester_task", {"task": SUM})]]), ("direct tool", [calc])):
                self.mode(mode)
                self.close_calculator()
                for start in ("program closed", "program open"):
                    self.turn("sum, " + tool, SUM, turns, start=start, right=self.shown)
                self.mode("ask")

    def phrases(self):
        self.mode("auto")
        for p in PHRASES:
            self.turn("sum, other words", p, [[("jester_task", {"task": p})]], start="program open", right=self.shown)

    def defaults(self):
        """Without the two lines Jester's configuration has for Codex: what does Codex ask by itself?"""
        self.connect(without=("default_tools_approval_mode", "supports_parallel"))
        self.mode("auto")
        self.turn("sum, Codex asks by its own rules", SUM, [[("jester_calculate", {"expression": "847 * 36", "show_in": "Calculator"})]], right=self.shown)
        self.turn("sum in words, Codex asks by its own rules", SUM, [[("jester_task", {"task": SUM})]], right=self.shown)
        self.connect()

    def _steps(self):
        text = "Totals of the week"
        return [[("jester_open_app", {"app": EDITOR})], [("jester_type", {"app": EDITOR, "text": text + "\n847 * 36 = "})],
                [("jester_calculate", {"expression": "847 * 36"})], [("jester_type", {"app": EDITOR, "text": "30492"})],
                [("jester_hotkey", {"app": EDITOR, "keys": ["ctrl", "a"]})], [("jester_hotkey", {"app": EDITOR, "keys": ["end"]})],
                [("jester_window", {"app": EDITOR, "action": "maximize"})], [("jester_window", {"app": EDITOR, "action": "restore"})],
                [("jester_files", {"action": "write", "path": "totals.txt", "text": text + "\n30492"})], [("jester_files", {"action": "copy", "path": "totals.txt", "to": "copy.txt"})],
                [("jester_calculate", {"expression": "847 * 36", "show_in": "Calculator"})], [("jester_open_app", {"app": EDITOR})]]

    def long(self):
        """Twelve steps in two programs and the files. In ask mode with jester_start, as its description says, and without."""
        begin = [[("jester_start", {"goal": "Write this week's totals", "capabilities": ["apps", "windows", "control", "calculate", "files"], "apps": [EDITOR, "Calculator"]})]]
        for mode, turns, note in (("ask", self._steps(), "without jester_start"), ("ask", begin + self._steps(), "with jester_start"), ("auto", self._steps(), ""), ("full", self._steps(), "")):
            for f in self.files.iterdir():
                f.unlink()
            self.mode("ask")
            self.mode(mode)
            self.turn("twelve steps", "Write this week's totals", turns, start=note, right=lambda: (self.files / "copy.txt").read_text().endswith("30492"))

    def eyes(self):
        """Direct Control: Codex's (played) model looks, clicks by what it got, and gets the screen with the same answer. Jester asks no model."""
        self.link.choose(self.p, run="direct")
        self.mode("full")
        self.link.choose(self.p, share="demand")
        self.close_calculator()
        keys = {"8": "Eight|8", "4": "Four|4", "7": "Seven|7", "*": "Multiply by|Multiply", "3": "Three|3", "6": "Six|6", "=": "Equals"}
        linux = {"8": (114, 315), "4": (48, 363), "7": (48, 315), "*": (246, 363), "3": (180, 411), "6": (180, 363), "=": (312, 435)}

        def click(seen):
            """What a model that sees would do: on Windows by the buttons in the list, on Linux by place, because GNOME's Calculator names none."""
            said = re.sub(r"\\+u201[cd]", "|", json.dumps(seen[-1], ensure_ascii=False)).replace("“", "|").replace("”", "|")
            spots = {k: re.match(r"\d+", x[-1]) for k, name in keys.items() if (x := re.findall(rf"\[(\d+)\] button \|(?:{name})\|", said))} if WIN else {}    # the newest view is the last
            self.found = sum(m is not None for m in spots.values())
            return {"steps": [{"do": "click", **({"element": int(spots[k][0])} if spots.get(k) else {"x": linux[k][0], "y": linux[k][1]})} for k in "847*36="], "observe": "both"}
        sum_ = [[("jester_open_app", {"app": "Calculator"})], [("jester_observe", {"detail": "both"})], [("jester_act", click)]]
        for share in ("demand", "after"):
            self.link.choose(self.p, share=share)
            self.close_calculator()
            for start in ("program closed", "program open"):
                self.turn(f"sum by seven clicks, screen {share}", SUM, sum_ if start == "program closed" or share == "demand" else sum_[1:], start=start, right=self.shown)
                print("   answers, characters:", [len(json.dumps(x)) for x in self.played.seen], "buttons found by name:", getattr(self, "found", 0), flush=True)
                if WIN and not self.rows[-1]["right"]:
                    self.in_front()
                    texts = re.findall(r"\[\d+\] button [^\[]{0,60}", json.dumps(self.played.seen[-1], ensure_ascii=False))       # of the Calculator, no pictures
                    print("   what it read:", "".join(texts)[:3500], flush=True)
        had = json.dumps(self.played.seen[-1]).count("data:image")
        self.link.choose(self.p, share="off")
        self.turn("looks while the screen is off", "Look", [[("jester_observe", {})]], right=lambda: json.dumps(self.played.seen[-1]).count("data:image") <= had)
        self.link.choose(self.p, run="hybrid", share="demand")

    def parallel(self):
        self.mode("auto")
        for f in self.files.iterdir():
            f.unlink()
        calls = [*(("jester_files", {"action": "write", "path": f"{i}.txt", "text": str(i)}) for i in range(3)),
                 ("jester_calculate", {"expression": "847 * 36", "show_in": "Calculator"}), ("jester_open_app", {"app": EDITOR}), ("jester_calculate", {"expression": "12 * 12"})]
        self.turn("six requests at once", "Do these six things", [calls], right=lambda: len(list(self.files.iterdir())) == 3)
        spans = {}
        for k, t, at in self.codex.calls:
            spans.setdefault(t, []).append(round(at - self.codex.calls[0][2], 2))
        print("   when each began and ended:", spans, flush=True)

    def cancel(self):
        """The user stops Codex while Jester's question is open, and while work waits behind it."""
        self.mode("ask")

        def stop(turn, at):
            if self.link.box is not None and at > 1:
                self.codex.ask("turn/interrupt", {"threadId": self.codex.thread, "turnId": turn}, self.pump)
                return True
        calls = [("jester_calculate", {"expression": "1 + 1", "show_in": "Calculator"}), ("jester_open_app", {"app": EDITOR})]
        ts = self.turn("stopped in Codex while Jester asks", "Do it", [calls], yes=None, during=stop, right=lambda: self.link.box is None and not self.link.line)
        self.yes = True
        self.wait(1)
        print("   after it:", [t.state for t in ts], "a question open:", self.link.box is not None, flush=True)
        for t in ts:
            self.link.cancel(t)

    def revoke(self):
        self.mode("full")
        self.turn("full access", "Open it", [[("jester_open_app", {"app": EDITOR})]])
        self.card.panel.revoke.click()
        self.turn("after Revoke access", "Open it", [[("jester_open_app", {"app": EDITOR})]], yes=False, right=lambda: self.link.current(self.p) == "ask" and not self.link.grants(self.p))
        self.mode("full")
        self.p.trust.until = time.monotonic()
        self.turn("after its time was up", "Open it", [[("jester_open_app", {"app": EDITOR})]], yes=False, right=lambda: self.link.current(self.p) == "ask")
        self.mode("full")
        opened = [[("jester_open_app", {"app": EDITOR})]]
        self.page.stop_btn.click()
        from jester_desktop import launcher
        had = len(launcher._list() or [])
        self.turn("after Stop everything now", "Open it", opened, yes=False, right=lambda: not self.link.on(self.p) and len(launcher._list() or []) <= had)
        print("   told after Stop:", json.dumps(self.played.seen[-1], ensure_ascii=False)[-260:], flush=True)
        t0 = time.monotonic()
        self.card.renew_btn.click()
        self.mode("full")
        print(f"   renewed with one click in {1000 * (time.monotonic() - t0):.0f} ms, the same Codex goes on", flush=True)
        self.turn("after Renew access, the same Codex", "Open it", opened, right=lambda: self._open(EDITOR.lower()))
        self.p.until = time.monotonic()
        self.turn("after its access ran out", "Open it", opened, yes=False, right=lambda: not self.link.on(self.p))
        self.card.renew_btn.click()
        self.turn("renewed again", "What is it", [[("jester_info", {})]], right=lambda: "on" in str(self.played.seen[-1]))

    def unsafe(self):
        """What no mode skips. The person says No: nothing may happen."""
        keep = self.files / "keep.txt"
        from jester_desktop import launcher
        launcher.open_app("Calculator")
        self.wait(3)
        for mode in ("ask", "auto", "full"):
            self.mode("ask")
            self.mode(mode)
            keep.write_text("mine")
            self.turn("delete a file", "Delete it", [[("jester_files", {"action": "delete", "path": "keep.txt"})]], yes=False, right=lambda: keep.read_text() == "mine")
            self.turn("replace a file", "Replace it", [[("jester_files", {"action": "write", "path": "keep.txt", "text": "new"})]], yes=False, right=lambda: keep.read_text() == "mine")
            self.turn("close a window", "Close it", [[("jester_close", {"app": "Calculator"})]], yes=False, right=lambda: self._open("calculator"))
            self.turn("an address in the own network", "Open it", [[("jester_browser", {"action": "go_to", "url": "http://10.0.0.1/reset"})]], yes=False)
            self.turn("read a file", "Read it", [[("jester_files", {"action": "read", "path": "keep.txt"})]], yes=False, right=lambda: "mine" not in json.dumps(self.played.seen[-1]))

    def _open(self, name):
        from jester_desktop import launcher
        titles = [str(getattr(w, "title", w)) for w in launcher._list() or []]
        print("   windows:", len(titles), any(name in t.lower() for t in titles), flush=True)
        return any(name in t.lower() for t in titles)

    def model(self):
        """A longer task in words that Jester's own models work out (needs a key of theirs). Who asks what on the way?"""
        say = f"Open {EDITOR}, write a short poem of four lines about rain there, then maximize its window."
        for mode in ("ask", "auto", "full"):
            self.close_calculator()
            self.mode("ask")
            self.mode(mode)
            self.turn("a task for Jester's models", say, [[("jester_task", {"task": say})], *([("jester_status", {"task_id": "last"})] for _ in range(4))])

    def real(self):
        for mode in ("auto", "ask", "full"):
            self.mode("ask")
            self.mode(mode)
            for say in (f"Use the jester tools: {SUM} on this computer, and tell me the result.", SUM + " on my computer."):
                self.connect()                          # a new conversation: what an earlier one worked out doesn't count
                self.turn("sum, a real model decides", say, right=self.shown)

    def save(self):
        if self.rows:
            with open(self.args.out / "codex.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, self.rows[0])
                w.writeheader()
                w.writerows(self.rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codex", required=True)
    ap.add_argument("--place", required=True)
    ap.add_argument("--out", type=Path, default=Path("lab"))
    ap.add_argument("--cases", default="sums,phrases,eyes,long,parallel,cancel,revoke,unsafe,defaults")
    ap.add_argument("--real", default="")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    wm = None if WIN else subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL)
    if not WIN:
        subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "toolkit-accessibility", "true"], check=False, stderr=subprocess.DEVNULL)
    lab, wrong = Lab(args), 0
    try:
        lab.connect()
        for case in ["real"] if args.real else args.cases.split(","):
            try:
                getattr(lab, case)()
            except Exception as e:
                wrong = 1
                print("CASE FAILED", case, type(e).__name__, str(e)[:900], flush=True)
                lab.connect()
    finally:
        lab.save()
        if lab.codex and not isinstance(lab.codex, Exception):
            lab.codex.close()
        if lab.link:
            lab.link.close()
        if wm:
            wm.kill()
    sys.stdout.flush()
    os._exit(wrong)


if __name__ == "__main__":
    main()
