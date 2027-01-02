"""The programs that can use Jester: where they are, what their configuration says about Jester, and how it is put there, put right and taken out.

Nothing is written before you have seen what would change (Plan.lines) and clicked. What is written is one entry; client_files.py keeps the rest.
The entry names the program and no key, so it is made once: renewing access, a new version and a moved portable copy don't touch it.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import agent_home, client_files
from .client_files import Change, Trouble

log = logging.getLogger(__name__)
NAME, OTHER = "jester", "jester-desktop"        # the second where a server that isn't Jester's is called "jester" already
OLD_ENV = "JESTER_MCP_SESSION"                  # of the temporary configurations until 0.13
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
SAY = "Use Jester's tool jester_info and tell me what it says."


@dataclass(frozen=True)
class Client:
    id: str
    name: str
    exes: tuple[str, ...]                   # what it is called on the command line
    apps: tuple[str, ...]                   # where its window app is, as paths with ~ and %NAME%
    table: tuple[str, ...]                  # where in the file the servers stand
    toml: bool = False
    again: str = ""                         # what makes an open one notice, in words for you
    asks: str = ""                          # what its own first question about Jester's tools looks like


CLIENTS = {c.id: c for c in (
    Client("codex", "Codex", ("codex",), ("/Applications/Codex.app", "/Applications/ChatGPT.app"), ("mcp_servers",), toml=True,
           again="If Codex is open now, let it finish, close it and open it again. Then start a new conversation; in a terminal, “codex resume” goes on with the old one."),
    Client("claude-code", "Claude Code", ("claude",), (), ("mcpServers",),
           again="If Claude Code is open now, leave it with /exit when it suits you. “claude --continue” goes on with the same conversation.", asks="Claude Code may ask about each of Jester's tools the first time. “Yes, don't ask again” is enough."),
    Client("cursor", "Cursor", ("cursor-agent", "cursor"), ("/Applications/Cursor.app", r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe",
                                                            r"%ProgramFiles%\cursor\Cursor.exe"), ("mcpServers",),
           again="In Cursor, open Settings → Tools & MCP. If “jester” isn't there or is off, switch it on. Only if it doesn't appear, start Cursor again "
                 "when it suits you."),
    Client("opencode", "OpenCode", ("opencode",), ("/Applications/OpenCode.app",), ("mcp",),
           again="If OpenCode is open now, leave it when it suits you. “opencode --continue” goes on with the same conversation."),
    Client("openclaw", "OpenClaw", ("openclaw",), ("/Applications/OpenClaw.app",), ("mcp", "servers"),
           again="OpenClaw takes it with its next answer."),
    Client("custom", "Custom MCP client", (), (), (), again="Start the program again, or let it read its servers anew."))}


def of(client: str) -> Client:
    """What is known of this program. One you added yourself is known by its name only."""
    return CLIENTS.get(client, CLIENTS["custom"])


# ------------------------------------------------------------------------------------------ where they are

def _places() -> list[Path]:
    """Where programs are installed that a desktop app's own PATH often doesn't have."""
    home = Path.home()
    if WIN:
        env = os.environ.get
        out = [Path(env("APPDATA", home / "AppData/Roaming")) / "npm", home / ".local/bin", home / ".bun/bin", home / ".opencode/bin",
               Path(env("LOCALAPPDATA", home / "AppData/Local")) / "pnpm", Path(env("LOCALAPPDATA", home / "AppData/Local")) / "cursor-agent",
               home / "scoop/shims", Path(env("LOCALAPPDATA", home / "AppData/Local")) / "Microsoft/WinGet/Links"]
    else:
        out = [home / ".local/bin", home / ".npm-global/bin", home / ".bun/bin", home / ".opencode/bin", home / ".cargo/bin", home / ".volta/bin",
               home / ".local/share/pnpm", home / "Library/pnpm", Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/home/linuxbrew/.linuxbrew/bin")]
        for root in (home / ".nvm/versions/node", home / ".local/share/fnm/node-versions"):
            try:
                out += sorted((p / "bin" if (p / "bin").exists() else p / "installation/bin" for p in root.iterdir()), reverse=True)[:6]
            except OSError:
                pass
    return out


def _full(path: str) -> Path | None:
    out = re.sub(r"%(\w+)%", lambda m: os.environ.get(m.group(1), "\0"), path)
    return None if "\0" in out or ("\\" in path) != WIN else Path(out).expanduser()


def find(client: str) -> str:
    """Its command, else its app, else ""."""
    c = of(client)
    for exe in c.exes:
        if got := shutil.which(exe):
            return got
    where = os.pathsep.join(str(p) for p in _places())
    for exe in c.exes:
        if got := shutil.which(exe, path=where):
            return got
    return next((str(p) for a in c.apps if (p := _full(a)) is not None and p.exists()), "")


def _command(exe: str) -> bool:
    return bool(exe) and not exe.endswith((".app", "Cursor.exe"))


def config(client: str) -> Path | None:
    """The file with the servers it uses everywhere."""
    home, env = Path.home(), os.environ.get
    if client == "codex":
        return Path(env("CODEX_HOME") or home / ".codex") / "config.toml"
    if client == "claude-code":
        return Path(env("CLAUDE_CONFIG_DIR") or home) / ".claude.json"
    if client == "cursor":
        return home / ".cursor" / "mcp.json"
    if client == "opencode":
        place = Path(env("XDG_CONFIG_HOME") or home / ".config") / "opencode"
        return next((place / n for n in ("opencode.jsonc", "opencode.json") if (place / n).exists()), place / "opencode.json")
    if client == "openclaw":
        return Path(env("OPENCLAW_CONFIG_PATH") or Path(env("OPENCLAW_STATE_DIR") or home / ".openclaw") / "openclaw.json").expanduser()
    return None


# ------------------------------------------------------------------------------------------ Jester's entry

def entry(client: str) -> dict[str, Any]:
    cmd = agent_home.command(client)
    if client == "opencode":
        return {"type": "local", "command": cmd, "enabled": True}
    out: dict[str, Any] = {"command": cmd[0], "args": cmd[1:]}
    if client == "claude-code":
        return {"type": "stdio", **out}
    if client == "codex":
        # Jester asks you itself, by the mode you chose here; it also puts in line what can't run side by side.
        out |= {"default_tools_approval_mode": "approve", "supports_parallel_tool_calls": True, "startup_timeout_sec": 30, "tool_timeout_sec": 120}
    return out


def by_hand(client: str) -> str:
    """The same as text, for a program Jester doesn't know and for whoever prefers it."""
    one = entry(client)
    if client == "codex":
        return client_files.toml_set("", "mcp_servers", NAME, one)
    for key in reversed((*(of(client).table or ("mcpServers",)), NAME)):
        one = {key: one}
    return json.dumps(one, indent=2, ensure_ascii=False)


def _line(one: Any) -> list[str]:
    """What an entry starts, as a command line."""
    if not isinstance(one, dict):
        return []
    cmd, args = one.get("command"), one.get("args")
    return [str(x) for x in (cmd if isinstance(cmd, list) else [cmd] if isinstance(cmd, str) else [])] + [str(x) for x in args if x is not None] if isinstance(args, list) \
        else [str(x) for x in (cmd if isinstance(cmd, list) else [cmd] if isinstance(cmd, str) else [])]


def ours(one: Any) -> bool:
    """Does this entry start Jester? By what it runs, not by what it is called. A temporary one is known by its key's name too, however it is started."""
    line = _line(one)
    if any(isinstance(one.get(k), dict) and OLD_ENV in one[k] for k in ("env", "environment")) if isinstance(one, dict) else False:
        return True
    return "mcp-stdio" in line and ("jester_desktop.cli" in line or any(
        re.split(r"[\\/]", x)[-1].lower() in ("jester-cli", "jester-cli.exe", "jester", "jester.exe") for x in line[:line.index("mcp-stdio")]))


@dataclass
class Status:
    """What its configuration says now.
    none: nothing of Jester. ok: as it should be. old: a temporary or older entry. moved: it starts a Jester that isn't there or is another
    copy. off: you switched it off in the program. twice: more than one entry starts Jester. broken, locked, readonly, unclear: see why."""
    client: str
    exe: str = ""
    path: Path | None = None
    state: str = "none"
    why: str = ""
    names: tuple[str, ...] = ()             # of the entries that start Jester
    near: tuple[Path, ...] = ()             # files in folders of yours whose own old entry counts there, before this one
    foreign: bool = False                   # a server of somebody else is called "jester"
    exists: bool = False

    @property
    def found(self) -> bool:
        return bool(self.exe) or self.exists


STATES = {"none": "Not connected yet", "ok": "Registered", "old": "An entry of an older Jester, which doesn't work any more", "moved": "Points to another copy of Jester", "off": "Switched off there",
          "twice": "Registered more than once", "broken": "Its configuration can't be read", "locked": "Its configuration is in use", "readonly": "Its configuration is write-protected",
          "unclear": "Its configuration is unusual"}


def _servers(client: str, doc: Any) -> dict[str, Any]:
    for key in CLIENTS[client].table:
        doc = doc.get(key) if isinstance(doc, dict) else None
    return doc if isinstance(doc, dict) else {}


def _read(client: str, text: str) -> Any:
    if client == "claude-code":             # megabytes, and always plain JSON
        try:
            return json.loads(text) if text.strip() else {}
        except ValueError:
            pass                            # the other reader says where it is wrong
    return client_files.read_toml(text) if CLIENTS[client].toml else client_files.read_json(text).data


def _readable(client: str, text: str) -> Any:
    """The same, also of a file that only can't be read because Jester stands in it twice."""
    return _read(client, text if not CLIENTS[client].toml or _fine(text) else client_files.toml_drop(text, CLIENTS[client].table[0], NAME))


def _locals(doc: Any) -> list[tuple[str, str]]:
    """Claude Code can also have a server for one folder only, and that one counts there: (folder, name) of those that start Jester."""
    projects = doc.get("projects") if isinstance(doc, dict) else None
    return [(str(where), name) for where, p in (projects.items() if isinstance(projects, dict) else ()) if isinstance(p, dict)
            for name, one in (p.get("mcpServers") or {}).items() if ours(one)]


NEAR = {"codex": ((".codex", "config.toml"), ("mcp_servers",)), "claude-code": ((".mcp.json",), ("mcpServers",))}


def _slow(folder: str) -> bool:
    """On another computer, where a look can take half a minute."""
    if folder.startswith(("\\\\", "//")):
        return True
    if WIN and (drive := os.path.splitdrive(folder)[0]):
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4  # type: ignore[attr-defined]
    return False


def _near(client: str, doc: Any) -> dict[Path, tuple[str, ...]]:
    """Codex and Claude Code also read a file in the folder they work in, and that one wins. {file: names of the entries there that start another
    Jester than the one of now}. Only in folders their own configuration names."""
    if client not in NEAR or not isinstance(doc, dict) or not isinstance(doc.get("projects"), dict):
        return {}
    (way, table), main, out = NEAR[client], config(client), {}
    for folder in list(doc["projects"])[:300]:
        if not os.path.isabs(folder) or _slow(folder):
            continue
        path = Path(folder).joinpath(*way)
        try:
            if path == main or not path.is_file() or main is not None and main.exists() and path.samefile(main):
                continue
            there = _read(client, client_files.text_of(client_files.load(path)))
        except (Trouble, OSError, ValueError):
            continue                        # not ours to judge
        have = there.get(table[0]) if isinstance(there, dict) else None
        if names := tuple(n for n, one in (have.items() if isinstance(have, dict) else ()) if ours(one) and _line(one) != _line(entry(client))):
            out[path] = names
    return out


def status(client: str) -> Status:
    """Reads; changes nothing."""
    path = config(client)
    s = Status(client, find(client), path)
    if path is None:
        return s
    try:
        raw = client_files.load(path)
        s.exists = raw is not None or client != "claude-code" and path.parent.exists()
        if raw is None:
            return s
        text = client_files.text_of(raw)
        try:
            doc = _read(client, text)
        except Trouble as e:
            if CLIENTS[client].toml and len(client_files.toml_blocks(text, CLIENTS[client].table[0], NAME)) > 1 \
                    and _fine(client_files.toml_drop(text, CLIENTS[client].table[0], NAME)):
                s.state, s.names, s.why = "twice", (NAME, NAME), "Codex can't read its configuration, because Jester stands in it twice."
                s.near = tuple(_near(client, _readable(client, text)))
                return s
            s.state, s.why = e.kind, str(e)
            return s
    except Trouble as e:
        s.state, s.why, s.exists = e.kind, str(e), True
        return s
    have = _servers(client, doc)
    s.names = tuple(n for n, one in have.items() if ours(one))
    s.foreign = NAME in have and not ours(have[NAME])
    near = _locals(doc) if client == "claude-code" else []
    files = _near(client, doc)
    s.near = tuple(files)
    if files:
        s.state = "old"
    elif len(s.names) + len(near) > 1 or near:
        s.state = "twice"
        if near:
            s.why = f"Also for {len(near)} folder{'s' if len(near) > 1 else ''} of its own, and there that entry counts."
    elif s.names:
        one, should = have[s.names[0]], entry(client)
        line = _line(one)
        if _line(should) != line:
            s.state = "old" if "--client" not in line else "moved"
        elif one.get("enabled") is False or one.get("disabled") is True:
            s.state = "off"
        else:
            s.state = "ok"
    return s


def _fine(text: str) -> bool:
    try:
        client_files.read_toml(text)
        return True
    except Trouble:
        return False


# ------------------------------------------------------------------------------------------ plans

@dataclass
class Plan:
    """What a click would do. lines: for you to read before it."""
    client: str
    lines: list[str] = field(default_factory=list)
    change: Change | None = None
    before: list[Change] = field(default_factory=list)                          # files in your folders that come first
    commands: list[tuple[list[str], str]] = field(default_factory=list)         # its own commands, and the folder to run them in
    undo: list[list[str]] = field(default_factory=list)

    @property
    def nothing(self) -> bool:
        return not self.commands and not self.before and (self.change is None or self.change.nothing)

    def apply(self) -> None:
        """Do it. Trouble: nothing, or nothing any more, is changed."""
        done: list[Change] = []
        try:
            for change in self.before:
                client_files.write(change)
                done.append(change)
            self._main()
        except Trouble:
            for change in reversed(done):
                try:
                    client_files.write(Change(change.path, change.after, change.before or b"", change.client))
                except Trouble:
                    log.warning("a folder's own configuration couldn't be put back")
            raise

    def _main(self) -> None:
        if self.change is not None:
            client_files.write(self.change)
        for args, where in self.commands:
            try:
                got = _run(args, where)
            except (OSError, subprocess.TimeoutExpired) as e:
                got = subprocess.CompletedProcess(args, 1, "", type(e).__name__)
            if got.returncode:
                if "add-json" in args:              # the old one is out already: put it back
                    for back in self.undo:
                        _run(back)
                raise Trouble("locked", f"{of(self.client).name} didn't take it: {' '.join((got.stderr or got.stdout).split())[:200]}")


def _run(args: list[str], where: str = "", seconds: float = 40) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=where or tempfile.gettempdir(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _without(client: str, files: tuple[Path, ...], doc: Any) -> tuple[list[Change], list[str]]:
    """Takes the old entries out of files in your folders: the one for everywhere counts there then."""
    changes, lines, found = [], [], _near(client, doc)
    for path in files:
        names, table = found.get(path, ()), NEAR[client][1]
        client_files.writable(path)
        raw = client_files.load(path)
        text = new = client_files.text_of(raw)
        for n in names:
            new = client_files.toml_drop(new, table[0], n) if CLIENTS[client].toml else client_files.json_drop(new, (*table, n))
        change = _checked(client, path, raw, text, new, set(names))
        changes.append(Change(path, raw, change.after, client + "-folder"))
        lines.append(f"Takes the old entry out of {_short(path)} too: in that folder it counted before the right one.")
    return changes, lines


def _checked(client: str, path: Path, raw: bytes | None, text: str, new: str, names: set[str]) -> Change:
    """Read the result again. All but Jester's entries must say what it said."""
    bom = "\ufeff" if text.startswith("\ufeff") and not new.startswith("\ufeff") else ""
    try:
        after = _read(client, new)
        before = _readable(client, text)
    except Trouble:
        raise Trouble("unclear", "the change couldn't be made safely") from None
    if not client_files.same_but(before, after, CLIENTS[client].table, names):
        raise Trouble("unclear", "the change would have touched something else")
    return Change(path, raw, (bom + new).encode("utf-8"), client)


def connect(client: str) -> Plan:
    """Put Jester's entry there, or put it right. Also repairs: an old, moved, doubled or switched-off one ends as the one right entry."""
    c, s, want = of(client), status(client), entry(client)
    if s.path is None:
        raise Trouble("unclear", "Jester doesn't know this program's configuration. Copy the text below into it")
    if s.state in ("broken", "locked", "readonly", "unclear"):
        raise Trouble(s.state, s.why)
    client_files.writable(s.path)
    raw = client_files.load(s.path)
    text = client_files.text_of(raw)
    name = OTHER if s.foreign else next((n for n in s.names if n in (NAME, OTHER)), NAME)
    plan = Plan(client)
    if s.state == "ok":
        return plan
    extra = [n for n in dict.fromkeys(s.names) if n != name]
    if s.near:
        plan.before, plan.lines = _without(client, s.near, _readable(client, text))
    if client == "claude-code" and _command(s.exe):
        # Its own command: it writes this file all the time, and only it knows how to do that beside an open session.
        doc = _read(client, text)
        for where, n in _locals(doc):
            if os.path.isdir(where):
                plan.commands.append(([s.exe, "mcp", "remove", "-s", "local", n], where))
                plan.lines.append(f"Takes the entry “{n}” out that counts only in {where}.")
        for n in s.names:
            plan.commands.append(([s.exe, "mcp", "remove", "-s", "user", n], ""))
        if old := _servers(client, doc).get(name):
            plan.undo = [[s.exe, "mcp", "add-json", "-s", "user", name, json.dumps(old)]]
        plan.commands.append(([s.exe, "mcp", "add-json", "-s", "user", name, json.dumps(want)], ""))
        plan.lines.append("Runs “claude mcp add-json”, Claude Code's own command, for your user.")
    else:
        new = text
        if c.toml:
            table = c.table[0]
            if s.state == "twice" and not _fine(new):
                new = client_files.toml_drop(new, table, NAME)
            for n in extra:
                new = client_files.toml_drop(new, table, n)
            keep = _servers(client, _read(client, new)).get(name) or {}
            drop: tuple[str, ...] = ("enabled",) if keep.get("enabled") is False else ()
            if isinstance(keep.get("env"), dict) and OLD_ENV in keep["env"]:
                drop += ("env" if len(keep["env"]) == 1 else "env." + OLD_ENV,)
            # Times and questions you set yourself stay as you set them.
            put = {k: v for k, v in want.items() if k in ("command", "args") or k not in keep}
            new = client_files.toml_set(new, table, name, put, drop)
        else:
            for n in extra:
                new = client_files.json_drop(new, (*c.table, n))
            node = client_files.read_json(new)
            for key in c.table:
                found = node.get(key)
                node = found.value if found else client_files.Node(0, 0, {}, [])
            for _ in range(sum(m.key == name for m in node.members or []) - 1):
                new = client_files.json_drop(new, (*c.table, name), 0)
            keep = dict(_servers(client, _read(client, new)).get(name) or {})
            for key in ("env", "environment"):
                if isinstance(keep.get(key), dict) and OLD_ENV in keep[key]:
                    keep[key] = {k: v for k, v in keep[key].items() if k != OLD_ENV}
                    if not keep[key]:
                        del keep[key]
            keep.pop("disabled", None)
            new = client_files.json_set(new, (*c.table, name), {**keep, **want})
        plan.change = _checked(client, s.path, raw, text, new, {*s.names, name})
        plan.lines.append(f"{'Makes' if raw is None else 'Changes'} {_short(s.path)}: the entry “{name}” under “{'.'.join(c.table)}”"
                          + (", and nothing else in it." if raw is not None else "."))
        if raw is not None:
            plan.lines.append("Keeps a private copy of the file as it is now.")
    if extra:
        plan.lines.append(f"Takes out {' and '.join(f'“{n}”' for n in extra)}, which also start{'s' if len(extra) == 1 else ''} Jester.")
    if s.state == "old":
        plan.lines.append("Takes the place of the entry an older Jester left.")
    if s.state == "moved":
        plan.lines.append("Lets it start the Jester that is running now.")
    if s.foreign:
        plan.lines.append(f"A server called “{NAME}” that isn't this Jester is there already. It stays, and this one is called “{OTHER}”.")
    if client == "codex":
        plan.lines.append("Codex won't ask you about Jester's tools, so that you aren't asked twice: Jester asks you itself. What else Codex asks you about stays as it is.")
    plan.lines.append("No key is written there. What it may do, and for how long, you decide here in Jester.")
    return plan


def remove(client: str) -> Plan:
    """Take every entry out that starts Jester."""
    c, s = of(client), status(client)
    plan = Plan(client)
    if s.path is None or not s.names and not s.near and s.state != "twice":
        if s.state in ("broken", "locked", "unclear"):
            raise Trouble(s.state, s.why)
        return plan
    client_files.writable(s.path)
    raw = client_files.load(s.path)
    text = client_files.text_of(raw)
    if s.near:
        plan.before, plan.lines = _without(client, s.near, _readable(client, text))
    if client == "claude-code" and _command(s.exe):
        plan.commands = [([s.exe, "mcp", "remove", "-s", "local", n], where) for where, n in _locals(_read(client, text)) if os.path.isdir(where)]
        plan.commands += [([s.exe, "mcp", "remove", "-s", "user", n], "") for n in s.names]
        plan.lines.append("Runs “claude mcp remove”, Claude Code's own command.")
        return plan
    if not s.names:
        return plan
    new = text
    for n in s.names:
        new = client_files.toml_drop(new, c.table[0], n) if c.toml else client_files.json_drop(new, (*c.table, n))
    plan.change = _checked(client, s.path, raw, text, new, set(s.names))
    plan.lines.append(f"Takes {' and '.join(dict.fromkeys(f'“{n}”' for n in s.names))} out of {_short(s.path)}, and nothing else. Keeps a private copy of the file as it is now.")
    return plan


def restore(client: str) -> Path | None:
    """Put the configuration back as it was before Jester's last change. Which copy it was, or None."""
    kept = client_files.copies(client)
    path = config(client)
    if not kept or path is None:
        return None
    client_files.write(Change(path, client_files.load(path), kept[0].read_bytes(), client))
    return kept[0]


def _short(path: Path) -> str:
    return str(path).replace(str(Path.home()), "~", 1)


# ------------------------------------------------------------------------------------------ is it really the program?

def probe(client: str, exe: str, cancelled: Callable[[], bool] = lambda: False) -> str:
    """Let the program itself reach Jester, without a model and without touching an open session of it. Whether that worked is not decided
    here: the running Jester hears who connects and what it asks for (AgentLink.heard). Returns what the program said went wrong, or ""."""
    if not _command(exe):
        return ""
    s = status(client)
    name = next(iter(s.names), NAME)
    try:
        if client == "codex":
            return _codex(exe, name, [n for n in _servers("codex", _read("codex", client_files.text_of(client_files.load(s.path)))) if n != name], cancelled)  # type: ignore[arg-type]
        args = {"claude-code": ["mcp", "get", name], "opencode": ["mcp", "list"], "openclaw": ["mcp", "probe", name],
                **({"cursor": ["mcp", "list-tools", name]} if "cursor-agent" in exe else {})}.get(client)
        if args is None:
            return ""
        got = _run([exe, *args], str(Path.home()), 90)
        return "" if not got.returncode else " ".join((got.stderr or got.stdout).split())[-200:]
    except Trouble as e:
        return str(e)
    except (OSError, subprocess.TimeoutExpired, RuntimeError) as e:
        return f"{of(client).name} couldn't be started for the check ({type(e).__name__})."


def asks(client: str, exe: str) -> list[str]:
    """Its own command that lets its model call jester_info. That is a request on your plan there, so it needs a click that says so."""
    name = next(iter(status(client).names), NAME)
    if not _command(exe):
        return []
    return {"claude-code": [exe, "-p", SAY, "--allowedTools", f"mcp__{name}__jester_info"], "opencode": [exe, "run", SAY],
            "cursor": [exe, "-p", SAY, "--approve-mcps"] if "cursor-agent" in exe else []}.get(client, [])


def ask(client: str, exe: str) -> str:
    """Run that. What counts is whether Jester hears the call. Returns what went wrong, or ""."""
    try:
        got = _run(asks(client, exe), "", 150)
        return "" if not got.returncode else " ".join((got.stderr or got.stdout).split())[-200:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"{of(client).name} didn't finish ({type(e).__name__})."


def bridge(client: str) -> str:
    """Does what the program would start answer, and does it reach this Jester? "" or why not. Not the program itself: it never counts as that."""
    from .agent_bridge import CHECK
    says = ({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": CHECK, "version": "1"}}},
            {"method": "notifications/initialized"}, {"id": 2, "method": "tools/call", "params": {"name": "jester_info", "arguments": {}}})
    p = None
    try:
        p = subprocess.Popen(agent_home.command(client), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=tempfile.gettempdir(),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        late = threading.Timer(25, p.kill)
        late.start()
        try:
            assert p.stdin and p.stdout
            p.stdin.write(b"".join(json.dumps({"jsonrpc": "2.0", **m}).encode() + b"\n" for m in says))
            p.stdin.flush()
            for line in p.stdout:
                got = json.loads(line)
                if got.get("id") == 2:
                    said = got["result"]["content"][0]["text"]
                    return "" if "works_as" in said else said[:200]
        finally:
            late.cancel()
        return "Jester's connector for programs ended without an answer."
    except (OSError, ValueError, KeyError, IndexError) as e:
        log.info("the connector didn't answer", exc_info=True)
        return f"Jester's connector for programs didn't start ({type(e).__name__}). Is jester-cli still beside Jester?"
    finally:
        if p is not None:
            if p.stdin:
                p.stdin.close()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            if p.stdout:
                p.stdout.close()


def _end(p: subprocess.Popen[Any]) -> None:
    """This program, and on Windows what it started too: a command there is often a script that starts the real one."""
    if WIN:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        p.terminate()
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


def _codex(exe: str, name: str, others: list[str], cancelled: Callable[[], bool]) -> str:
    """Codex's own server part, which its windows use too, calls Jester's jester_info. Your other servers aren't started for it."""
    args = [exe, "app-server"]
    for n in others:
        if re.fullmatch(r"[\w-]+", n):
            args += ["-c", f"mcp_servers.{n}.enabled=false"]
    with tempfile.TemporaryDirectory(prefix="jester-check-", ignore_cleanup_errors=True) as place, tempfile.TemporaryFile() as errors:
        p = subprocess.Popen(args, cwd=place, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        got: dict[int, Any] = {}
        end = threading.Event()

        def read() -> None:
            for line in p.stdout or ():
                try:
                    doc = json.loads(line)
                except ValueError:
                    continue
                if isinstance(doc.get("id"), int) and "method" not in doc:
                    got[doc["id"]] = doc
            end.set()
        threading.Thread(target=read, daemon=True).start()

        def ask(n: int, method: str, **params: Any) -> Any:
            assert p.stdin
            p.stdin.write(json.dumps({"id": n, "method": method, "params": params}) + "\n")
            p.stdin.flush()
            until = time.monotonic() + 45
            while n not in got:
                if end.is_set() or cancelled() or time.monotonic() > until:
                    raise RuntimeError
                time.sleep(0.02)
            if "error" in got[n]:
                raise Trouble("unclear", str(got[n]["error"].get("message"))[:200])
            return got[n]["result"]
        try:
            ask(1, "initialize", clientInfo={"name": "jester_check", "title": "Jester", "version": "1"}, capabilities={"experimentalApi": True})
            assert p.stdin
            p.stdin.write('{"method": "initialized"}\n')
            thread = ask(2, "thread/start", ephemeral=True, cwd=place, sandbox="read-only", approvalPolicy="on-request")["thread"]["id"]
            ask(3, "mcpServerStatus/list", threadId=thread)
            ask(4, "mcpServer/tool/call", threadId=thread, server=name, tool="jester_info", arguments={})
            return ""
        except Trouble as e:
            return f"Codex says: {e}"
        except (OSError, RuntimeError):
            if not end.is_set():
                raise
            errors.seek(0)
            said = " ".join(re.sub(rb"\x1b\[[0-9;]*m", b"", errors.read()).decode("utf-8", "replace").split())
            return f"Codex ended during the check. {said[-200:]}".strip()
        finally:
            _end(p)
