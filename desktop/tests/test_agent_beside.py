"""A connected program's web task in a browser tab of its own, beside what is on the screen: the real session and its real worker."""
import threading

import pytest

from jester_desktop.agent_link import AgentLink, DesktopSession
from jester_desktop.app import ensure_qapp
from test_agent_link import decide, until
from test_background import busy, rig  # noqa: F401


@pytest.fixture
def link(rig):
    app = ensure_qapp()
    server = AgentLink(rig)
    server.enable()
    yield server
    server.disable()
    app.processEvents()


DONE = '{"action": "done", "summary": "Flight AI 123 at 9:40", "success": true}'


def over(s, t):
    until(lambda: s.tickets[t["task_id"]].over)
    return s.call("jester_status", {"task_id": t["task_id"]})


def test_a_web_task_runs_while_the_screen_is_in_use(link, rig, busy):
    link.set_policy("auto")
    rig.script[:] = [DONE]
    s = DesktopSession(link)
    waits = s.call("jester_open_app", {"app": "Calculator"})
    t = s.call("jester_task", {"task": "Find the first flight to Goa", "background": True})
    assert waits["state"] == "queued" and t["state"] == "running"        # what needs the screen waits for its turn, this doesn't
    got = over(s, t)
    assert got["state"] == "done" and got["summary"] == "Flight AI 123 at 9:40" and got["asked"] == 0 and got["calls"] == 1
    assert got["measured"]["by"] == "model" and not link.box
    assert rig.history.entries() == [] if getattr(rig, "history", None) and hasattr(rig.history, "entries") else True


def test_one_question_in_ask_mode_and_cancel_ends_only_this_one(link, rig):
    hold = threading.Event()
    rig.script[:] = [DONE]
    real = rig.background._one
    rig.background._one = lambda *a, **k: (hold.wait(5), real(*a, **k))[1]
    s = DesktopSession(link)
    t = s.call("jester_task", {"task": "Find the first flight to Goa", "background": True})
    assert t["state"] == "pending"
    with rig.background._lock:                                           # its worker can't have picked it up yet
        decide(link, True)
        assert rig.background.queue and link.available()
    assert s.state == "running"
    epoch = rig._cancel_epoch
    assert link.available()                                              # the screen is free: its own background work doesn't hold it
    s.call("jester_cancel", {"task_id": t["task_id"]})
    hold.set()
    assert over(s, t)["state"] == "cancelled" and rig._cancel_epoch == epoch
    until(lambda: not rig.background.running)
    assert len(rig.seen) <= 1


def test_without_the_extension_it_says_why(link, rig):
    rig.kit.browser.connected = False
    s = DesktopSession(link)
    got = s.call("jester_task", {"task": "Find the first flight to Goa", "background": True})
    assert got["state"] == "unavailable" and "extension" in got["reason"] and not link.box
