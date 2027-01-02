"""The programs you connected: their own bridge, their own key, and access for a time. With real piped processes where that matters."""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QMessageBox

from jester_core.loop import AgentControl, TaskResult
from jester_core.usage import UsageTracker
from jester_desktop import agent_bridge, agent_home, agent_link, agent_tools
from jester_desktop.agent_bridge import proof
from jester_desktop.agent_link import MAX_CLIENTS, MAX_UNPROVEN, AgentLink, DesktopSession
from jester_desktop.app import ensure_qapp


def until(test, limit=12):
    end = time.monotonic() + limit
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

    def stop(self):
        self._cancel_epoch += 1

    def cancel_external(self, control):
        control.stop()

    def start_external(self, task, epoch, callback, direct=None, agreed=frozenset(), **more):
        self.actions.append(task)
        self.more = more
        self.direct, self.agreed = direct, agreed
        self.finished = callback
        self.control = AgentControl()
        return self.control


def linked(runner, client="codex", run="hybrid", access=True, name=""):
    """A Jester with one program connected, as Tools does it. link.p is that program."""
    link = AgentLink(runner)
    link.p = link.connect_program(client, name)
    link.choose(link.p, run=run)
    if access:
        link.give(link.p)
    return link


def session(link, p=None):
    return DesktopSession(link, p or link.p)


@pytest.fixture
def link():
    app = ensure_qapp()
    server = linked(Runner())
    yield server
    server.close()
    app.processEvents()


def task(s, text="Write a poem"):
    return s.call("jester_task", {"task": text})


def status(s, ticket):
    return s.call("jester_status", {"task_id": ticket["task_id"]})


def decide(link, yes):
    assert link.box
    link.box.done(int(QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No))


class Client:
    """A program that starts the bridge by the command in its configuration, and talks to it as MCP says."""

    def __init__(self, client="codex", name="codex-mcp-client", env=None):
        self.cmd = agent_home.command(client)
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env or dict(os.environ))
        self.got, self.notes, self.answers, self.n = queue.Queue(), [], {}, 1
        threading.Thread(target=self._read, daemon=True).start()
        self.say("initialize", 1, protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": name, "version": "1.2"})
        self.hello = self.answer(1)
        self.say("notifications/initialized")

    def _read(self):
        for line in self.proc.stdout:
            doc = json.loads(line)
            if "id" in doc:
                self.answers[doc["id"]] = doc
            else:
                self.notes.append(doc["method"])

    def say(self, method, n=None, **params):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params, **({} if n is None else {"id": n})}).encode() + b"\n")
        self.proc.stdin.flush()

    def answer(self, n, limit=12):
        until(lambda: n in self.answers, limit)
        return self.answers.pop(n)

    def ask(self, method, **params):
        self.n += 1
        self.say(method, self.n, **params)
        return self.n

    def call(self, tool, **args):
        return self.answer(self.ask("tools/call", name=tool, arguments=args), 30)["result"]

    def tools(self):
        return [t["name"] for t in self.answer(self.ask("tools/list"))["result"]["tools"]]

    def close(self):
        self.proc.stdin.close()
        until(lambda: self.proc.poll() is not None)
        err = self.proc.stderr.read().decode()
        self.proc.stdout.close()
        self.proc.stderr.close()
        return self.proc.returncode, err

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def said(result):
    return result["content"][0]["text"]


# ---------------------------------------------------------------- one configuration, for good

def test_the_command_of_a_program_holds_no_secret_and_stays(link):
    key = agent_home.key_of("codex")
    first = agent_home.command("codex")
    assert "mcp-stdio" in first and first[first.index("--client") + 1] == "codex" and key and key not in " ".join(first) and link.address not in " ".join(first)
    link.take(link.p)
    link.give(link.p)
    link.new_key("codex")
    link.close()
    link._listen({})
    assert agent_home.command("codex") == first and agent_home.key_of("codex") != key
    assert key not in (agent_home.folder() / "programs.json").read_text()


def test_access_ends_and_is_renewed_and_jester_starts_again_while_the_program_stays_up(link):
    """The whole point: no new configuration, no restart of the program, whatever happens to Jester."""
    with Client() as c:
        assert c.hello["result"]["serverInfo"]["name"] == "Jester" and "mouse cursor" in c.hello["result"]["instructions"]
        until(lambda: link.here(link.p))
        assert link.p.last["name"] == "codex-mcp-client" and link.p.last["version"] == "1.2"
        assert "jester_task" in c.tools() and json.loads(said(c.call("jester_info")))["access"] == "on"
        # Access ends: the program stays connected, its call asks you, and your yes lets that same call through.
        link.take(link.p)
        assert json.loads(said(c.call("jester_info")))["access"] == "off"
        n = c.ask("tools/call", name="jester_calculate", arguments={"expression": "6*7"})
        until(lambda: link.box)
        assert "Codex wants to use Jester" in link.box.text() and n not in c.answers
        decide(link, True)
        assert c.answer(n)["result"]["structuredContent"]["summary"].endswith("42") and link.p.left_s > 3500
        # Jester is closed: a sentence that says so, at once.
        link.close()
        link.p.until = 0
        text = said(c.call("jester_calculate", expression="1+1"))
        if "was closed while" in text:              # it was asked in the same moment in which Jester went
            text = said(c.call("jester_calculate", expression="1+1"))
        assert "isn't running" in text
        assert "jester_open_app" in c.tools() and "jester_task" not in c.tools()
        # Jester is there again under another address, and the program hears of it.
        c.notes.clear()
        link._listen({})
        until(lambda: link.here(link.p))
        until(lambda: "notifications/tools/list_changed" in c.notes)
        link.give(link.p)
        assert said(c.call("jester_calculate", expression="2+3")).find("5") >= 0
        assert c.close() == (0, "")
    until(lambda: not link.here(link.p))


def test_the_bridge_starts_without_jester(monkeypatch):
    monkeypatch.setattr(agent_link, "KNOCK_S", 1)
    agent_home.make_key("codex")
    with Client() as c:
        assert "isn't running" in said(c.call("jester_open_app", app="Notepad")) and "no restart" in said(c.call("jester_info"))
        link = linked(Runner(), access=False)
        until(lambda: link.here(link.p))
        link.close()
        assert c.close()[0] == 0


def test_no_and_then_quiet(link):
    link.take(link.p)
    with Client() as c:
        until(lambda: link.here(link.p))
        n = c.ask("tools/call", name="jester_open_app", arguments={"app": "Notepad"})
        until(lambda: link.box)
        decide(link, False)
        assert "said no" in c.answer(n)["result"]["content"][0]["text"]
        assert "said no" in said(c.call("jester_open_app", app="Notepad")) and link.box is None and link.asked["access"] == 1
        link.give(link.p)                       # your own click counts at once
        n = c.ask("tools/call", name="jester_open_app", arguments={"app": "Notepad"})
        until(lambda: link.box)
        assert "Open Notepad" in link.box.text() and not link.runner.actions


def test_a_call_that_gets_no_answer_from_you_ends_by_itself(link, monkeypatch):
    monkeypatch.setattr(agent_link, "KNOCK_S", 0.3)
    link.take(link.p)
    with Client() as c:
        assert "Renew access" in said(c.call("jester_open_app", app="Notepad")) and link.box and not link.runner.actions
        decide(link, True)                      # late, but it holds for the next one
        assert link.on(link.p)


def test_jesters_own_test_neither_asks_you_nor_counts_as_the_program(link):
    link.take(link.p)
    with Client(name=agent_bridge.CHECK) as c:
        assert json.loads(said(c.call("jester_info")))["access"] == "off"
        assert "Renew access" in said(c.call("jester_open_app", app="Notepad"))
        assert link.box is None and not link.p.last and not link.here(link.p) and link.peers


def test_another_program_under_this_name_is_noticed(link):
    with Client(name="some-other-agent") as c:
        c.tools()
        until(lambda: link.p.unlike)
        assert link.p.unlike == "some-other-agent" and not link.p.last


def test_each_program_has_its_own_access_mode_and_key(link):
    other = link.connect_program("claude-code")
    assert agent_home.key_of("codex") != agent_home.key_of("claude-code")
    link.set_policy(link.p, "auto")
    a, b = session(link), session(link, other)
    assert link.current(link.p) == "auto" and link.current(other) == "ask" and not link.on(other)
    with pytest.raises(ValueError, match="Renew access"):
        b.call("jester_open_app", {"app": "Notepad"})
    assert a.call("jester_open_app", {"app": "Notepad"})["state"] == "running"
    link.give(other)
    link.take(link.p)                           # ends what the one had running, and nothing of the other
    assert link.runner.control.stopped and link.on(other) and b.call("jester_open_app", {"app": "Notepad"})["state"] == "pending"
    with pytest.raises(ValueError, match="ended"):
        a.call("jester_status", {"task_id": a.latest.id})


def test_removing_a_program_takes_its_key_and_its_connection(link):
    with Client() as c:
        until(lambda: link.here(link.p))
        link.remove_program("codex")
        until(lambda: not link.peers)
        assert not link.address and not agent_home.desktop() and not agent_home.key_of("codex") and not agent_home.programs()
        assert c.call("jester_info")["isError"]
        assert not [f for f in agent_home.folder().iterdir() if f.name.startswith("key-")]


def test_choices_are_kept_and_full_access_is_not():
    link = linked(Runner(), run="direct")
    link.choose(link.p, share="after", whole=True)
    link.set_policy(link.p, "auto")
    link.set_policy(link.p, "full", 15, ["apps"])
    link.close()
    again = AgentLink(Runner())
    p = again.programs["codex"]
    assert (p.run, p.share, p.whole, p.mode, p.name) == ("direct", "after", True, "auto", "Codex") and not again.on(p) and p.trust is None
    agent_home.remember("codex", run="nonsense", share=5, mode="full")      # somebody edited the file
    p = AgentLink(Runner()).programs["codex"]
    assert (p.run, p.share, p.mode) == ("direct", "off", "ask")


def test_renewing_does_not_bring_back_full_access(link):
    link.set_policy(link.p, "full", 15, ["apps"])
    assert link.current(link.p) == "full"
    link.give(link.p)
    assert link.current(link.p) == "ask" and link.p.trust is None


# ---------------------------------------------------------------- how it works: who thinks

def test_the_three_ways_offer_different_tools(link):
    names = {}
    for run in agent_tools.RUNS:
        link.choose(link.p, run=run, share="demand")
        names[run] = [t["name"] for t in session(link).tools()]
    assert "jester_task" not in names["direct"] and "jester_act" in names["direct"] and "jester_open_app" in names["direct"]
    assert "jester_task" in names["hybrid"] and "jester_act" in names["hybrid"]
    assert "jester_task" in names["agent"] and "jester_act" not in names["agent"] and "jester_open_app" not in names["agent"]
    link.choose(link.p, run="direct", share="off")
    assert not {"jester_act", "jester_observe", "jester_page"} & {t["name"] for t in session(link).tools()}


def test_direct_control_never_reaches_a_model(link):
    link.choose(link.p, run="direct")
    s = session(link)
    got = task(s)
    assert got["state"] == "unavailable" and "Direct Control" in got["reason"] and not link.runner.actions and not s.tickets
    assert s.call("jester_info", {})["tasks"] is False
    link.choose(link.p, run="agent")
    assert s.call("jester_open_app", {"app": "Notepad"})["state"] == "unavailable"


def test_it_is_told_that_it_can_see_and_has_a_cursor(link):
    """A real user had to write "use the cursor" and "use the live view" into every request."""
    first = agent_tools.HOW[:512]                       # Codex decides by these
    assert all(w in first for w in ("see", "screen", "mouse cursor", "keyboard", "jester_observe", "jester_act", "live view", "do it yourself")) and "\n" in first
    assert "show_desktop" in agent_tools.HOW and "never write their data" in agent_tools.HOW and len(agent_tools.HOW) < 2200
    tools = {t["name"]: t["description"] for t in agent_tools.offered("direct", "live", False, False)}
    assert "cursor" in tools["jester_act"] and "live view" in tools["jester_observe"]


def test_info_says_what_it_can_do_now_and_how(link):
    s = session(link)

    def how(**chosen):
        link.choose(link.p, **chosen)
        return s.call("jester_info", {})["how"]
    got = how(run="direct", share="live", whole=True)
    assert "live view" in got and "mouse cursor" in got and "area: screen" in got and "jester_task" not in got
    got = how(share="demand", whole=False)
    assert "live view" not in got and "not the rest of the screen" in got and "jester_act" in got
    got = how(share="off")
    assert "can't see" in got and "External agents" in got and "jester_observe" not in got and "jester_act" not in got
    got = how(run="agent", share="off")
    assert "jester_task" in got and "jester_act" not in got
    for run, share in (("agent", "off"), ("direct", "off"), ("direct", "demand")):      # a real Codex kept its old list after an update, and gave up
        assert "start a new conversation" in how(run=run, share=share)
    link.take(link.p)
    assert s.call("jester_info", {})["how"] == agent_link.OFF


# ---------------------------------------------------------------- whole tasks

@pytest.mark.parametrize("share", [True, False])
def test_local_approval_and_result_review(link, share):
    s = session(link)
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
    s = session(link)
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
        status(session(link), t)
    task(s)
    decide(link, True)
    old = link.address
    link.close()
    assert s.closed and link.runner.control.stopped
    link._listen({})
    assert link.address and link.address != old


def test_status_waits_for_the_end_while_other_messages_go_on(link, monkeypatch):
    """No sleeping by guess: the answer comes when the task is over. A client that goes takes its task with it, also while it waits."""
    monkeypatch.setattr(agent_link, "STATUS_S", 0.6)
    with Client() as c:
        until(lambda: link.here(link.p))
        ticket = c.call("jester_task", task="Write a poem")["structuredContent"]
        assert ticket["state"] == "pending"
        t0 = time.monotonic()
        n = c.ask("tools/call", name="jester_status", arguments={"task_id": ticket["task_id"]})
        assert c.answer(c.ask("tools/list")) and n not in c.answers and link.waiter.isActive()
        assert c.answer(n)["result"]["structuredContent"]["state"] == "pending" and time.monotonic() - t0 >= 0.6
        assert not link.waiter.isActive()
        monkeypatch.setattr(agent_link, "STATUS_S", 30)
        n = c.ask("tools/call", name="jester_status", arguments={"task_id": ticket["task_id"]})
        until(lambda: link.waiting)
        c.say("notifications/cancelled", requestId=n)                       # asked for no longer: no answer
        until(lambda: not link.waiting)
        assert c.call("jester_cancel", task_id=ticket["task_id"])["structuredContent"]["state"] == "cancelled" and n not in c.answers
        t = c.call("jester_task", task="Write a poem")["structuredContent"]
        decide(link, True)
        c.ask("tools/call", name="jester_status", arguments={"task_id": t["task_id"]})
        until(lambda: link.waiting)
        c.proc.stdin.close()
        t0 = time.monotonic()
        until(lambda: not link.peers)
        assert time.monotonic() - t0 < 4 and link.runner.control.stopped and not link.waiting
        until(lambda: c.proc.poll() == 0)


def test_the_client_hears_when_its_tools_change(link):
    with Client() as c:
        until(lambda: link.here(link.p))
        before = c.tools()
        assert "jester_start" in before and before[0] == "jester_calculate"
        c.notes.clear()
        link.set_policy(link.p, "auto")
        until(lambda: c.notes)
        assert set(before) - set(c.tools()) == {"jester_start", "jester_finish"}
        link.choose(link.p, run="direct")
        assert "jester_task" not in c.tools()


def test_a_peer_cannot_take_over_or_cancel_another_request(link):
    with Client() as a, Client() as b:
        until(lambda: len(link.here(link.p)) == 2)
        ticket = a.call("jester_task", task="Write a poem")["structuredContent"]
        late = b.call("jester_task", task="Write a poem")["structuredContent"]
        assert late["state"] == "queued" and late["position"] == 1          # its turn comes after the first
        for name in ("jester_status", "jester_cancel"):
            assert b.call(name, task_id=ticket["task_id"])["isError"]
        b.close()
        until(lambda: len(link.peers) == 1)
        first, = link.peers.values()
        assert first.state == "pending" and link.box
        decide(link, True)
        assert link.runner.actions == ["Write a poem"]
        link.p.until = time.monotonic()
        link._ended()                           # its time is up: what runs ends, and the connection stays
        assert link.runner.control.stopped and not link.on(link.p) and not first.closed


def test_stop_during_review_disallows_summary(link):
    s = session(link)
    ticket = task(s, "Summarise my mail")
    decide(link, True)
    link.runner.finished(TaskResult("a", "done", "Example", True, 2, UsageTracker()), False)
    until(lambda: s.state == "review")
    link.runner._cancel_epoch += 1
    decide(link, True)
    assert "summary" not in status(s, ticket)


# ---------------------------------------------------------------- the key

PING = b'{"jsonrpc":"2.0","method":"ping","id":1}\n'


def raw(link):
    """A program that found the address but has no key. Returns its socket and the challenge it was sent."""
    pipe = QLocalSocket()
    pipe.connectToServer(link.address)
    until(pipe.canReadLine)
    return pipe, bytes(pipe.readLine())[:-1]


def closed(pipe):
    return pipe.state() == QLocalSocket.LocalSocketState.UnconnectedState


def prove(link, pipe, challenge, key=None, client="codex", role=b"bridge"):
    nonce = b"1" * 64
    line = b"2 " + client.encode() + b" " + nonce + proof(key or link.keys[client], role, client, challenge + nonce) + b"\n"
    pipe.write(line)
    return line


def test_a_wrong_key_is_not_let_in_and_repair_helps_without_a_restart(link):
    path = agent_home.folder() / "key-codex"
    right = path.read_text()
    agent_home.write(path, "0" * 64)
    with Client() as c:
        assert "Repair" in said(c.call("jester_info")) and not link.peers
        agent_home.write(path, right)
        assert json.loads(said(c.call("jester_info")))["access"] == "on"
        link.new_key("codex")
        assert json.loads(said(c.call("jester_info")))["access"] == "on" and agent_home.key_of("codex") != right
        code, err = c.close()
        assert code == 0 and right not in err


def test_no_key_at_all(link):
    (agent_home.folder() / "key-codex").unlink()
    with Client() as c:
        assert "no key" in said(c.call("jester_info"))


@pytest.mark.parametrize("answer", [b"\n", b"x" * 128 + b"\n", b"2 codex " + b"0" * 128 + b"\n", b"2 nobody " + b"0" * 128 + b"\n", b"0" * 5000, PING])
def test_nothing_is_answered_before_the_key_is_proven(link, answer):
    pipe, challenge = raw(link)
    assert len(challenge) == 64
    pipe.write(answer)
    until(lambda: closed(pipe))
    assert not bytes(pipe.readAll()) and not link.peers and not link.pending


def test_a_proof_cannot_be_used_again_turned_around_or_used_for_another_program(link):
    link.connect_program("cursor")
    first, challenge = raw(link)
    line = prove(link, first, challenge)
    until(first.canReadLine)
    assert bytes(first.readLine())[:-1] == proof(link.keys["codex"], b"desktop", "codex", challenge + b"1" * 64)
    other, fresh = raw(link)
    assert fresh != challenge
    other.write(line)                                                       # recorded from the first
    until(lambda: closed(other))
    other, fresh = raw(link)
    prove(link, other, fresh, role=b"desktop")                              # Jester's own kind of proof
    until(lambda: closed(other))
    other, fresh = raw(link)
    prove(link, other, fresh, key=link.keys["codex"], client="cursor")      # one program's key for another's place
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
    extra = QLocalSocket()
    extra.connectToServer(link.address)
    until(lambda: closed(extra))
    prove(link, pipe, challenge)
    until(lambda: len(link.peers) == MAX_CLIENTS)
    waiting[0].abort()                               # gone in the middle of it: its place is free again
    until(lambda: len(link.pending) == MAX_UNPROVEN - 2)
    late, challenge = raw(link)
    prove(link, late, challenge)                     # the key is right, but there is no place, and that is said
    until(lambda: closed(late))
    assert bytes(late.readAll()) == b"full\n"
    assert len(link.peers) == MAX_CLIENTS and all(not s.closed for s in link.peers.values())
    with Client() as c:
        assert "as many connections" in said(c.call("jester_info"))


def test_who_never_proves_it_is_let_go(link, monkeypatch):
    monkeypatch.setattr(agent_link, "PROVE_MS", 30)
    pipe, _ = raw(link)
    until(lambda: closed(pipe))
    assert not link.pending


@pytest.mark.parametrize("by", [2 * 3600, -7200])
def test_its_time_is_up_though_the_timer_stood_still(link, monkeypatch, by):
    """A laptop that slept: the timer didn't count, the clock did. Or somebody put the clock back."""
    s = session(link)
    ticket = task(s)
    assert link.box
    now = time.time()
    monkeypatch.setattr(agent_link, "time", SimpleNamespace(time=lambda: now + by, monotonic=time.monotonic))
    with pytest.raises(ValueError):
        s.call("jester_open_app", {"app": "Notepad"})
    assert not link.on(link.p) and link.box is None and link.address
    assert not link.runner.actions and ticket["state"] == "pending"


def test_a_corrected_clock_does_not_end_it(link, monkeypatch):
    now = time.time()
    monkeypatch.setattr(agent_link, "time", SimpleNamespace(time=lambda: now - 5, monotonic=time.monotonic))
    assert link.on(link.p)


def test_an_approval_after_its_time_starts_nothing(link, monkeypatch):
    s = session(link)
    task(s)
    now = time.time()
    monkeypatch.setattr(agent_link, "time", SimpleNamespace(time=lambda: now + 2 * 3600, monotonic=time.monotonic))
    decide(link, True)
    assert not link.runner.actions and not link.on(link.p)


def test_the_link_can_go_right_after_it_let_go_of_a_client():
    """In a process of its own: this used to crash it once Qt's loop ran again."""
    from pathlib import Path
    code = (f"import sys; sys.path[:0] = [{str(Path(__file__).parent)!r}]\n"
            "from test_agent_link import *\n"
            "from PySide6.QtCore import QTimer\n"
            "agent_home._keychain = lambda: 1/0\n"
            "app = ensure_qapp(); link = linked(Runner())\n"
            "pipe, challenge = raw(link); prove(link, pipe, challenge); until(lambda: link.peers)\n"
            "def go():\n    global link\n    link.close(); link = None\n"
            "QTimer.singleShot(0, go); QTimer.singleShot(300, app.quit); app.exec(); print('fine')\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stdout.split() == ["fine"], done.stderr


def test_an_old_temporary_configuration_says_what_to_do():
    """It answers like a server: a program only passes on that one failed, and its model then sends people into the configuration file."""
    says = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}},
            {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"}, {"id": 3, "method": "tools/call", "params": {"name": "jester_info", "arguments": {}}},
            {"id": 4, "method": "tools/call", "params": {"name": "jester_open", "arguments": {"app": "x"}}}]
    done = subprocess.run([sys.executable, "-m", "jester_desktop.cli", "mcp-stdio", "--desktop-session", "jester-x"], capture_output=True, text=True, encoding="utf-8", timeout=60,
                          input="".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in says), env={**os.environ, "PYTHONUTF8": "1"})
    first, tools, *calls = [json.loads(x)["result"] for x in done.stdout.splitlines()]
    assert "Replace old entry" in done.stderr and "Replace old entry" in first["instructions"] and [t["name"] for t in tools["tools"]] == ["jester_info"]
    assert len(calls) == 2 and all(c["isError"] and "Replace old entry" in c["content"][0]["text"] for c in calls)


# ---------------------------------------------------------------- keys on disk, and the path that stays

def test_a_key_without_a_keychain_is_a_private_file():
    agent_home.make_key("codex")
    path = agent_home.folder() / "key-codex"
    assert agent_home.KEY.fullmatch(path.read_text()) and (sys.platform == "win32" or path.stat().st_mode & 0o777 == 0o600)
    assert agent_home.programs()["codex"]["kept"] == "file"


def test_a_key_in_the_keychain_is_nowhere_else(monkeypatch):
    box = {}
    chain = SimpleNamespace(set_password=lambda s, n, v: box.__setitem__((s, n), v), get_password=lambda s, n: box.get((s, n)),
                            delete_password=lambda s, n: box.pop((s, n)))
    monkeypatch.setattr(agent_home, "_keychain", lambda: chain)
    agent_home.make_key("codex")
    first = agent_home.key_of("codex")
    assert list(box.values()) == [first] and [f.name for f in agent_home.folder().iterdir()] == ["programs.json"]
    agent_home.make_key("codex")
    assert len(box) == 1 and agent_home.key_of("codex") != first
    agent_home.forget("codex")
    assert not box


@pytest.mark.skipif(sys.platform == "win32", reason="links are junctions there; the packaged app is checked on Windows")
def test_the_packaged_app_moves_and_the_command_stays(monkeypatch, tmp_path):
    for n in ("one", "two"):
        (tmp_path / n).mkdir()
        (tmp_path / n / "jester-cli").write_text(n)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "one" / "Jester"))
    assert agent_home.point() == "new"
    first = agent_home.command("codex")
    assert open(first[0]).read() == "one"
    monkeypatch.setattr(sys, "executable", str(tmp_path / "two" / "Jester"))
    assert agent_home.command("codex")[0] == str(tmp_path / "two" / "jester-cli")       # until the link is set right
    assert agent_home.point() == "moved" and agent_home.command("codex") == first and open(first[0]).read() == "two"
    assert agent_home.point() == ""


def test_uninstalling_takes_out_the_entries_and_ends_the_bridges_but_nothing_else(link, tmp_path, monkeypatch, capsys):
    """What the Windows uninstaller runs. The program that started the bridge only hears that this one server is gone."""
    from jester_desktop import cli, clients
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    clients.connect("codex").apply()
    path = clients.config("codex")
    path.write_text("# mine\nmodel = 'x'\n" + path.read_text(encoding="utf-8") + "\n[mcp_servers.other]\ncommand = 'node'\n", encoding="utf-8")
    c = Client()
    until(lambda: link.here(link.p))
    assert cli.main(["agents", "list"]) == 0 and "codex: Registered" in capsys.readouterr().out
    assert cli.main(["agents", "remove", "--all", "--leaving"]) == 0
    until(lambda: c.proc.poll() is not None)
    assert c.close() == (0, "")
    left = path.read_text(encoding="utf-8")
    assert "jester" not in left and "# mine" in left and "[mcp_servers.other]" in left
    assert not agent_home.programs() and not agent_home.key_of("codex")


def test_a_bridge_needs_nothing_more_from_its_files_once_it_runs(tmp_path):
    """An update puts other files in their place under a running bridge."""
    code = ("import sys, jester_desktop.agent_bridge as b; before = {m for m in sys.modules if m.startswith('jester')}; b.HOW, b.away(), b.Launcher.current(); "
            "print({m for m in sys.modules if m.startswith('jester')} - before)")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60).stdout.strip() == "set()"


def test_bridges_end_before_windows_files_are_replaced_and_none_starts_in_that_moment(link):
    c = Client()
    until(lambda: link.here(link.p))
    agent_home.clear_out()
    until(lambda: c.proc.poll() is not None)
    assert c.close() == (0, "")
    late = subprocess.run(agent_home.command("codex"), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert late.returncode == 3 and "being updated" in late.stderr
    at = agent_home.folder() / "leaving"
    os.utime(at, (time.time() - 60,) * 2)           # nobody took the word back: a minute later it doesn't count any more
    c = Client()
    until(lambda: link.here(link.p))
    assert c.close() == (0, "")


def test_a_look_that_outlasts_the_access_lets_go_of_the_screen_itself(link):
    import threading
    from types import SimpleNamespace

    from jester_desktop.agent_eyes import Eyes
    eyes, ended, go, began = Eyes(link), [], threading.Event(), threading.Event()
    eyes.device = SimpleNamespace(page=None, end_task=lambda: ended.append(1))

    def look(t):
        with eyes.one:
            began.set()
            go.wait(5)
    eyes._do = look
    one = threading.Thread(target=eyes.do, args=(None,))
    one.start()
    began.wait(5)
    eyes.rest()
    assert not ended
    go.set()
    one.join(5)
    assert ended and eyes.device is None
