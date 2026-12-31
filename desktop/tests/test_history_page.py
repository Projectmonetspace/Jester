"""Tools, History; what is recorded; and how it reaches a paired phone."""
import time

import pytest
from jester_core import config as jconfig
from jester_core import settings
from jester_core.history import History
from PySide6.QtWidgets import QFileDialog
from test_together import DONE, OPEN, pair, reply, rig, until  # noqa: F401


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

def test_it_goes_both_ways_only_if_you_share_it(pair):  # noqa: F811
    s = pair
    s.cfg.log["conversation_days"] = 30
    History(30).add("find a dentist", "Dr. Rao.")
    s.t._wake.set()
    assert s.phone.quiet("history", 0.4)
    s.phone.say({"t": "history", "entries": [{"id": "p1", "at": 1.0, "you": "from the phone", "reply": ""}], "gone": {}, "cleared": 0})
    s.cfg.devices["share_history"] = True
    s.t._wake.set()
    got = s.phone.get("history")
    assert [e["you"] for e in got["entries"]] == ["find a dentist"]     # and not what came while it was off
    s.phone.say({"t": "history", "entries": [{"id": "p2", "at": time.time(), "you": "my password is x", "reply": ""},
                                             {"id": "p3", "at": time.time(), "you": "call Sam", "reply": "Done."}], "gone": {}, "cleared": 0})
    until(lambda: len(History(30).entries) == 2)
    assert {e["you"] for e in s.phone.get("history")["entries"]} == {"find a dentist", "call Sam"}
    assert s.phone.quiet("history", 0.4)                               # they agree: nothing more to say


def test_a_deletion_reaches_the_phone_also_after_sharing_ended(pair):  # noqa: F811
    s = pair
    s.cfg.log["conversation_days"] = 30
    h = History(30)
    h.add("find a dentist", "Dr. Rao.", id="a1")
    h.delete({"a1"})
    s.t._wake.set()
    got = s.phone.get("history")
    assert got["entries"] == [] and list(got["gone"]) == ["a1"]
    h.add("open Spotify", "Done.", id="a2")
    s.phone.say({"t": "history", "entries": [], "gone": {"a2": 5.0}, "cleared": 0})
    until(lambda: History(30).entries == [])


def test_the_two_settings_are_checked():
    cfg = jconfig.load()
    with pytest.raises(settings.SettingError):
        settings.save(cfg, {"log.conversation_days": 12})
