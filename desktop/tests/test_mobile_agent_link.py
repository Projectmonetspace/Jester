"""Resident MCP to a paired protocol peer. Task and share decisions use simulated clicks."""
import pytest

from jester_desktop.agent_link import AgentLink, DesktopSession
from jester_desktop.app import ensure_qapp
from test_agent_link import decide, until
from test_background import rig  # noqa: F401
from test_together import pair  # noqa: F401


@pytest.fixture
def mobile(pair):
    app = ensure_qapp()
    link = AgentLink(pair)
    link.enable(phone=pair.t.peers.pick())
    session = DesktopSession(link)
    yield session
    link.disable()
    app.processEvents()


def submit(session):
    return session.call("jester_android_task", {"task": "Open Calculator"})


def test_two_devices_required_and_results_reviewed(pair, mobile):
    link = mobile.host
    assert "jester_android_task" in {t["name"] for t in mobile.tools()}
    ticket = submit(mobile)
    assert ticket["state"] == "pending"
    assert not pair.background.running
    decide(link, True)
    assert mobile.state == "running"
    req = pair.phone.get("external_request")
    assert req["text"] == "Open Calculator"
    tid = req["id"]
    for phase in ("pending", "approved"):
        pair.phone.say(dict(t="external_state", id=tid, state=phase))
    assert pair.phone.get("external_start")["id"] == tid
    pair.phone.say(dict(t="external_state", id=tid, state="running"))
    pair.phone.say(dict(t="external_state", id=tid, state="done", text="Opened it", ok=True,
                        steps=2, calls=1, cost=0.005, unpriced=0, verified=True))
    until(lambda: mobile.state == "review")
    args = {"task_id": ticket["task_id"]}
    assert "summary" not in mobile.call("jester_status", args)
    decide(link, True)
    result = mobile.call("jester_status", args)
    assert result["device"] == "android" and result["summary"] == "Opened it"
    assert result["calls"] == 1 and result["cost_usd"] == 0.005 and result["verified"]
    assert not pair.seen


def test_phone_revocation_and_late_approval(pair, mobile):
    submit(mobile)
    decide(mobile.host, True)
    tid = pair.phone.get("external_request")["id"]
    pair.phone.say(dict(t="external_state", id=tid, state="pending"))
    mobile.host.disable()
    assert pair.phone.get("external_stop")["id"] == tid
    pair.phone.say(dict(t="external_state", id=tid, state="approved"))
    until(lambda: not pair.background.running)
    assert mobile.closed and not pair.seen
    assert not any(m["t"] in ("external_start", "task") for m in list(pair.phone.inbox.queue))


def test_phone_never_uses_generic_queue(pair, mobile):
    link = mobile.host
    link.disable()
    link.enable()
    other = DesktopSession(link)
    assert "jester_android_task" not in {t["name"] for t in other.tools()}
    with pytest.raises(ValueError):
        submit(other)
    link.disable()
    link.enable(phone="gone")
    assert submit(DesktopSession(link))["state"] == "unavailable"
    assert not pair.background.running and not pair.background.queue


@pytest.mark.parametrize("end", ["disconnect", "malformed", "stopped"])
def test_phone_report_after_start(pair, mobile, end):
    args = {"task_id": submit(mobile)["task_id"]}
    decide(mobile.host, True)
    tid = pair.phone.get("external_request")["id"]

    def report(state, **kw):
        pair.phone.say(dict(t="external_state", id=tid, state=state, **kw))
    report("pending")
    until(lambda: mobile.call("jester_status", args).get("stage") == "awaiting_phone_approval")
    report("approved")
    assert pair.phone.get("external_start")["id"] == tid
    report("running")
    until(lambda: mobile.call("jester_status", args).get("stage") == "running")
    if end == "disconnect":
        pair.phone.close()
    elif end == "malformed":
        report("done", ok=True, text="Finished", cost=-1, calls=1, steps=1, unpriced=0)
    else:
        report("stopped", ok=False, text="Stopped", cost=0.001, calls=1, steps=1, unpriced=0)
    until(lambda: mobile.state != "running")
    result = mobile.call("jester_status", args)
    assert "summary" not in result
    if end == "stopped":
        assert result["state"] == "cancelled" and result["cost_usd"] == 0.001
    else:
        assert result["state"] == "failed" and "Check the phone" in result["reason"]
        assert result["calls"] is None and result["cost_usd"] is None and result["steps"] is None
