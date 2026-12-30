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
