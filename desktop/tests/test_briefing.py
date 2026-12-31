import threading
from datetime import date, datetime, timezone

import pytest
from PySide6.QtTest import QTest

from jester_desktop import briefing
from jester_desktop.briefing_window import BriefingWindow
from test_tools_window import qapp  # noqa: F401

DAY = date(2026, 12, 30)


def event(uid, fields):
    return f"BEGIN:VEVENT\nUID:{uid}\n{fields}\nEND:VEVENT\n"


def export(tmp_path, *events):
    path = tmp_path / "schedule.ics"
    path.write_text("BEGIN:VCALENDAR\nVERSION:2.0\n" + "".join(events) + "END:VCALENDAR\n", encoding="utf8")
    return path


def test_summary_and_note_templates_drop_alarms_links_and_non_today(tmp_path):
    path = export(tmp_path,
                  event(1, "DTSTART:20261230T113000\nDTEND:20261230T130000\nSUMMARY:Team\\, rev\n iew https://example.org/private\n"
                           "DESCRIPTION:secret\nATTACH:https://example.org\nATTENDEE:mailto:person@example.org\n"
                           "BEGIN:VALARM\nACTION:DISPLAY\nSUMMARY:alarm\nEND:VALARM"),
                  event(2, "DTSTART;VALUE=DATE:20261230\nSUMMARY:Holiday"),
                  event(3, "DTSTART:20261230T113000\nSTATUS:CANCELLED\nSUMMARY:wrong"),
                  event(4, "DTSTART:20261229T231000\nDTEND:20261230T011500\nSUMMARY:Late call"),
                  event(5, "DTSTART;VALUE=DATE:20261229\nSUMMARY:Past"),
                  event(6, "DTSTART:20261229T235900\nDTEND:20261230T000000\nSUMMARY:Yesterday"))
    result = briefing.read(path, DAY)
    assert result.skipped == 0
    assert result.entries == ("Ongoing–01:15    Late call", "All day    Holiday", "11:30–13:00    Team, review [link]")
    assert "example.org" not in result.notes() and "secret" not in result.display()
    assert result.notes().count("Follow-up") == 3


def test_local_time_zone_and_recurrence_exclusions(tmp_path):
    path = export(tmp_path, event(1, "DTSTART;TZID=Asia/Kolkata:20261230T103000\nSUMMARY:Call"))
    local = datetime(2026, 12, 30, 5, 0, tzinfo=timezone.utc).astimezone()
    assert briefing.read(path, local.date()).entries == (local.strftime("%H:%M") + "    Call",)
    path = export(tmp_path,
                  event(1, "DTSTART:20261223T093000\nRRULE:FREQ=WEEKLY;BYDAY=WE\nSUMMARY:Sync"),
                  event(2, "DTSTART:20261229T093000\nRRULE:FREQ=DAILY;COUNT=3\nEXDATE:20261230T093000\nSUMMARY:Absent"),
                  event(3, "DTSTART:20261229T093000\nRRULE:FREQ=SECONDLY\nSUMMARY:Too frequent"),
                  event(4, "DTSTART;VALUE=DATE:20261229\nRRULE:FREQ=DAILY;COUNT=3\nSUMMARY:Break"),
                  event(5, "DTSTART:20261229T095500\nRRULE:FREQ=DAILY\nSUMMARY:Changed"),
                  event(5, "DTSTART:20261230T110000\nRECURRENCE-ID:20261230T095500\nSUMMARY:Override"))
    result = briefing.read(path, DAY)
    assert result.entries == ("All day    Break", "09:30    Sync")
    assert result.skipped == 3 and "Partial" in result.display()


def test_bounded_import_and_stop(tmp_path, monkeypatch):
    path = export(tmp_path, event(1, "DTSTART:20261230T090000\nSUMMARY:Work"))
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        briefing.read(path, DAY, cancel)
    monkeypatch.setattr(briefing, "MAX_EVENTS", 0)
    with pytest.raises(ValueError):
        briefing.read(path, DAY)
    monkeypatch.setattr(briefing, "MAX_FILE", 10)
    with pytest.raises(ValueError):
        briefing.read(path, DAY)


def test_dialog_reads_once_and_clears_edits(qapp, tmp_path):
    path = export(tmp_path, event(1, "DTSTART:20261230T090000\nSUMMARY:<b>Team</b>"))
    w = BriefingWindow(None)
    w.show()
    w.load(path, DAY)
    for _ in range(100):
        if w.tabs.isTabEnabled(1):
            break
        QTest.qWait(20)
    assert "<b>Team</b>" in w.agenda.toPlainText()
    assert w.notes.toPlainText() and not w.open_calendar.isEnabled()
    w.notes.appendPlainText("Private note")
    w.reject()
    assert w.pending.is_set() and not w.agenda.toPlainText() and not w.notes.toPlainText()
    assert list(tmp_path.glob("*.ics")) == [path] and "Private note" not in path.read_text()


def test_pending_read_cannot_repopulate_closed_window(qapp, monkeypatch):
    started, stopped = threading.Event(), threading.Event()

    def read(path, day, cancel):
        started.set()
        if cancel.wait(3):
            stopped.set()
        return briefing.Agenda(day, ("hidden",), 0)

    monkeypatch.setattr(briefing, "read", read)
    w = BriefingWindow(None)
    w.show()
    w.load(None, DAY)
    assert started.wait(1)
    w.close()
    assert stopped.wait(1)
    QTest.qWait(40)
    assert not w.agenda.toPlainText()


# --------------------------------------------------------------------------- by itself

LINK = "https://calendar.example/private-abc123/basic.ics"


def day(tmp_path, now=datetime(2026, 12, 30, 8, 0)):
    from jester_core.schedule import Schedules
    return Schedules(clock=lambda: now)


def web(*answers):
    import httpx
    todo, seen = list(answers), []

    def answer(request):
        seen.append(str(request.url))
        code, body = todo.pop(0)
        return httpx.Response(code, headers={"location": body}) if code in (301, 302) else httpx.Response(code, content=body)
    client = httpx.Client(transport=httpx.MockTransport(answer))
    client.seen = seen
    return client


def test_the_plan_of_the_day_has_titles_on_the_pill_and_none_in_what_is_said(tmp_path):
    path = export(tmp_path, event(1, "DTSTART:20261230T093000\nDTEND:20261230T100000\nSUMMARY:Dentist"),
                  event(2, "DTSTART;VALUE=DATE:20261230\nSUMMARY:Birthday"), event(3, "DTSTART:20261231T090000\nSUMMARY:Later"))
    plan = day(tmp_path)
    for said in ("remind me at 6 pm to call Mum", "every day at 9 check my email", "every day at 7 stretch", "remind me tomorrow at 9 to rest"):
        plan.handle(said)
    got = briefing.day_plan(str(path), plan, plan.now())
    assert got.summary == "Today: 2 appointments, the first at 09:30, 1 reminder, 1 scheduled task."
    assert "Dentist" in got.text and "Birthday" in got.text and "Later" not in got.text
    assert "6:00 pm  call Mum" in got.text and "9:00 am  check my email" in got.text and "stretch" not in got.text and "rest" not in got.text
    assert briefing.day_plan("", day(tmp_path / "x"), plan.now()).summary.startswith("Today: 1 reminder")
    plan.handle("cancel all my schedules")
    assert briefing.day_plan("", plan, plan.now()).text == "Nothing is planned today."


def test_a_calendar_behind_a_link(tmp_path):
    ics = export(tmp_path, event(1, "DTSTART:20261230T093000\nSUMMARY:Dentist")).read_bytes()
    plan = day(tmp_path)
    c = web((302, "https://other.example/x.ics"), (200, ics))
    assert "Dentist" in briefing.day_plan("webcal" + LINK[5:], plan, plan.now(), client=c).text and c.seen == [LINK, "https://other.example/x.ics"]


def test_what_goes_wrong_is_said_without_the_link(tmp_path, monkeypatch):
    from jester_core import secrets
    plan = day(tmp_path)
    monkeypatch.setattr(briefing, "MAX_LINK", 10)
    for answers, word in (([(404, b"")], "404"), ([(302, "http://plain.example/")], "without encryption"), ([(200, b"x" * 11)], "too large"),
                          ([(302, LINK)] * 4, "circles"), ([(200, b"<html>")], "iCalendar")):
        got = briefing.day_plan(LINK, plan, plan.now(), client=web(*answers))
        assert word in got.text and "abc123" not in got.text + got.summary and "couldn't be read" in got.summary
    assert LINK in secrets.known()                       # so no log shows it
    assert "isn't there" in briefing.day_plan(str(tmp_path / "gone.ics"), plan, plan.now()).text


def test_the_window_turns_it_on_changes_it_and_forgets_the_calendar(qapp, tmp_path, monkeypatch):
    from jester_core import schedule
    plan = day(tmp_path)
    w = BriefingWindow(None, plan)
    w.show()
    assert w.keep.text() == "Turn on" and not w.drop.isVisible()
    monkeypatch.setattr("jester_desktop.briefing_window.QInputDialog.getText", lambda *a: ("http://no", True))
    w.use_link.click()
    assert w.calendar == "" and "https" in w.kept.text()
    monkeypatch.setattr("jester_desktop.briefing_window.QInputDialog.getText", lambda *a: (LINK, True))
    w.use_link.click()
    assert "abc123" not in w.source.text()
    w.days.setCurrentIndex(1)
    w.at.setTime(w.at.time().addSecs(1800))
    w.keep.click()
    [item] = plan.items
    assert item["kind"] == "brief" and item["calendar"] == LINK and item["when"] == {"type": "weekly", "days": [0, 1, 2, 3, 4], "time": "08:30"}
    assert "every weekday at 8:30 am" in w.kept.text() and w.drop.isVisible()
    assert plan.handle("every day at 7 give me my briefing") == "Your briefing comes every day at 7:00 am, while Jester is open."
    [item] = plan.items
    assert item["calendar"] == LINK                      # the time changed, the calendar stayed
    w2 = BriefingWindow(None, plan)
    assert w2.at.time().toString("HH:mm") == "07:00" and w2.calendar == LINK
    w2.drop.click()
    assert plan.items == [] and LINK not in schedule.Schedules().path.read_text() and "forgotten" in w2.kept.text()
    w.close()
    w2.close()


@pytest.mark.parametrize("said, yes", [("brief me", True), ("Jester, give me my morning briefing", True), ("show me today's briefing, please", True),
                                       ("write a briefing about our sales", False), ("open my briefing document", False), ("in brief", False)])
def test_which_words_mean_the_briefing(said, yes):
    from jester_core.schedule import is_briefing
    assert is_briefing(said) is yes
