"""Tools, History; what is recorded; and how it reaches a paired phone."""
import time

import pytest
from jester_core import config as jconfig
from jester_core import settings, vault
from jester_core.history import History
from PySide6.QtWidgets import QFileDialog
from test_together import DONE, OPEN, pair, reply, rig, until  # noqa: F401


@pytest.fixture(autouse=True)
def encrypted(monkeypatch):
    """A computer with a keychain. (The files of the tests stay plain: conftest.py.)"""
    state = {"on": True}
    monkeypatch.setattr(vault, "is_on", lambda: state["on"])
    monkeypatch.setattr(vault, "problem", lambda: "" if state["on"] else "This computer has no keychain Jester can use (NoKeyringError).")
    return state


@pytest.fixture
def page(tmp_path):
    from jester_desktop.app import ensure_qapp
    from jester_desktop.history_page import HistoryPage

    ensure_qapp()
    state = {"cfg": jconfig.load(), "phones": True}

    def reload():
        state["cfg"] = jconfig.load(state["cfg"].source or None)
    w = HistoryPage(lambda: state["cfg"], reload, lambda: state["phones"])
    w.state = state
    w.show()
    yield w
    w.close()


def choose(page, days):
    page.keep.setCurrentIndex(page.keep.findData(days))
    page.keep.activated.emit(page.keep.currentIndex())


def test_off_at_first_then_kept_and_off_again_forgets(page):
    assert page.keep.currentText() == "Off" and not page.list.isVisible() and "Nothing is kept" in page.note.text()
    choose(page, 30)
    assert jconfig.load().log["conversation_days"] == 30 and "Your next task" in page.note.text()
    History(30).add("find a dentist", "Dr. Rao, 9 am.", where="My PC")
    page.refresh()
    assert page.list.count() == 1 and "find a dentist" in page.list.item(0).text() and "My PC" in page.list.item(0).text()
    choose(page, 0)
    assert History(365).entries == [] and not page.list.isVisible()


def test_without_a_keychain_it_says_so_and_keeps_nothing_before_you_allow_it(page, rig, encrypted):  # noqa: F811
    """What the page promises is what is true (M4 of the 0.12.1 audit)."""
    assert "Encrypted on this computer" in page.safe.text() and not page.anyway.isVisible()
    encrypted["on"] = False
    page.refresh()                                            # the keychain was locked while the page is open
    assert "no keychain" in page.safe.text() and "would not be encrypted" in page.safe.text() and not page.anyway.isVisible()
    choose(page, 30)
    assert page.anyway.isVisible() and "until it can be encrypted or you allow it" in page.note.text()
    done = type("R", (), {"summary": "Dr. Rao.", "success": True})()
    rig.cfg = jconfig.load()
    rig.keep_history("find a dentist", done)
    assert not (h := History(30)).entries and not h.path.exists()
    page.anyway.click()
    rig.cfg = jconfig.load()
    assert not page.anyway.isVisible() and page.safe.text().startswith("Not encrypted on this computer: anyone who can open your files")
    rig.keep_history("find a dentist", done)
    assert len(History(30).entries) == 1


def test_encryption_you_turned_off_is_said_and_respected(page, encrypted):
    encrypted["on"] = False
    settings.save(page.cfg(), {"log.encrypt": False})
    page.reload()
    choose(page, 7)
    assert "as you chose" in page.safe.text() and not page.anyway.isVisible()
    assert "Encrypted" not in page.safe.text().replace("Not encrypted", "")


def test_search_read_delete_and_export(page, tmp_path, monkeypatch):
    choose(page, 30)
    History(30).add("find a dentist", "Dr. Rao, 9 am.")
    History(30).add("open Spotify", "It is open.")
    page.refresh()
    page.search.setText("rao")
    assert page.list.count() == 1 and not page.delete.isEnabled()
    page.list.setCurrentRow(0)
    assert page.text.toPlainText() == "You: find a dentist\n\nJester: Dr. Rao, 9 am."
    out = tmp_path / "out.md"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    page.save_as.click()
    assert "Dr. Rao" in out.read_text(encoding="utf-8") and "isn't encrypted" in page.note.text()
    page.delete.click()
    assert [e["you"] for e in History(30).entries] == ["open Spotify"] and "on your phone too" in page.note.text()
    page.search.clear()
    page.all.click()
    assert page.list.count() == 1                             # only the second click deletes
    page.all.click()
    assert page.list.count() == 0 and History(30).cleared > 0


def test_what_gets_too_old_leaves_the_open_page_and_the_file(page, monkeypatch):
    """One day passes with the page open, one of them selected, no new task and no restart (H3 of the 0.12.1 audit)."""
    now = [time.time()]
    page.clock = lambda: now[0]
    choose(page, 1)
    History(1).add("find a dentist", "Dr. Rao, 9 am.", now=now[0] - 3600)
    History(1).add("open Spotify", "It is open.", now=now[0])
    page.refresh()
    page.list.setCurrentRow(1)
    assert page.list.count() == 2 and "dentist" in page.text.toPlainText()
    now[0] += 23.5 * 3600
    page.refresh()                                            # what the window does by itself every 0.7 s
    assert page.list.count() == 1 and "dentist" not in page.text.toPlainText() + page.list.item(0).text()
    now[0] += 3600
    page.refresh()
    assert page.list.count() == 0 and not page.save_as.isEnabled()


def test_an_open_page_reads_the_file_only_when_something_changed(page, monkeypatch):
    from jester_desktop import history_page
    choose(page, 30)
    for n in range(20):
        History(30).add(f"open app {n}", "Done.")
    page.refresh()
    read, real = [], history_page.History._load
    monkeypatch.setattr(history_page.History, "_load", lambda self: read.append(1) or real(self))
    for _ in range(50):
        page.refresh()
    assert not read
    History(30).add("one more", "Done.")
    read.clear()
    page.refresh()
    assert len(read) == 1 and page.list.count() == 21
    page.search.setText("more")
    assert len(read) == 1 and page.list.count() == 1


def test_the_session_takes_it_off_the_disk_when_its_time_has_come(rig, monkeypatch):  # noqa: F811
    from jester_desktop import runner
    rig.cfg.log["conversation_days"] = 1
    day, h = 86400.0, History(1)
    h.add("find a dentist", "Dr. Rao.", now=time.time() - day + 1.2)
    monkeypatch.setattr(runner, "EXPIRE_S", 0.1)
    rig.prune_history()
    assert len(History(1).entries) == 1 and rig._expiry is not None
    until(lambda: rig._expiry is None)                        # no task, no restart, nobody looking
    assert "dentist" not in h.path.read_text()


def test_sharing_is_offered_only_with_a_phone(page):
    assert page.share.isVisible() and not page.share.isChecked()
    page.share.click()
    assert jconfig.load().devices["share_history"] is True and page.share.isChecked()
    page.state["phones"] = False
    page.refresh()
    assert not page.share.isVisible()


# ---------------------------------------------------------------- what is recorded

def test_a_task_and_its_answer_are_kept_only_if_you_chose_so(rig):  # noqa: F811
    s = rig
    s.script += [reply(OPEN), reply(DONE)]
    s.submit("in the background, open the page")
    until(lambda: s.told)
    assert History(365).entries == []
    s.cfg.log["conversation_days"] = 30
    s.script += [reply(OPEN), reply(DONE)]
    s.told.clear()
    s.submit("in the background, open the page")
    until(lambda: s.told)
    [e] = History(30).entries
    assert e["you"] == "open the page" and e["reply"] and e["ok"]


# ---------------------------------------------------------------- with a phone

def nothing_said(phone, *words):
    """Everything the phone has received so far, and nobody else's words in it."""
    got = []
    while not phone.inbox.empty():
        got.append(phone.inbox.get())
    assert not [m for m in got if m["t"] == "history" and any(w in str(m) for w in words)], got


def from_phone(*entries, takes=True, gone=None):
    return {"t": "history", "takes": takes, "entries": list(entries), "gone": gone or {}, "cleared": 0}


@pytest.mark.parametrize("here", [False, True])
@pytest.mark.parametrize("there", [False, True])
def test_words_go_only_if_both_said_yes(pair, here, there):  # noqa: F811
    """Every combination of the two settings, looked at on the wire (H4 of the 0.12.1 audit)."""
    s = pair
    s.t._share_history = lambda: None                         # the link looks by itself too: not before everything is set
    h = History(30)
    h.add("find a dentist", "Dr. Rao.", id="a1")
    h.add("old one", "Done.", id="a2")
    h.delete({"a2"})
    s.cfg.devices["share_history"] = here
    s.cfg.log["conversation_days"] = 30
    del s.t._share_history
    s.t._wake.set()
    first = s.phone.get("history")                            # before the phone said anything
    assert first["entries"] == [] and list(first["gone"]) == ["a2"] and first["takes"] is here
    s.phone.say(from_phone({"id": "p1", "at": time.time(), "you": "call Sam", "reply": "Done."}, takes=there))
    if here and there:
        got = s.phone.get("history")
        assert {e["you"] for e in got["entries"]} == {"find a dentist", "call Sam"}
        assert s.phone.quiet("history", 0.4)                   # they agree: nothing more to say
    else:
        assert s.phone.quiet("history", 0.6)
    assert {e["id"] for e in History(30).entries} == ({"a1", "p1"} if here else {"a1"})


def test_an_older_phone_and_one_that_changes_its_mind_get_no_words(pair):  # noqa: F811
    s = pair
    s.cfg.log["conversation_days"] = 30
    s.cfg.devices["share_history"] = True
    History(30).add("find a dentist", "Dr. Rao.")
    s.t._wake.set()
    assert s.phone.get("history")["entries"] == []
    old = from_phone()
    del old["takes"]                                          # 0.12 doesn't know the question
    s.phone.say(old)
    assert s.phone.quiet("history", 0.6)
    s.phone.say(from_phone())
    assert len(s.phone.get("history")["entries"]) == 1
    s.phone.say(from_phone(takes=False))
    assert s.phone.get("history")["entries"] == []
    History(30).add("open Spotify", "Done.")
    s.t._wake.set()
    assert s.phone.quiet("history", 0.6)
    s.cfg.devices["share_history"] = False                    # and you here: the phone hears that, without words
    s.t._wake.set()
    got = s.phone.get("history")
    assert got["takes"] is False and got["entries"] == []


def test_a_yes_counts_for_one_connection_and_one_phone(pair):  # noqa: F811
    s = pair
    s.cfg.log["conversation_days"] = 30
    s.cfg.devices["share_history"] = True
    History(30).add("find a dentist", "Dr. Rao.")
    s.phone.say(from_phone())
    while not s.phone.get("history")["entries"]:
        pass
    other = type(s.phone)(s.t.peers.port, "Tablet")
    assert other.pair(s.t.peers.open_pairing()) == "" and other.connect() == ""
    try:
        assert other.get("history")["entries"] == [] and other.quiet("history", 0.5)      # its own answer is missing
        s.phone.close()
        until(lambda: not s.t.peers.connected(s.phone.id))
        nothing_said(s.phone)
        assert s.phone.connect() == ""
        assert s.phone.get("history")["entries"] == [] and s.phone.quiet("history", 0.5)   # asked again after every reconnection
        s.phone.say(from_phone())
        assert len(s.phone.get("history")["entries"]) == 1
        nothing_said(other, "dentist")
    finally:
        other.close()


def test_a_phone_sends_no_words_to_a_computer_that_cant_encrypt_them(pair, encrypted):  # noqa: F811
    s = pair
    encrypted["on"] = False
    s.cfg.log["conversation_days"], s.cfg.devices["share_history"] = 30, True
    History(30).add("find a dentist", "Dr. Rao.", id="a1")
    History(30).delete({"a1"})
    s.t._wake.set()
    assert s.phone.get("history")["takes"] is False           # so an honest phone keeps its words
    s.phone.say(from_phone({"id": "p1", "at": time.time(), "you": "call Sam", "reply": "Done."}))
    assert s.phone.quiet("history", 0.5) and History(30).entries == []


def test_a_deletion_reaches_the_phone_also_after_sharing_ended(pair):  # noqa: F811
    s = pair
    s.cfg.log["conversation_days"] = 30
    h = History(30)
    h.add("find a dentist", "Dr. Rao.", id="a1")
    h.delete({"a1"})
    s.t._wake.set()
    got = s.phone.get("history")
    assert got["entries"] == [] and list(got["gone"]) == ["a1"] and got["takes"] is False
    h.add("open Spotify", "Done.", id="a2")
    s.phone.say({"t": "history", "entries": [], "gone": {"a2": 5.0}, "cleared": 0})
    until(lambda: History(30).entries == [])


def test_the_two_settings_are_checked():
    cfg = jconfig.load()
    with pytest.raises(settings.SettingError):
        settings.save(cfg, {"log.conversation_days": 12})
