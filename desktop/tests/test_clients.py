"""Jester's entry in other programs' configurations: put in, put right, taken out, and nothing else touched. Files only; the real programs are in bench/clients_lab.py."""
import json
import os
import stat
import sys
import tomllib
from pathlib import Path

import pytest

from jester_desktop import agent_home, client_files, clients
from jester_desktop.client_files import Trouble, json_drop, json_set, read_json

CODEX = '''# my settings
model = "gpt-x"   # the good one

[mcp_servers.docs]   # mine
command = "npx"
args = ["-y", "docs"]

[mcp_servers.docs.env]
TOKEN = "t"

[tui]
theme = "dark"
'''
CURSOR = '''{
  // servers
  "mcpServers": {
    "docs": {"command": "npx", "args": ["-y", "docs"]}, // mine
    /* and */
    "other": {
      "url": "https://example.com/mcp"
    }
  },
  "more": [1, 2,],
}
'''
OPENCLAW = "{\n\t// JSON5\n\tagent: {model: 'x', n: +.5, h: 0xFF},\n\tmcp: {servers: {\n\t\tdocs: {command: 'npx'}\n\t}},\n}\n"
OPENCODE = '{\n    "$schema": "https://opencode.ai/config.json",\n    "theme": "x",\n    "mcp": {\n        "docs": {"type": "local", "command": ["npx"], "enabled": true}\n    }\n}'
START = {"codex": CODEX, "cursor": CURSOR, "openclaw": OPENCLAW, "opencode": OPENCODE}


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    for k in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "OPENCLAW_CONFIG_PATH", "OPENCLAW_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.setattr(clients, "find", lambda c: "")
    return h


def put(client, text):
    path = clients.config(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def without(client, path):
    """What the file says, without Jester."""
    doc = clients._read(client, path.read_text(encoding="utf-8"))
    return {k: v for k, v in clients._servers(client, doc).items() if not clients.ours(v)}, {k: v for k, v in doc.items() if k != clients.CLIENTS[client].table[0]}


@pytest.mark.parametrize("client", list(START))
def test_the_first_time_without_any_configuration(client, home):
    assert clients.status(client).state == "none" and not clients.status(client).found
    plan = clients.connect(client)
    assert plan.lines[0].startswith("Makes ~") and not clients.config(client).exists()          # only a plan
    plan.apply()
    path = clients.config(client)
    assert clients.status(client).state == "ok" and clients.connect(client).nothing
    assert sys.platform == "win32" or stat.S_IMODE(path.stat().st_mode) == 0o600
    one = clients._servers(client, clients._read(client, path.read_text()))["jester"]
    assert clients._line(one) == agent_home.command(client) and "env" not in one and "environment" not in one


@pytest.mark.parametrize("client", list(START))
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
@pytest.mark.parametrize("bom", ["", "\ufeff"])
def test_everything_else_stays_as_it_was(client, eol, bom):
    if bom and client == "codex":
        pytest.skip("Codex itself doesn't read a file with a byte order mark")
    text = bom + START[client].replace("\n", eol)
    path = put(client, text)
    before = without(client, path)
    clients.connect(client).apply()
    new = path.read_bytes().decode()
    assert without(client, path) == before and clients.status(client).state == "ok"
    assert ("\r\n" in new) is (eol == "\r\n") and new.count("\n") == new.count(eol) and new.startswith(bom)
    for remark in ("# the good one", "# mine", "// mine", "/* and */", "// JSON5", "'x', n: +.5"):
        assert (remark in new) is (remark in text)
    clients.remove(client).apply()
    assert path.read_bytes().decode() == text                                                   # to the letter
    assert [p.read_bytes().decode() for p in client_files.copies(client)][-1] == text


@pytest.mark.parametrize("text", ['{}', '{"a":1}', '{\n}\n', '{"mcpServers":{}}', '{"mcpServers":{},}', '{ /* x */ }', '{\n  // only this\n}', "", "\n", '{"a": {"b": [1]},}',
                                  '{"mcpServers": {"x": {"command": "y"}}}', '{"mcpServers": {"x": {"command": "y"},}}', '{\n\t"mcpServers": {\n\t\t"x": {} // last\n\t}\n}',
                                  '{\n  "a": "}{,\\"//",\n  "b": "ü😀"}', '{"mcpServers": {\n  "x": {}, // one\n  // two\n}}'])
def test_json_of_every_shape(text):
    new = json_set(text, ("mcpServers", "jester"), {"command": "j", "args": ["a", "b"]})
    doc = read_json(new).data
    assert doc["mcpServers"]["jester"] == {"command": "j", "args": ["a", "b"]}
    assert client_files.same_but(read_json(text).data, doc, ("mcpServers",), {"jester"})
    if "//" not in text and "/*" not in text and ",}" not in text:
        json.loads(new)                                     # a strict program still reads it
    gone = json_drop(new, ("mcpServers", "jester"))
    assert client_files.same_but(read_json(text).data, read_json(gone).data, ("mcpServers",), {"jester"}) and "jester" not in gone
    again = json_set(new, ("mcpServers", "jester"), {"command": "k"})
    assert read_json(again).data["mcpServers"]["jester"] == {"command": "k"}


@pytest.mark.parametrize("text", ['{"a": 1', '{"a" 1}', '{"a": 1 "b": 2}', '{"a": tru}', "[1]", '{"a": "x\n"}', '{"a": 1} x', "/* ", '{"a": \'x}', "{" + '"a":{' * 300])
def test_what_cant_be_read_is_left_alone(text):
    path = put("cursor", text)
    s = clients.status("cursor")
    assert s.state == "broken" and s.why
    for plan in (clients.connect, clients.remove):
        with pytest.raises(Trouble):
            plan("cursor")
    assert path.read_text() == text and not client_files.copies("cursor")


def test_a_broken_codex_configuration_says_where():
    path = put("codex", 'model = "x\n')
    s = clients.status("codex")
    assert s.state == "broken" and "line 1" in s.why
    with pytest.raises(Trouble):
        clients.connect("codex")
    assert path.read_text() == 'model = "x\n'


OLD = {"codex": '[mcp_servers.jester]\ncommand = "/x/jester-cli"\nargs = ["mcp-stdio", "--desktop-session", "jester-1"]\ndefault_tools_approval_mode = "prompt"\n'
                '[mcp_servers.jester.env]\nJESTER_MCP_SESSION = "old"\n',
       "cursor": '{"mcpServers": {"jester": {"command": "C:\\\\x\\\\jester-cli.exe", "args": ["mcp-stdio", "--desktop-session", "jester-1"], "env": {"JESTER_MCP_SESSION": "old", "MY": "1"}}}}'}


@pytest.mark.parametrize("client", list(OLD))
def test_a_temporary_entry_of_an_older_jester_is_put_right(client):
    path = put(client, CODEX + "\n" + OLD[client] if client == "codex" else OLD[client])
    assert clients.status(client).state == "old"
    plan = clients.connect(client)
    assert any("older Jester" in x for x in plan.lines)
    plan.apply()
    text = path.read_text()
    assert clients.status(client).state == "ok" and "JESTER_MCP_SESSION" not in text and "desktop-session" not in text
    if client == "codex":                                   # what you chose there yourself stays
        assert tomllib.loads(text)["mcp_servers"]["jester"]["default_tools_approval_mode"] == "prompt" and "# the good one" in text
    else:
        assert json.loads(text)["mcpServers"]["jester"]["env"] == {"MY": "1"}


def test_an_old_key_goes_and_what_else_stands_beside_it_stays():
    path = put("codex", OLD["codex"] + 'MINE = "1"   # keep\n')
    clients.connect("codex").apply()
    assert tomllib.loads(path.read_text())["mcp_servers"]["jester"]["env"] == {"MINE": "1"} and "# keep" in path.read_text()


def test_an_old_entry_is_known_however_it_is_started():
    key = {"env": {"JESTER_MCP_SESSION": "old"}}
    assert clients.ours({"command": "cmd", "args": ["/c", "C:\\x\\jester-cli.exe", "mcp-stdio"]}) and clients.ours({"command": "anything.bat", **key})
    assert not clients.ours({"command": "node", "args": ["mcp-stdio"]}) and not clients.ours({"command": "node", "args": ["mcp-stdio", "jester"]}) and not clients.ours("x")


@pytest.mark.parametrize("client", ["codex", "claude-code"])
def test_an_old_entry_in_a_folder_counts_first_and_goes_too(client, tmp_path, monkeypatch):
    """Codex and Claude Code read a file in the folder they work in, and it wins over the one for everywhere."""
    place = tmp_path / "work"
    place.mkdir()
    main = put(client, f'[projects.{json.dumps(str(place))}]\ntrust_level = "trusted"\n' if client == "codex" else json.dumps({"projects": {str(place): {}}}))
    clients.connect(client).apply()
    assert clients.status(client).state == "ok"
    near = place / (".codex/config.toml" if client == "codex" else ".mcp.json")
    near.parent.mkdir(exist_ok=True)
    near.write_text('# team\n' + OLD["codex"] if client == "codex" else '{"mcpServers": {"team": {"command": "t"}, "jester": {"command": "jester-cli", "args": ["mcp-stdio", "--desktop-session", "x"]}}}')
    before = near.read_bytes(), main.read_bytes()
    s = clients.status(client)
    assert s.state == "old" and s.near == (near,)
    plan = clients.connect(client)
    assert any("in that folder" in x for x in plan.lines)
    with monkeypatch.context() as m:                        # the second step fails: the first is taken back
        m.setattr(clients.Plan, "_main", lambda self: (_ for _ in ()).throw(Trouble("locked", "x")))
        with pytest.raises(Trouble):
            clients.connect(client).apply()
        assert (near.read_bytes(), main.read_bytes()) == before
    plan.apply()
    assert clients.status(client).state == "ok" and "jester" not in near.read_text() and ("# team" in near.read_text() or "team" in json.loads(near.read_text())["mcpServers"])
    near.write_bytes(before[0])
    clients.remove(client).apply()
    assert clients.status(client).state == "none" and "jester" not in near.read_text()


@pytest.mark.parametrize("client", list(START))
def test_jester_twice(client):
    path = put(client, START[client])
    clients.connect(client).apply()
    c, text = clients.CLIENTS[client], path.read_text()
    extra = {"command": ["/old/jester-cli", "mcp-stdio"]} if client == "opencode" else {"command": "/old/jester-cli", "args": ["mcp-stdio"]}
    path.write_text(client_files.toml_set(text, "mcp_servers", "Jester 2", extra) if c.toml else json_set(text, (*c.table, "Jester 2"), extra))
    s = clients.status(client)
    assert s.state == "twice" and set(s.names) == {"jester", "Jester 2"}
    plan = clients.connect(client)
    assert any("“Jester 2”" in x for x in plan.lines)
    plan.apply()
    assert clients.status(client).state == "ok" and "Jester 2" not in path.read_text()
    assert without(client, path) == without(client, put(client, START[client]))


def test_codex_with_the_same_table_twice_can_be_read_again():
    path = put("codex", CODEX)
    clients.connect("codex").apply()
    path.write_text(path.read_text() + "\n" + OLD["codex"] + "\n[last]\na = 1 # end\n")
    assert clients.status("codex").state == "twice"
    clients.connect("codex").apply()
    doc = tomllib.loads(path.read_text())
    assert clients.status("codex").state == "ok" and doc["last"] == {"a": 1} and doc["mcp_servers"]["docs"]["env"] == {"TOKEN": "t"} and "# end" in path.read_text()


def test_the_same_name_twice_in_json():
    put("cursor", '{"mcpServers": {"jester": {"command": "jester-cli", "args": ["mcp-stdio"]}, "x": {}, "jester": {"command": "jester-cli", "args": ["mcp-stdio"]}}}')
    clients.connect("cursor").apply()
    text = clients.config("cursor").read_text()
    assert text.count('"jester"') == 1 and json.loads(text)["mcpServers"]["x"] == {}


@pytest.mark.parametrize("client", list(START))
def test_a_server_of_somebody_else_called_jester_stays(client):
    c = clients.CLIENTS[client]
    one = {"command": ["jokes"]} if client == "opencode" else {"command": "jokes", "args": ["--all"]}
    path = put(client, client_files.toml_set(START[client], "mcp_servers", "jester", one) if c.toml else json_set(START[client], (*c.table, "jester"), one))
    before = path.read_text()
    assert clients.status(client).foreign
    clients.connect(client).apply()
    have = clients._servers(client, clients._read(client, path.read_text()))
    assert have["jester"] == one and clients.ours(have["jester-desktop"]) and clients.status(client).state == "ok" and clients.connect(client).nothing
    clients.remove(client).apply()
    assert path.read_text() == before


@pytest.mark.parametrize("client", list(START))
def test_moved_and_switched_off(client, monkeypatch):
    path = put(client, START[client])
    clients.connect(client).apply()
    real = agent_home.command
    monkeypatch.setattr(agent_home, "command", lambda c: ["/new place/jester-cli", *real(c)[-3 if "--at" not in real(c) else -5:]])
    assert clients.status(client).state == "moved"
    clients.connect(client).apply()
    assert clients.status(client).state == "ok" and "/new place/jester-cli" in path.read_text()
    if client in ("codex", "opencode"):
        text = path.read_text()
        path.write_text(text.replace("[mcp_servers.jester]\n", "[mcp_servers.jester]\nenabled = false\n") if client == "codex" else text.replace('"enabled": true\n', '"enabled": false\n'))
        assert clients.status(client).state == "off"
        clients.connect(client).apply()
        assert clients.status(client).state == "ok"


def test_servers_in_one_line_of_toml():
    path = put("codex", 'mcp_servers = { docs = { command = "npx" } }\n')
    clients.connect("codex").apply()
    doc = tomllib.loads(path.read_text())
    assert doc["mcp_servers"]["docs"] == {"command": "npx"} and clients.status("codex").state == "ok"


def test_something_else_in_the_place_of_the_servers():
    for client, text in (("codex", 'mcp_servers = 5\n'), ("cursor", '{"mcpServers": "none"}')):
        path = put(client, text)
        with pytest.raises(Trouble) as e:
            clients.connect(client)
        assert e.value.kind == "unclear" and path.read_text() == text


@pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "geteuid"), reason="modes of files")
def test_a_write_protected_file_stays_as_it_is():
    path = put("cursor", CURSOR)
    path.chmod(0o400)
    with pytest.raises(Trouble) as e:
        clients.connect("cursor")
    assert e.value.kind == "readonly" and path.read_text() == CURSOR


def test_changed_between_the_plan_and_the_click():
    path = put("cursor", CURSOR)
    plan = clients.connect("cursor")
    path.write_text(CURSOR.replace("docs", "papers"))
    with pytest.raises(Trouble) as e:
        plan.apply()
    assert e.value.kind == "changed" and "papers" in path.read_text() and "jester" not in path.read_text()
    assert [p.name for p in path.parent.iterdir()] == ["mcp.json"]


def test_a_file_in_use(monkeypatch):
    path = put("cursor", CURSOR)
    plan = clients.connect("cursor")
    monkeypatch.setattr(client_files.time, "sleep", lambda s: None)

    def held(a, b):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(client_files.os, "replace", held)
    with pytest.raises(Trouble) as e:
        plan.apply()
    assert e.value.kind == "locked" and path.read_text() == CURSOR and [p.name for p in path.parent.iterdir()] == ["mcp.json"]


@pytest.mark.skipif(sys.platform == "win32", reason="links need a right of their own there")
def test_a_link_to_your_own_collection_stays_one(tmp_path):
    real = tmp_path / "dotfiles.json"
    real.write_text(CURSOR)
    real.chmod(0o644)
    path = clients.config("cursor")
    path.parent.mkdir()
    path.symlink_to(real)
    clients.connect("cursor").apply()
    assert path.is_symlink() and "jester" in real.read_text() and stat.S_IMODE(real.stat().st_mode) == 0o644


def test_copies_are_private_few_and_can_be_put_back():
    path = put("cursor", CURSOR)
    for _ in range(4):
        clients.connect("cursor").apply()
        clients.remove("cursor").apply()
    kept = client_files.copies("cursor")
    assert len(kept) == client_files.KEEP and (sys.platform == "win32" or all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in kept))
    clients.connect("cursor").apply()
    with_it = path.read_text()
    assert clients.restore("cursor") and path.read_text() == CURSOR
    clients.restore("cursor")
    assert path.read_text() == with_it


CLAUDE = {"numStartups": 3, "mcpServers": {"docs": {"command": "npx"}}, "projects": {}}


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands in")
def test_claude_code_by_its_own_command(home, monkeypatch, tmp_path):
    """Its command is played here by a script that does what the real one does with the file; bench/clients_lab.py runs the real one."""
    exe = tmp_path / "claude"
    exe.write_text(f"#!{sys.executable}\n" + '''import json, os, pathlib, sys
p = pathlib.Path(os.environ["HOME"], ".claude.json"); d = json.loads(p.read_text()); a = sys.argv[1:]
scope, name = a[3], a[4]
s = d.setdefault("mcpServers", {}) if scope == "user" else d["projects"][os.getcwd()]["mcpServers"]
if a[1] == "remove":
    sys.exit(0 if s.pop(name, None) and not p.write_text(json.dumps(d)) is None else 1)
if name in s or os.environ.get("FAIL") and "--client" in a[5]: sys.exit("refused")
s[name] = json.loads(a[5]); p.write_text(json.dumps(d))
''')
    exe.chmod(0o755)
    monkeypatch.setattr(clients, "find", lambda c: str(exe))
    place = tmp_path / "project"
    place.mkdir()
    old = {"command": "jester-cli", "args": ["mcp-stdio", "--desktop-session", "x"], "env": {"JESTER_MCP_SESSION": "old"}}
    doc = {**CLAUDE, "mcpServers": {**CLAUDE["mcpServers"], "jester": old}, "projects": {str(place): {"mcpServers": {"jester": old}, "x": 1}}}
    path = put("claude-code", json.dumps(doc))
    assert clients.status("claude-code").state == "twice"
    monkeypatch.setenv("FAIL", "1")
    with pytest.raises(Trouble, match="refused"):
        clients.connect("claude-code").apply()
    assert json.loads(path.read_text())["mcpServers"]["jester"] == old             # put back
    monkeypatch.delenv("FAIL")
    clients.connect("claude-code").apply()
    got = json.loads(path.read_text())
    assert clients.status("claude-code").state == "ok" and got["numStartups"] == 3 and got["projects"] == {str(place): {"mcpServers": {}, "x": 1}}
    clients.remove("claude-code").apply()
    assert json.loads(path.read_text())["mcpServers"] == CLAUDE["mcpServers"]


def test_what_is_written_holds_nothing_secret():
    agent_home.make_key("codex")
    key = agent_home.key_of("codex")
    for client in clients.CLIENTS:
        text = clients.by_hand(client)
        assert key not in text and clients.OLD_ENV not in text
    assert "jester" in tomllib.loads(clients.by_hand("codex"))["mcp_servers"] and "jester" in json.loads(clients.by_hand("openclaw"))["mcp"]["servers"]


def test_what_starts_jester():
    for line, yes in ((["/a/jester-cli", "mcp-stdio"], True), ([r"C:\J\jester-cli.exe", "mcp-stdio", "--client", "x"], True), (["python", "-m", "jester_desktop.cli", "mcp-stdio"], True),
                      (["jester-cli", "run"], False), (["npx", "mcp-stdio"], False), (["node", "jester.js"], False)):
        assert clients.ours({"command": line[0], "args": line[1:]}) is yes and clients.ours({"command": line}) is yes, line
    assert not clients.ours(None) and not clients.ours({"url": "https://example.com"}) and not clients.ours({"command": None, "args": "mcp-stdio"})
