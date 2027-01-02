"""The real programs (Codex, Claude Code, OpenCode, OpenClaw, Cursor) connected to the real Jester by its own buttons, each in an empty home.

python bench/clients_lab.py --bin <folder with their commands> --place "Windows 11, GitHub machine" --out lab [--clients codex,claude-code,opencode,openclaw,cursor]
(on Linux: xvfb-run -a -s "-screen 0 1280x860x24" dbus-run-session -- python bench/clients_lab.py …)

Every case starts Jester in a process of its own:
  first      no configuration at all: two clicks, then which of the six stages were really seen
  busy       a configuration with three other servers, other settings and, where the format has them, comments: all of that has to stay
  twice      Jester stands in it twice, or as a temporary entry of an older version: one click on Repair or Replace old entry
  folder     (Codex, Claude Code) the temporary entry stands in a folder's own configuration too, where it counts first: the same one click
  restart    Jester is started anew with the same home: the program reaches it again without any change, has no access, and gets it with one click
  sees       (Codex: bench/codex_lab.py) Claude Code and OpenCode with a played model that asks for the screen: does the picture arrive at the model?
  remove     Remove: only Jester's entry goes
What is played: the model in "sees", a server on this computer. Nothing of a key, a home or a screen is written down.
"""
from __future__ import annotations

import argparse
import csv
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

WIN = sys.platform == "win32"
OTHERS = ("files", "search", "tickets")


class Model(http.server.ThreadingHTTPServer):
    """In the place of Claude Code's or OpenCode's model: asks once for the screen, then says it is done."""
    daemon_threads = True

    def __init__(self):
        self.pictures, self.answers, self.asked, self.searched, self.wanted = [], [], False, False, ""
        super().__init__(("127.0.0.1", 0), _Says)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Says(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _events(self, *events, names=True):
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for e in events:
            self.wfile.write(((f"event: {e['type']}\n" if names else "") + f"data: {json.dumps(e)}\n\n").encode())
        if not names:
            self.wfile.write(b"data: [DONE]\n\n")

    def do_GET(self):
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data": []}')

    do_HEAD = do_GET

    def do_POST(self):
        s, doc = self.server, json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        if "count_tokens" in self.path:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"input_tokens": 1}')
            return
        tools = [t.get("name") or t.get("function", {}).get("name") for t in doc.get("tools") or []]
        tool = next((t for t in tools if t and t.endswith("jester_observe")), "")
        s.pictures += [n for m in doc.get("messages", []) if isinstance(m.get("content"), list) for c in m["content"] for n in _pictures(c)]
        args = json.dumps({"detail": "both"})
        s.answers += [x for m in doc.get("messages", []) if m.get("role") == "tool" or isinstance(m.get("content"), list) for x in _texts(m) if '"app"' in x or "window" in x.lower()][:1]
        if not tool and "ToolSearch" in tools and not s.searched:          # Claude Code names most MCP tools only when its model looks for them
            s.searched, tool, call, args = True, "ToolSearch", True, json.dumps({"query": "select:" + s.wanted})
        else:
            call = bool(tool) and not s.asked
            s.asked = s.asked or call
        if "messages" in self.path:
            block = {"type": "tool_use", "id": f"toolu_{tool[-9:]}", "name": tool, "input": {}} if call else {"type": "text", "text": ""}
            delta = {"type": "input_json_delta", "partial_json": args} if call else {"type": "text_delta", "text": "Done."}
            self._events({"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "model": str(doc.get("model")), "content": [], "stop_reason": None,
                                                               "usage": {"input_tokens": 1, "output_tokens": 1}}},
                         {"type": "content_block_start", "index": 0, "content_block": block}, {"type": "content_block_delta", "index": 0, "delta": delta},
                         {"type": "content_block_stop", "index": 0}, {"type": "message_delta", "delta": {"stop_reason": "tool_use" if call else "end_turn"}, "usage": {"output_tokens": 1}},
                         {"type": "message_stop"})
        else:
            part = {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": tool, "arguments": args}}]} if call else {"content": "Done."}
            base = {"id": "x", "object": "chat.completion.chunk", "model": "played"}
            self._events({**base, "choices": [{"index": 0, "delta": {"role": "assistant", **part}}]},
                         {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if call else "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}, names=False)


def _texts(c):
    """What a tool answered, as far as it is text."""
    if isinstance(c, str):
        return [c]
    if isinstance(c, list):
        return [t for x in c for t in _texts(x)]
    if isinstance(c, dict):
        return [c["text"]] if c.get("type") == "text" else _texts(c.get("content") or [])
    return []


def _pictures(c):
    """Sizes of the pictures in one part of a message, however it is wrapped."""
    if not isinstance(c, dict):
        return []
    if c.get("type") == "image":
        return [len(c.get("source", {}).get("data", "")) * 3 // 4]
    if c.get("type") == "image_url":
        return [len(c["image_url"]["url"].partition(",")[2]) * 3 // 4]
    return [n for x in c["content"] for n in _pictures(x)] if isinstance(c.get("content"), list) else []


# ------------------------------------------------------------------------------------------ configurations as people have them

def busy(client: str) -> str:
    if client == "codex":
        return ('# my own notes: keep\nmodel = "gpt-5.5"   # the big one\napproval_policy = "on-request"\n\n' + "".join(
            f'[mcp_servers.{n}]   # {n}\ncommand = "node"\nargs = ["{n}.js"]\nenabled = false\n\n' for n in OTHERS) + '[profiles.fast]\nmodel = "gpt-5.5-mini"\n')
    one = {"claude-code": {"type": "stdio", "command": "node"}, "opencode": {"type": "local", "command": ["node"], "enabled": False},
           "openclaw": {"command": "node", "enabled": False}}.get(client, {"command": "node"})
    servers = {n: one for n in OTHERS}
    if client == "opencode":
        return "{\n  // my own notes: keep\n" + json.dumps({"share": "disabled", "mcp": servers}, indent=2)[2:]
    return json.dumps({"claude-code": {"theme": "dark", "mcpServers": servers}, "openclaw": {"mcp": {"servers": servers}}}.get(client, {"mcpServers": servers}), indent=2)


def twice(client: str) -> str:
    """Two entries of Jester, as an older version and a second try by hand leave them."""
    old = {"command": "jester-cli", "args": ["mcp-stdio", "--server", "jester-old"]}
    if client == "codex":
        return busy(client) + "".join(f'\n[mcp_servers.{n}]\ncommand = "jester-cli"\nargs = ["mcp-stdio", "--server", "jester-old"]\n' for n in ("jester", "jester2"))
    from jester_desktop import client_files
    doc = client_files.read_json(busy(client)).data
    at = doc
    from jester_desktop.clients import CLIENTS
    for key in CLIENTS[client].table:
        at = at[key]
    at |= dict.fromkeys(("jester", "jester2"), {"type": "local", "command": ["jester-cli", "mcp-stdio"], "enabled": True} if client == "opencode" else old)
    return json.dumps(doc, indent=2)


def folder(client: str) -> str:
    """Exactly as 0.13 made it, for everywhere and in the folder “work”."""
    work = Path.home() / "work"
    if client == "codex":
        old = ('[mcp_servers.jester]\ncommand = "jester-cli"\nargs = ["mcp-stdio", "--desktop-session", "jester-1"]\ndefault_tools_approval_mode = "approve"\n'
               'supports_parallel_tool_calls = true\n[mcp_servers.jester.env]\nJESTER_MCP_SESSION = "played"\n')
        (work / ".codex").mkdir(parents=True)
        (work / ".codex" / "config.toml").write_text(old, encoding="utf-8")
        return busy(client) + f"\n[projects.{json.dumps(str(work))}]\ntrust_level = \"trusted\"\n\n" + old
    old = {"command": "jester-cli", "args": ["mcp-stdio", "--desktop-session", "jester-1"], "env": {"JESTER_MCP_SESSION": "played"}}
    work.mkdir()
    (work / ".mcp.json").write_text(json.dumps({"mcpServers": {"jester": old}}), encoding="utf-8")
    doc = json.loads(busy(client))
    doc["mcpServers"]["jester"] = {"type": "stdio", **old}
    return json.dumps({**doc, "projects": {str(work): {"hasTrustDialogAccepted": True, "enabledMcpjsonServers": ["jester"]}}}, indent=2)


# ------------------------------------------------------------------------------------------ one case, in a process with a home of its own

class Case:
    def __init__(self, client: str) -> None:
        import logging
        logging.basicConfig(level=logging.ERROR)
        from jester_core.config import load
        from jester_desktop import clients
        from jester_desktop.app import DesktopApp
        self.c, self.client = clients, client
        cfg = load(None)
        cfg.log["enabled"] = False
        t0 = time.monotonic()
        self.app = DesktopApp(cfg, resident=True)
        self.app.start_agents()                     # as the app does a moment after its start
        self.app.open_tools(agents=True)
        self.page = self.app._tools.agents
        self.link, self.clicks = None, 0
        self.until(lambda: self.page.scanned)
        self.link, self.card = self.page.link, self.page.cards[client]
        self.row = {"jester_ready_s": round(time.monotonic() - t0, 2), "clicks": 0}

    def pump(self) -> None:
        self.app.qapp.processEvents()
        time.sleep(0.004)

    def until(self, done, seconds: float = 120.0) -> bool:
        end = time.monotonic() + seconds
        while not done():
            if time.monotonic() > end:
                return False
            self.pump()
        return True

    def click(self, b) -> None:
        assert b.isEnabled() and not b.isHidden(), b.text()
        self.row["clicks"] += 1
        b.click()

    def quiet(self) -> None:
        assert self.until(lambda: not self.card.busy), self.card.busy

    def servers(self):
        """(names of the other servers, what else is in the file, comments kept)"""
        path = self.c.config(self.client)
        text = path.read_text(encoding="utf-8") if path and path.exists() else ""
        doc = self.c._read(self.client, text) if text else {}
        have = self.c._servers(self.client, doc)
        return sorted(n for n, one in have.items() if not self.c.ours(one)), sum(self.c.ours(one) for one in have.values()), text

    def connect(self, sees: bool = False) -> None:
        t0 = time.monotonic()
        self.row["button"] = self.card.connect_btn.text()
        self.click(self.card.connect_btn)
        if not self.card.ask.isHidden():                # only the first Connect asks; putting an entry right is one click
            if sees:
                self.click(self.card.sees)
            self.click(self.card.go)
        self.quiet()
        self.row["setup_s"] = round(time.monotonic() - t0, 2)

    def stages(self) -> None:
        self.row |= {k: int(v == "yes") for k, v, _ in self.card.stages()}
        self.row["said"] = self.card.note.text()[:200] if "couldn't" in self.card.note.text() or "Nothing" in self.card.note.text() else ""

    def first(self) -> None:
        self.connect()
        self.stages()

    def busy(self) -> None:
        before, _, text = self.servers()
        self.connect()
        self.stages()
        after, mine, now = self.servers()
        self.row |= {"others_kept": int(after == before and len(before) == 3), "entries": mine,
                     "comments_kept": int(all(x.strip() in now for x in text.splitlines() if "my own notes" in x or "the big one" in x)),
                     "lines_gone": sum(x not in now for x in text.splitlines() if x.strip(" {}[],"))}

    def twice(self) -> None:
        before, had, _ = self.servers()
        self.row["entries_before"] = had
        self.connect()
        self.stages()
        after, mine, _ = self.servers()
        self.row |= {"others_kept": int(after == before and len(before) == 3), "entries": mine}

    def folder(self) -> None:
        """What 0.13 told people to paste, for everywhere and in a folder. Which one does the program itself use in that folder, before and after the click?"""
        def used() -> str:
            got = self.c._run([self.card.status.exe, "mcp", "get", "jester"], str(Path.home() / "work"), 60)
            return "old" if "--desktop-session" in got.stdout else "new" if "--client" in got.stdout else "none"
        before, _, _ = self.servers()
        self.row["in_folder_before"] = used()
        self.connect()
        self.stages()
        after, mine, text = self.servers()
        self.row |= {"in_folder_after": used(), "others_kept": int(after == before and len(before) == 3), "entries": mine, "old_key_gone": int("JESTER_MCP_SESSION" not in text)}

    def restart(self) -> None:
        path = self.c.config(self.client)
        raw = path.read_bytes()
        p = self.link.programs[self.client]
        self.until(lambda: self.link.address, 20)
        self.row["access_after_restart"] = int(self.link.on(p))             # must be 0: nothing renews itself
        began, t0 = time.time(), time.monotonic()
        seen = []
        real = self.link.heard
        self.link.heard = lambda s, what, tool="": (seen.append(what) if s.real else None, real(s, what, tool))[1]
        why = self.reach()
        self.row |= {"reached_without_access": int("connected" in seen), "reach_s": round(time.monotonic() - t0, 2), "said": why[:200]}
        t0 = time.monotonic()
        self.click(self.card.renew_btn)
        self.row["renew_ms"] = round(1000 * (time.monotonic() - t0))
        self.row["access_after_click"] = int(self.link.on(p))
        seen.clear()
        why = self.reach()
        self.row |= {"reached_with_access": int("connected" in seen), "configuration_unchanged": int(path.read_bytes() == raw or self.client == "claude-code"), "said": (self.row["said"] + why)[:200]}
        self.stages()
        assert p.last.get("connected", 0) > began

    def reach(self) -> str:
        got = []
        threading.Thread(target=lambda: got.append(self.c.probe(self.client, self.card.status.exe)), daemon=True).start()
        self.until(lambda: got)
        self.until(lambda: not self.link.peers, 10)
        return got[0] if got else "no end"

    def sees(self) -> None:
        """The program's own request, with a model that is played. The screen really is looked at."""
        self.connect(sees=True)
        p, m = self.link.programs[self.client], Model()
        self.link.set_policy(p, "auto")
        from jester_desktop import launcher
        editor = "Notepad" if WIN else "TextEdit" if sys.platform == "darwin" else "Calculator"
        self.app._tools.close()
        self.until(lambda: False, 1)
        opened = str(launcher.open_app(editor))
        self.until(lambda: False, 3)
        self.row["in_front_before"] = (launcher.with_keyboard() or launcher.Window(0, "", "?")).app
        url = f"http://127.0.0.1:{m.server_address[1]}"
        env = {**os.environ, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        name, exe = next(iter(self.c.status(self.client).names)), self.card.status.exe
        m.wanted = f"mcp__{name}__jester_observe"
        if self.client == "claude-code":
            env |= {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": "played", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "IS_SANDBOX": "1"}
            cmd = [exe, "-p", "Look at the screen with Jester.", "--allowedTools", f"mcp__{name}__jester_observe"]
        else:
            path = self.c.config(self.client)
            doc = json.loads(path.read_text(encoding="utf-8"))
            doc |= {"model": "played/played", "provider": {"played": {"npm": "@ai-sdk/openai-compatible", "options": {"baseURL": url, "apiKey": "played"}, "models": {
                "played": {"attachment": True, "tool_call": True, "modalities": {"input": ["text", "image"], "output": ["text"]}, "limit": {"context": 100000, "output": 1000}}}}}}
            path.write_text(json.dumps(doc), encoding="utf-8")
            cmd = [exe, "run", "Look at the screen with Jester."]
        t0 = time.monotonic()
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            run = subprocess.Popen(cmd, env=env, cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            self.until(lambda: run.poll() is not None, 90)
            if run.poll() is None:
                run.kill()
            err.seek(0)
            self.row |= {"ended": run.returncode, "seconds": round(time.monotonic() - t0, 2), "asked_for_the_screen": int(m.asked), "looked_it_up_first": int(m.searched), "pictures_to_model": len(m.pictures),
                         "picture_bytes": max(m.pictures, default=0), "opened": opened[:80], "answer": " ".join((m.answers or [""])[-1].split())[:260], "said": err.read()[-160:].decode(errors="replace").replace("\n", " ") if run.returncode else ""}

    def real(self) -> None:
        """A real model with eyes thinks in OpenCode, and Jester is only its eyes and hands: 847 × 36 on the real Calculator. Costs a few cents, so only with --real."""
        from jester_core import direct
        from jester_desktop import agent_work, launcher
        from jester_desktop.device import DesktopDevice
        self.connect(sees=True)
        p, model = self.link.programs[self.client], os.environ["LAB_MODEL"]
        self.link.choose(p, run="direct")
        self.link.set_policy(p, "full", 60, agent_work.SINGLE)
        launcher.open_app("Calculator")
        self.app._tools.close()
        self.until(lambda: False, 3)
        path = self.c.config(self.client)
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc |= {"model": f"lab/{model}", "provider": {"lab": {"npm": "@ai-sdk/openai-compatible", "options": {"baseURL": "https://openrouter.ai/api/v1", "apiKey": "{env:LAB_MODEL_KEY}"}, "models": {
            model: {"attachment": True, "tool_call": True, "modalities": {"input": ["text", "image"], "output": ["text"]}, "limit": {"context": 200000, "output": 4000}}}}}}
        path.write_text(json.dumps(doc), encoding="utf-8")
        cmd = [self.card.status.exe, "run", "--format", "json", "Test the buttons of the Calculator window that is open: work out 847 × 36 only by clicking its buttons with jester_act, never by typing and never with "
               "jester_calculate. Get a picture of the window first to see where the buttons are. At the end look at the display again and tell me exactly what it shows."]
        t0, tokens, tools, said, looks, wrong = time.monotonic(), 0, [], "", [], 0
        with tempfile.TemporaryFile("w+", encoding="utf-8") as out, tempfile.TemporaryFile("w+", encoding="utf-8") as err:
            run = subprocess.Popen(cmd, env=dict(os.environ), cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            self.until(lambda: run.poll() is not None, 90)
            if run.poll() is None:
                run.kill()
            out.seek(0)
            err.seek(0)
            for line in out:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                part = e.get("part") or {}
                if e.get("type") == "tool_use":
                    wrong += bool((part.get("state") or {}).get("error"))
                    tools.append(str(part.get("tool")).rpartition("jester_")[2])
                    looks += [1 for a in (part.get("state") or {}).get("attachments") or () if str(a.get("mime")).startswith("image/")]
                    if os.environ.get("SHOW"):
                        print(part.get("tool"), json.dumps((part.get("state") or {}).get("input"))[:700], "->", str((part.get("state") or {}).get("output") or (part.get("state") or {}).get("error"))[:500], file=sys.stderr, flush=True)
                elif e.get("type") == "text":
                    said = str(part.get("text"))
                elif e.get("type") == "step_finish":
                    tokens += int((part.get("tokens") or {}).get("input") or 0) + int(((part.get("tokens") or {}).get("cache") or {}).get("read") or 0)
            bad = err.read()[-300:]
        o = DesktopDevice().observe()
        shown = "30492" in "".join(c for e in o.elements for x in (e.name, e.value) for c in str(x or "") if c.isdigit()) if direct.calculator_in_front(o) else False
        self.row |= {"model": model, "ended": run.returncode, "seconds": round(time.monotonic() - t0, 1), "tools": " ".join(tools), "pictures_to_model": len(looks), "refused": wrong, "tokens_in": tokens,
                     "jester_has_a_model_key": 0, "display_right": int(shown), "answer_right": int("30492" in said.replace(",", "").replace(" ", "")),
                     "said": said[:200] or bad.replace("\n", " ")}

    def remove(self) -> None:
        before, _, _ = self.servers()
        self.click(self.card.manage_btn)
        self.click(self.card.panel.remove_btn)
        self.click(self.card.panel.remove_btn)
        self.quiet()
        after, mine, _ = self.servers()
        from jester_desktop import agent_home
        self.row |= {"others_kept": int(after == before), "entries": mine, "key_gone": int(not agent_home.key_of(self.client)), "said": self.card.note.text()[:200]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", action="append", default=[])
    ap.add_argument("--place", default="")
    ap.add_argument("--out", type=Path, default=Path("lab"))
    ap.add_argument("--clients", default="codex,claude-code,opencode,openclaw,cursor")
    ap.add_argument("--case", default="")
    ap.add_argument("--only", default="", help="only these homes: first, busy, twice, folder, sees")
    ap.add_argument("--real", default="", metavar="MODEL", help="only OpenCode with this model of OpenRouter; needs OPENROUTER_API_KEY and costs a few cents")
    args = ap.parse_args()
    if args.case:                                   # the inner process: one line of JSON, then it is gone
        case = None
        try:
            case = Case(args.clients)
            getattr(case, args.case)()
            row = case.row
        except Exception as e:  # noqa: BLE001 - a failed case is a result too
            row = {**(case.row if case else {}), "failed": f"{type(e).__name__}: {e}"[:300]}
        print("\nROW " + json.dumps(row), flush=True)
        if case and case.link:
            case.link.close()
        os._exit(0)
    args.out.mkdir(parents=True, exist_ok=True)
    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL) if sys.platform == "linux" and shutil.which("openbox") else None
    rows, lock = [], threading.Lock()

    def one(client: str) -> None:
        from jester_desktop import clients
        for home_of, cases in (("real", ("real",)),) if args.real else (("first", ("first", "restart")), ("busy", ("busy", "remove")), ("twice", ("twice",)), *((("folder", ("folder",)),) if client in ("codex", "claude-code") else ()), *((("sees", ("sees",)),) if client in ("claude-code", "opencode") else ())):
            if args.only and home_of not in args.only.split(","):
                continue
            home = Path(tempfile.mkdtemp(prefix=f"jester-{client}-")).resolve()
            codex = {}
            if sys.platform == "win32" and client == "codex":       # it asks Windows for the user's folder, not the environment
                codex = {"CODEX_HOME": str(home / ".codex")}
                (home / ".codex").mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "CODEX", "ANTHROPIC", "XDG_CONFIG", "XDG_DATA", "OPENCLAW", "OPENCODE", "OPENROUTER", "OPENAI"))}
            env |= {"HOME": str(home), "USERPROFILE": str(home), **codex, "JESTER_HOME": str(home / "jester"), "PYTHONFAULTHANDLER": "1", "OPENCODE_DISABLE_AUTOUPDATE": "1", "DISABLE_AUTOUPDATER": "1",
                    "PATH": os.pathsep.join([*map(str, args.bin), env["PATH"]])}
            if args.real:
                env |= {"LAB_MODEL": args.real, "LAB_MODEL_KEY": os.environ["OPENROUTER_API_KEY"]}
            if home_of in ("busy", "twice", "folder"):
                was = dict(os.environ)
                os.environ.update(HOME=str(home), USERPROFILE=str(home), **codex)
                with lock:
                    path = clients.config(client)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text({"busy": busy, "twice": twice, "folder": folder}[home_of](client), encoding="utf-8")
                os.environ.update({k: was[k] for k in ("HOME", "USERPROFILE") if k in was})
                os.environ.pop("CODEX_HOME", None)
            for case in cases:
                got = subprocess.run([sys.executable, __file__, "--case", case, "--clients", client], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=400)
                line = next((x for x in got.stdout.splitlines() if x.startswith("ROW ")), "")
                row = {"place": args.place, "client": client, "case": case, **(json.loads(line[4:]) if line else {"failed": f"ended with {got.returncode}: " + " ".join(x for x in got.stderr.split("\n") if "qt.qpa" not in x)[-1500:]})}
                row = {k: v.replace(str(home), "~") if isinstance(v, str) else v for k, v in row.items()}
                rows.append(row)
                print({k: v for k, v in row.items() if k != "place" and v != ""}, flush=True)
                if os.environ.get("SHOW"):
                    print("\n".join(x for x in got.stderr.split("\n") if "jester_" in x)[:6000], flush=True)
            shutil.rmtree(home, ignore_errors=True)
    for client in args.clients.split(","):          # one after the other: they share a screen
        found = any(shutil.which(x, path=os.pathsep.join([*args.bin, os.environ["PATH"]])) for x in __import__("jester_desktop.clients", fromlist=["x"]).CLIENTS[client].exes)
        if not found:
            rows.append({"place": args.place, "client": client, "case": "not installed here"})
            print(client, "is not installed here", flush=True)
            continue
        one(client)
    with open(args.out / "clients.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)
    if wm:
        wm.kill()
    return int(any("failed" in r for r in rows))


if __name__ == "__main__":
    if sys.platform == "darwin" and "--case" in sys.argv:       # where it was, if macOS ends it or it hangs
        import faulthandler
        import signal
        faulthandler.register(signal.SIGTRAP, all_threads=True, chain=True)
        faulthandler.dump_traceback_later(150, exit=True)
    sys.exit(main())
