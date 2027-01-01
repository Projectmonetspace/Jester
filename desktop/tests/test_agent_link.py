"""Resident agent bridge with real piped subprocesses and disposable task targets."""
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox

from jester_core.loop import AgentControl, TaskResult
from jester_core.tools.mcp import Server
from jester_core.usage import UsageTracker
from jester_desktop import agent_link
from jester_desktop.agent_link import (CLIENTS, MAX_CLIENTS, MAX_UNPROVEN, SESSION_ENV, AgentLink, DesktopSession, _proof, command,
                                       private_text, snippet, start_command, steps)
from jester_desktop.app import ensure_qapp


def until(test):
    end = time.monotonic() + 12
    while not test():
        ensure_qapp().processEvents()
        time.sleep(0.005)
        assert time.monotonic() < end


class Runner:
    _cancel_epoch = 0
    cfg = SimpleNamespace(mode="act")
    background = SimpleNamespace(asking=False, _lanes=lambda: ())

    def __init__(self):
        self.actions = []

    def free(self):
        return True

    def cancel_external(self, control):
        control.stop()

    def start_external(self, task, epoch, callback, direct=None, agreed=frozenset(), **more):
        self.actions.append(task)
        self.more = more
        self.direct, self.agreed = direct, agreed
        self.finished = callback
        self.control = AgentControl()
        return self.control


@pytest.fixture
def link():
    app = ensure_qapp()
    server = AgentLink(Runner())
    server.enable()
    yield server
    server.disable()
    app.processEvents()


def test_examples_including_windows_path(monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(sys, "executable", str(Path("Test Folder") / "Jester.exe"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    args = command("test")
    assert args == [str(Path("Test Folder") / "jester-cli.exe"), "mcp-stdio", "--desktop-session", "test"]
    import tomllib
    assert tomllib.loads(snippet("Codex", "test", "sample"))["mcp_servers"]["jester"]["args"] == args[1:]
    assert json.loads(snippet("OpenCode", "test", "sample"))["mcp"]["jester"]["command"] == args
    assert json.loads(snippet("OpenClaw", "test", "sample"))["mcp"]["servers"]["jester"]["command"] == args[0]     # it refuses "mcpServers"
    for name in ("Claude Code", "Cursor"):
        assert json.loads(snippet(name, "test", "sample"))["mcpServers"]["jester"]["command"] == args[0]


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_every_client_has_its_steps(client, platform):
    said = steps(client, platform)
    assert said[0].startswith("Press Start session") and any("Jester asks you here" in s for s in said)
    assert ("~" in " ".join(said)) == (platform != "win32" and client in ("Codex", "Cursor", "OpenClaw"))


def test_start_commands():
    assert start_command("Claude Code", r"C:\Users\A B\c.json", True) == r'claude --mcp-config "C:\Users\A B\c.json" --allowedTools mcp__jester'
    assert start_command("Claude Code", r"C:\$a\it's.json", True) == r"claude --mcp-config 'C:\$a\it''s.json' --allowedTools mcp__jester"
    assert start_command("OpenCode", r"C:\c.json", True) == r'$env:OPENCODE_CONFIG="C:\c.json"; opencode'
    assert start_command("OpenCode", "/home/a b/c.json", False) == "OPENCODE_CONFIG='/home/a b/c.json' opencode"


def test_the_saved_configuration_is_private_and_goes_with_the_session(link):
    path = link.save("Claude Code")
    got = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["jester"]
    assert got["env"] == {"JESTER_MCP_SESSION": link.token} and link.address in got["args"]
    assert sys.platform == "win32" or path.stat().st_mode & 0o777 == 0o600
    assert link.token not in start_command("Claude Code", path)
    other = link.save("OpenCode")
    assert other.exists() and not path.exists()         # one at a time
    link.disable()
    assert not other.exists()


def task(s, text="Write a poem"):
    return s.call("jester_task", {"task": text})


def status(s, ticket):
    return s.call("jester_status", {"task_id": ticket["task_id"]})


def decide(link, yes):
    assert link.box
    link.box.done(int(QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No))


@pytest.mark.parametrize("share", [True, False])
def test_local_approval_and_result_review(link, share):
    s = DesktopSession(link)
    ticket = task(s, "Summarise my mail")
    assert not link.runner.actions
    assert not link.box.button(QMessageBox.StandardButton.Yes).isEnabled()
    decide(link, True)
    assert link.runner.actions == ["Summarise my mail"]
    link.runner.finished(TaskResult("a", "done", "Example", True, 2, UsageTracker()), False)
    until(lambda: s.state == "review")
    assert "summary" not in status(s, ticket) and "mail" in link.box.informativeText()
    decide(link, share)
    result = status(s, ticket)
    assert result["state"] == "done" and result["steps"] == 2 and result["calls"] == 0
    assert result.get("summary") == ("Example" if share else None)


def test_late_decision_busy_stopped_denied_and_revoke(link):
    s = DesktopSession(link)
    for bad in ("", "\n", "a" * 1001, [], "abc\u202eend"):
        with pytest.raises(ValueError):
            task(s, bad)
    link.runner.cfg = SimpleNamespace(mode="point")
    assert task(s)["state"] == "unavailable"
    link.runner.cfg.mode = "act"
    task(s)
    decide(link, False)
    assert s.state == "denied"
    t = task(s)
    link.runner._cancel_epoch += 1
    decide(link, True)
    assert s.state in ("denied", "cancelled") and not link.runner.actions
    with pytest.raises(ValueError):
        status(DesktopSession(link), t)
    task(s)
    decide(link, True)
    old = link.address
    link.disable()
    assert s.closed and link.runner.control.stopped
    assert link.enable() != old


def test_status_waits_for_the_end_while_other_messages_go_on(link, monkeypatch):
    """No sleeping by guess: the answer comes when the task is over. A client that goes takes its task with it, also while it waits."""
    import queue
    import threading
    monkeypatch.setattr(agent_link, "STATUS_S", 0.6)
    got = queue.Queue()
    p = subprocess.Popen(command(link.address), stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={**os.environ, SESSION_ENV: link.token})
    threading.Thread(target=lambda: [got.put(json.loads(line)) for line in p.stdout], daemon=True).start()

    def say(method, n=None, **params):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params, **({} if n is None else {"id": n})}).encode() + b"\n")
        p.stdin.flush()

    def ask(n, name, **args):
        say("tools/call", n, name=name, arguments=args)

    def session():
        return next(iter(link.peers.values()))

    def answer():
        until(lambda: not got.empty())
        reply = got.get()
        return reply["id"], reply["result"].get("structuredContent", {}).get("state")

    try:
        say("initialize", 1, protocolVersion="2025-11-25", capabilities={}, clientInfo={})
        say("notifications/initialized")
        assert answer() == (1, None)
        ask(2, "jester_task", task="Write a poem")
        assert answer() == (2, "pending")
        ticket = session().latest.id
        t0 = time.monotonic()
        ask(3, "jester_status", task_id=ticket)
        say("ping", 4)
        assert answer() == (4, None) and link.waiter.isActive()             # others don't wait for it
        assert answer() == (3, "pending") and time.monotonic() - t0 >= 0.6  # long enough: still not over
        assert not link.waiter.isActive()
        monkeypatch.setattr(agent_link, "STATUS_S", 30)
        ask(5, "jester_status", task_id=ticket)
        say("ping", 6)
        assert answer() == (6, None)
        say("notifications/cancelled", requestId=5)                         # asked for no longer: no answer
        until(lambda: not link.waiting)
        ask(7, "jester_status", task_id=ticket)
        ask(8, "jester_cancel", task_id=ticket)
        assert sorted([answer(), answer()]) == [(7, "cancelled"), (8, "cancelled")]
        ask(9, "jester_task", task="Write a poem")
        assert answer() == (9, "pending")
        decide(link, True)
        ask(10, "jester_status", task_id=session().latest.id)
        until(lambda: link.waiting)
        p.stdin.close()
        t0 = time.monotonic()
        until(lambda: link.pipe is None)
        assert time.monotonic() - t0 < 4 and link.runner.control.stopped and not link.waiting
        assert p.wait(5) == 0 and got.empty()
    finally:
        p.kill()
        p.wait()
        p.stdout.close()


def test_stdio_to_resident_and_disconnect(link, monkeypatch):
    monkeypatch.setattr(agent_link, "STATUS_S", 0.1)
    spec = json.loads(snippet("Custom MCP client", link.address, link.token))
    server = Server("jester", spec)
    with ThreadPoolExecutor(1) as pool:
        def request(fn, *args):
            future = pool.submit(fn, *args)
            until(future.done)
            return future.result()

        try:
            request(server.connect)
            assert server.state == "on", server.error
            tools = {t["name"]: t for t in server.raw_tools}
            def call(name, **kwargs):
                return json.loads(request(server.call, tools[name], kwargs))

            assert call("jester_info")["tasks"]
            # jester_start is only offered in the mode it is for, and the client hears of the change
            heard, pipe = [], link.pipe
            real = pipe.write
            monkeypatch.setattr(pipe, "write", lambda line: (heard.append(json.loads(line)["method"]) if b'"method"' in line else None, real(line))[1])
            assert "jester_start" in tools and next(iter(tools)) == "jester_calculate"
            link.set_policy("auto")
            assert set(tools) - {t["name"] for t in request(server._list)} == {"jester_start", "jester_finish"}
            link.set_policy("full", 15, ["files"])
            link.set_policy("ask")
            assert set(heard) == {"notifications/tools/list_changed"} and {t["name"] for t in request(server._list)} == set(tools) and len(heard) == 2
            t = call("jester_task", task="Write a poem")
            assert t["state"] == "pending"
            assert call("jester_cancel", task_id=t["task_id"])["state"] == "cancelled"
            assert not link.runner.actions and link.box is None
            t = call("jester_task", task="Write a poem")
            decide(link, True)
            assert call("jester_status", task_id=t["task_id"])["state"] == "running"
        finally:
            server.close()
        until(lambda: link.pipe is None)
        assert link.runner.control.stopped


def test_sanitized_preview_hides_editable_password_and_field_values():
    import io
    from PIL import Image
    from jester_core.datatypes import Observation, Element
    from jester_desktop.agent_preview import prepare
    obs = Observation("desktop", 200, 100, [
        Element(1, "button", (10, 10, 50, 30), name="OK", value="private"),
        Element(2, "button", (70, 10, 50, 30), name="password", password=True),
        Element(3, "text_field", (130, 10, 50, 30), value="private", editable=True),
    ], image=Image.new("RGB", (200, 100), "white"))
    payload, picture = prepare(obs, False)
    assert picture is None and payload["controls"] == [{"role": "button", "name": "OK", "enabled": True}]
    _, image = prepare(obs, True)
    png = Image.open(io.BytesIO(image))
    assert png.getpixel((80, 20)) == png.getpixel((140, 20)) == (0, 0, 0)
    assert png.getpixel((20, 20)) == (255, 255, 255)


def test_sharing_is_optional_and_rechecked_after_capture(link, monkeypatch):
    from jester_desktop import agent_preview
    import io
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (80, 40), "green").save(out, "PNG")
    link.runner.cfg = SimpleNamespace(mode="act", observation={}, safety={}, desktop={})
    s = DesktopSession(link)
    with pytest.raises(ValueError):
        s.call("jester_screenshot", {})
    link.preview = True
    link.runner.cfg.safety["blocked_apps"] = ["bank"]
    assert not link.allows("jester_inspect")
    link.runner.cfg.safety.clear()
    link.runner.cfg.observation["send_image"] = "never"
    assert link.allows("jester_inspect") and not link.allows("jester_screenshot")
    link.runner.cfg.observation.clear()
    monkeypatch.setattr(agent_preview, "capture", lambda *_: ({}, out.getvalue()))
    s.call("jester_screenshot", {})                                     # read here, and shown to you: the one question about it
    until(lambda: link.box)
    assert s.state == "review" and not s.latest.image
    link.runner.cfg.observation["send_image"] = "never"
    decide(link, True)
    assert s.state == "denied" and not s.latest.image
    link.runner.cfg.observation.clear()
    t = s.call("jester_screenshot", {})
    until(lambda: link.box)
    decide(link, True)
    s.ready = True
    query = dict(id=1, jsonrpc="2.0", method="tools/call",
                 params=dict(name="jester_status", arguments={"task_id": t["task_id"]}))
    result = s.rpc(query)["result"]
    assert result["structuredContent"]["state"] == "done"
    assert result["content"][1]["mimeType"] == "image/png"
    assert len(s.rpc(query)["result"]["content"]) == 1


def test_catalog_peer_disconnect_cannot_take_over_or_cancel_another_request(link):
    from PySide6.QtNetwork import QLocalSocket
    sockets = [QLocalSocket(), QLocalSocket()]
    for i, socket in enumerate(sockets, 1):
        socket.connectToServer(link.address)
        until(socket.canReadLine)
        from jester_desktop.agent_link import _proof
        nonce = b"1" * 64
        challenge = bytes(socket.readLine())[:-1]
        socket.write(nonce + _proof(link.token, b"relay", challenge + nonce) + b"\n")
        until(lambda: len(link.peers) == i)
    first, other = link.peers.values()
    ticket = task(first)
    assert other.call("jester_info", {})["tasks"]
    late = task(other)
    assert late["state"] == "queued" and late["position"] == 1             # its turn comes after the first
    for name in ("jester_status", "jester_cancel"):
        with pytest.raises(ValueError):
            other.call(name, {"task_id": ticket["task_id"]})
    sockets[1].abort()
    until(lambda: other.closed)
    assert first.state == "pending" and link.box
    decide(link, True)
    assert link.runner.actions == ["Write a poem"]
    link.expiry.start(1)
    until(lambda: first.closed)
    assert link.runner.control.stopped and not link.address and not link.peers


def test_stop_during_review_disallows_summary(link):
    s = DesktopSession(link)
    ticket = task(s, "Summarise my mail")
    decide(link, True)
    link.runner.finished(TaskResult("a", "done", "Example", True, 2, UsageTracker()), False)
    until(lambda: s.state == "review")
    link.runner._cancel_epoch += 1
    decide(link, True)
    assert "summary" not in status(s, ticket)


# ---------------------------------------------------------------- the key

PING = b'{"jsonrpc":"2.0","method":"ping","id":1}\n'


def relayed(address, key):
    """The real relay, as a client starts it: how it ended, what the client was sent and what it says on stderr."""
    import os
    import subprocess
    env = {k: v for k, v in os.environ.items() if k != SESSION_ENV}
    if key is not None:
        env[SESSION_ENV] = key
    cmd = command(address)
    assert not key or key not in " ".join(cmd)          # others on this computer can read a command line
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    with ThreadPoolExecutor(1) as pool:
        ended = pool.submit(proc.communicate, PING, 20)
        until(ended.done)
        out, err = ended.result()
    assert not key or key.encode() not in out + err
    return proc.returncode, out, err.decode()


def raw(link):
    """A program that found the address but has no key. Returns its socket and the challenge it was sent."""
    from PySide6.QtNetwork import QLocalSocket
    pipe = QLocalSocket()
    pipe.connectToServer(link.address)
    until(pipe.canReadLine)
    return pipe, bytes(pipe.readLine())[:-1]


def closed(pipe):
    from PySide6.QtNetwork import QLocalSocket
    return pipe.state() == QLocalSocket.LocalSocketState.UnconnectedState


def prove(link, pipe, challenge, key=None):
    nonce = b"1" * 64
    pipe.write(nonce + _proof(key or link.token, b"relay", challenge + nonce) + b"\n")


@pytest.mark.parametrize("key", [None, "", "abc" * 10, "z" * 64, "A" * 64])
def test_a_missing_or_malformed_key_never_reaches_jester(link, key):
    code, out, err = relayed(link.address, key)
    assert code == 2 and not out and "Copy configuration" in err
    assert not link.peers and not link.pending


def test_a_wrong_key_and_the_right_one(link):
    code, out, err = relayed(link.address, "0" * 64)
    assert code == 1 and not out and "didn't accept the key" in err
    until(lambda: not link.pending)
    assert not link.peers and not link._sessions()
    code, out, err = relayed(link.address, link.token)
    assert code == 0 and json.loads(out)["result"] == {} and not err


def test_an_ended_sessions_key_and_address_are_worth_nothing(link):
    address, key = link.address, link.token
    link.disable()
    code, out, err = relayed(address, key)
    assert code == 1 and not out and "has ended" in err
    link.enable()
    assert link.address != address and link.token != key
    code, out, err = relayed(link.address, key)          # the old key at the new address
    assert code == 1 and not out and not link.peers


@pytest.mark.parametrize("answer", [b"\n", b"x" * 128 + b"\n", b"0" * 128 + b"\n", b"0" * 5000, PING])
def test_nothing_is_answered_before_the_key_is_proven(link, answer):
    pipe, challenge = raw(link)
    assert len(challenge) == 64
    pipe.write(answer)
    until(lambda: closed(pipe))
    assert not bytes(pipe.readAll()) and not link.peers and not link.pending


def test_a_proof_cannot_be_used_again_or_turned_around(link):
    first, challenge = raw(link)
    nonce = b"1" * 64
    proof = nonce + _proof(link.token, b"relay", challenge + nonce) + b"\n"
    first.write(proof)
    until(first.canReadLine)
    assert bytes(first.readLine())[:-1] == _proof(link.token, b"desktop", challenge + nonce)
    other, fresh = raw(link)
    assert fresh != challenge
    other.write(proof)                                                                      # recorded from the first
    until(lambda: closed(other))
    other, fresh = raw(link)
    other.write(nonce + _proof(link.token, b"desktop", fresh + nonce) + b"\n")              # Jester's own kind of proof
    until(lambda: closed(other))
    assert len(link.peers) == 1


def test_programs_without_the_key_dont_take_a_clients_place(link):
    clients = []
    for n in range(MAX_CLIENTS - 1):
        pipe, challenge = raw(link)
        prove(link, pipe, challenge)
        until(lambda: len(link.peers) == n + 1)
        clients.append(pipe)
    waiting = [raw(link)[0] for _ in range(MAX_UNPROVEN - 1)]
    pipe, challenge = raw(link)                      # as many as may be waiting, this one with the key
    from PySide6.QtNetwork import QLocalSocket
    extra = QLocalSocket()
    extra.connectToServer(link.address)
    until(lambda: closed(extra))
    prove(link, pipe, challenge)
    until(lambda: len(link.peers) == MAX_CLIENTS)
    waiting[0].abort()                               # gone in the middle of it: its place is free again
    until(lambda: len(link.pending) == MAX_UNPROVEN - 2)
    late, challenge = raw(link)
    prove(link, late, challenge)                     # the key is right, but there is no place
    until(lambda: closed(late))
    assert len(link.peers) == MAX_CLIENTS and all(not s.closed for s in link.peers.values())


def test_who_never_proves_it_is_let_go(link, monkeypatch):
    from jester_desktop import agent_link
    monkeypatch.setattr(agent_link, "PROVE_MS", 30)
    pipe, _ = raw(link)
    until(lambda: closed(pipe))
    assert not link.pending


@pytest.mark.parametrize("by", [2 * 3600, -7200])
def test_the_hour_is_up_though_the_timer_stood_still(link, monkeypatch, by):
    """A laptop that slept: the timer didn't count, the clock did. Or somebody put the clock back."""
    from jester_desktop import agent_link
    pipe, challenge = raw(link)
    prove(link, pipe, challenge)
    until(lambda: len(link.peers) == 1)
    session, = link.peers.values()
    ticket = task(session)
    assert link.box
    now = time.time()
    monkeypatch.setattr(agent_link, "time", SimpleNamespace(time=lambda: now + by, monotonic=time.monotonic))
    pipe.write(PING)
    until(lambda: closed(pipe))
    assert not link.address and not link.token and session.closed and link.box is None
    assert not link.runner.actions and ticket["state"] == "pending"


def test_the_link_can_go_right_after_it_let_go_of_a_client():
    """In a process of its own: this used to crash it once Qt's loop ran again."""
    import subprocess
    from pathlib import Path
    code = (f"import sys; sys.path[:0] = [{str(Path(__file__).parent)!r}]\n"
            "from test_agent_link import *\n"
            "from PySide6.QtCore import QTimer\n"
            "app = ensure_qapp(); link = AgentLink(Runner()); link.enable()\n"
            "pipe, challenge = raw(link); prove(link, pipe, challenge); until(lambda: link.peers)\n"
            "def go():\n    global link\n    link.disable(); link = None\n"
            "QTimer.singleShot(0, go); QTimer.singleShot(300, app.quit); app.exec(); print('fine')\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stdout.split() == ["fine"], done.stderr


def test_a_corrected_clock_does_not_end_the_session(link, monkeypatch):
    from jester_desktop import agent_link
    now = time.time()
    monkeypatch.setattr(agent_link, "time", SimpleNamespace(time=lambda: now - 5, monotonic=time.monotonic))
    pipe, challenge = raw(link)
    prove(link, pipe, challenge)
    until(lambda: len(link.peers) == 1)
    assert link.address


def test_an_approval_after_the_hour_starts_nothing(link, monkeypatch):
    from jester_desktop import agent_link
    s = DesktopSession(link)
    task(s)
    now = time.time()
    monkeypatch.setattr(agent_link, "time", SimpleNamespace(time=lambda: now + 2 * 3600, monotonic=time.monotonic))
    decide(link, True)
    assert not link.runner.actions and s.closed and not link.address


def test_the_copied_key_is_marked_private():
    data = private_text("a key")
    assert data.text() == "a key"
    if sys.platform.startswith("linux"):
        assert bytes(data.data("x-kde-passwordManagerHint")) == b"secret"
    if sys.platform == "win32":
        kinds = " ".join(data.formats())
        assert "ExcludeClipboardContentFromMonitorProcessing" in kinds and "CanUploadToCloudClipboard" in kinds
