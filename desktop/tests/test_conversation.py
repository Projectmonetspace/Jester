from types import SimpleNamespace

from jester_desktop import conversation
from test_background import rig, until  # noqa: F401
from test_together import pair  # noqa: F401

KEY = "a" * 32


def ready(pair):
    s = pair.t.open_conversation(pair.t.peers.pick())
    msg = pair.phone.get("conversation")
    assert msg["op"] == "hello" and "text" not in msg and "m" not in msg
    pair.phone.say({"t": "conversation", "op": "ready", "key": KEY, "to": msg["key"]})
    until(lambda: s.view()[1])
    return s


def test_real_peer_review_and_local_clear_without_replay(pair):
    s = ready(pair)
    assert s.share("Compare the two reports")
    entry = pair.phone.get("conversation")
    assert "m" not in entry and entry["to"] == KEY
    assert entry["text"] == "Compare the two reports"
    incoming = dict(t="conversation", op="entry", key=KEY, to=s.key, n=1, text="Open Firefox")
    pair.phone.say(incoming)
    pair.phone.say(incoming)
    until(lambda: len(s.view()[2]) == 2)
    pair.t.clear_conversation()
    assert pair.phone.get("conversation")["op"] == "close"
    assert s.view() == (False, False, ())
    new = pair.t.open_conversation(pair.t.peers.pick())
    assert new.key != incoming["to"]
    new.receive(new.who, incoming)
    assert not new.view()[2] and not pair.seen and not pair.running


def test_disconnect_clears_ready_and_draft(pair):
    s = ready(pair)
    assert s.share("One note")
    pair.phone.close()
    until(lambda: not s.view()[0])
    assert not s.view()[2] and not s.share("later")


def test_invalid_peer_limits_and_expiry(monkeypatch):
    clock = [100]
    monkeypatch.setattr(conversation, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    sent = []
    s = conversation.Conversation("one", lambda who, msg: sent.append(msg) or True)
    hello = dict(op="hello", key=KEY)
    s.receive("two", hello)
    assert not sent and not s.share("not ready")
    s.receive("one", hello)
    assert sent[-1]["op"] == "ready"
    entry = dict(op="entry", key=KEY, to=s.key, n=1, text="hello")
    for bad in [dict(key="b"*32), dict(n=True), dict(n=2), dict(to="old"), dict(text="<\x00>"),
                dict(text="  "), dict(text="🔥"*1001), dict(text=4)]:
        s.receive("one", {**entry, **bad})
    assert not s.view()[2]
    assert not s.share("🔥"*1001)
    for i in range(5):
        assert s.share("🔥"*1000)
        s.receive("one", dict(entry, n=i+1))
    assert not s.share("extra")
    s.receive("one", dict(entry, n=6))
    assert len(s.view()[2]) == 10
    clock[0] += 901
    assert s.view() == (False, False, ())
    assert sent[-1]["op"] == "close"


def test_no_send_on_load_and_no_execution_on_receive(pair):
    from jester_desktop.app import ensure_qapp
    from jester_desktop.conversation_window import ConversationWindow
    app = ensure_qapp()
    s = ready(pair)
    pair._last = ("What was the total?", None)
    pair.result = SimpleNamespace(summary="The total was 50.")
    assert not pair.review_exchange()
    pair._reviewable = True
    dialog = ConversationWindow(pair.t, s)
    dialog.show()
    app.processEvents()
    dialog.load_last.click()
    assert not s.view()[2] and "total was 50" in dialog.draft.toPlainText()
    dialog.draft.setPlainText("Reviewed")
    dialog.share.click()
    assert pair.phone.get("conversation")["text"] == "Reviewed"
    pair.phone.say(dict(t="conversation", op="close", key=KEY, to=s.key))
    until(lambda: not s.view()[0])
    dialog.refresh()
    assert not dialog.isVisible() and not dialog.history.toPlainText() and not dialog.draft.toPlainText()
    assert not pair.seen and not pair.running

def test_review_blocks_local_early_and_external_dispatch(pair):
    assert pair.free()
    s = ready(pair)
    assert not pair.free() and not pair._idle_now()
    assert not pair.start("Open a browser")
    assert pair.submit("Open a browser") == "answer"
    assert not pair.start_external("Open a browser", pair._cancel_epoch, lambda *_: None)
    assert not pair.running and not pair.seen
    pair._review_window = True
    pair.t.clear_conversation(s)
    assert not pair.free()
    pair._review_window = False
    assert pair.free()
