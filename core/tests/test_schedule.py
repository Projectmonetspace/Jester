import json
import os
from datetime import datetime, timedelta

import pytest

from jester_core import schedule, spec
from jester_core.schedule import Folders, Lock, Schedules

FIX = json.loads((spec.spec_dir() / "fixtures" / "schedule.json").read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(FIX["now"])


@pytest.mark.parametrize("case", FIX["parse"], ids=lambda c: c["say"])
def test_parse(case):
    c = schedule.parse(case["say"], NOW)
    intent = case.get("intent", "add")
    if intent is None:
        assert c is None, c
        return
    assert c is not None and c.intent == intent, c
    if intent == "cancel":
        assert c.text == case["text"]
    if intent != "add":
        return
    assert (c.kind, c.text) == (case.get("kind", "task"), case["text"]), c
    if "when" in case:
        assert c.when == case["when"] and schedule.describe(c.when, NOW) == case["describe"]
    elif "next" in case:
        assert schedule.next_run(c.when, NOW).isoformat() == case["next"], c.when
        assert schedule.describe(c.when, NOW) == case["describe"]
    else:
        assert c.when["type"] == case["type"] and c.when.get("folder") == case.get("folder")


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t

    def go(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture
def s():
    clock = Clock()
    out = Schedules(clock=clock)
    out.go = clock.go
    return out


def names(due):
    return [d.item["text"] for d in due]


def test_runs_once_and_survives_a_restart(s):
    assert "today at 6:00 pm" in s.handle("remind me at 6 pm to call Mum")
    s.handle("every day at 9 check my email")
    assert s.due() == []
    s.go(hours=4)
    assert names(s.due()) == ["call Mum"] and s.due() == []
    again = Schedules(clock=s.now)
    assert again.due() == [] and [i["text"] for i in again.items] == ["check my email"]
    s.go(hours=15, minutes=1)
    assert names(again.due()) == ["check my email"] and names(s.due()) == []  # one file, one run


def test_a_missed_run_is_caught_up_once_or_reported(s):
    s.handle("every day at 9 check my email")
    s.go(days=3, hours=-2)                                       # off for days; back at noon
    d = s.due()
    assert names(d) == ["check my email"] and not d[0].missed and d[0].late == timedelta(hours=3) and s.due() == []
    s.go(days=2, hours=8)                                        # back at eight in the evening
    d = s.due()
    assert len(d) == 1 and d[0].missed and s.items[0]["last"]["note"] == "missed" and s.items[0]["next"][:10] == "2026-12-28"
    s.handle("remind me every hour to drink water")
    s.go(days=400)
    assert [x.late for x in s.due() if x.item["kind"] == "remind"] == [timedelta(0)]


def test_retries_then_gives_up(s):
    s.handle("every day at 9 check my email")
    i = s.items[0]["id"]
    for day in range(5):
        s.go(days=1)
        assert len(s.due()) == 1
        assert "5 minutes" in s.finished(i, False, "no network")
        s.go(minutes=5)
        assert len(s.due()) == 1
        assert "15 minutes" in s.finished(i, False, "no network")
        s.go(minutes=15)
        assert len(s.due()) == 1
        said = s.finished(i, False, "no network")
        assert ("turned this schedule off" in said) == (day == 4)
        s.go(minutes=-20)
    s.go(days=1)
    assert s.due() == [] and not s.items[0]["on"]
    s.switch(i, True)
    s.go(days=1)
    assert len(s.due()) == 1


def test_no_retry_after_something_you_approved(s):
    s.handle("in 10 minutes open the shop")
    s.go(minutes=11)
    d = s.due()[0]
    assert s.finished(d.item["id"], False, "crashed", again=False) == "" and s.items == []


def test_a_one_off_is_retried_too(s):
    s.handle("in 10 minutes open the shop")
    s.go(minutes=11)
    i = s.due()[0].item["id"]
    assert s.finished(i, False)
    s.go(minutes=6)
    assert len(s.due()) == 1
    s.finished(i, True)
    assert s.items == []


def test_commands(s):
    assert "Nothing" in s.handle("what's scheduled")
    s.handle("every day at 9 check my email")
    s.handle("remind me every hour to drink water")
    assert "check my email" in s.handle("what's scheduled") and "every hour" in s.handle("show my schedules")
    assert "paused" in s.handle("pause my schedules")
    s.go(hours=5)
    assert s.due() == [] and "running" in s.handle("resume my schedules") and s.due() == []  # skipped, not piled up
    assert "Cancelled: drink water" in s.handle("stop reminding me to drink water")
    assert "no schedule like" in s.handle("cancel the gym schedule")
    assert "Cancelled: check my email" in s.handle("cancel the 9 email schedule") and s.items == []
    assert s.handle("open spotify") is None


def test_ambiguous_cancel_asks(s):
    s.handle("every day at 9 check my email")
    s.handle("every day at 6 pm check my calendar")
    assert s.handle("cancel the check my schedule").startswith("Which one?") and len(s.items) == 2


def test_nothing_secret_is_kept(s):
    assert "don't keep" in s.handle("every day at 9 log in with password hunter2") and s.items == []


def test_broken_entries_do_not_stop_the_others(s):
    s.handle("every day at 9 check my email")
    data = json.loads(s.path.read_text(encoding="utf-8"))
    data["schedules"] += [{"id": "x"}, 7, {**data["schedules"][0], "id": "y", "when": {"type": "weekly", "days": [1], "time": "9"}}]
    s.path.write_text(json.dumps(data), encoding="utf-8")
    assert len(Schedules(clock=s.now).items) == 1
    s.path.write_text("{oops", encoding="utf-8")
    assert Schedules(clock=s.now).items == []


def test_a_full_disk_never_means_twice(s, monkeypatch):
    s.handle("in 10 minutes open the shop")
    s.go(minutes=11)
    monkeypatch.setattr(s, "_write", lambda: False)
    assert s.due() == []


def test_when_jester_starts(s):
    s.handle("when I start my computer, open my calendar")
    assert s.due() == [] and names(s.due(started=True)) == ["open my calendar"]


def test_new_files(tmp_path):
    f, d = Folders(), tmp_path
    (d / "old.pdf").write_bytes(b"x")
    here = {str(d)}
    assert f.new(here) == {}
    (d / "new.pdf").write_bytes(b"abc")
    (d / "big.zip.crdownload").write_bytes(b"abc")
    (d / ".hidden").write_bytes(b"abc")
    assert f.new(here) == {}                      # seen, not known to be finished
    (d / "new.pdf").write_bytes(b"abcdef")
    assert f.new(here) == {}                      # still growing
    assert f.new(here) == {str(d): ["new.pdf"]}
    assert f.new(here) == {}
    (d / "big.zip.crdownload").rename(d / "big.zip")
    f.new(here)
    assert f.new(here) == {str(d): ["big.zip"]}
    (d / "old.pdf").unlink()
    assert f.new(here) == {} and f.new({str(d / "gone")}) == {}


def test_many_new_files_at_once(tmp_path):
    f, d = Folders(), tmp_path
    (d / "old.pdf").write_bytes(b"x")
    here = {str(d)}
    f.new(here)
    for i in reversed(range(300)):
        (d / f"scan{i:03d}.pdf").write_bytes(b"x")
    (d / "empty.pdf").write_bytes(b"")
    (d / "slow.pdf").write_bytes(b"x")
    assert f.new(here) == {}
    (d / "old.pdf").write_bytes(b"changed")       # it was there before, so it isn't new
    (d / "slow.pdf").write_bytes(b"xx")
    (d / "late.pdf").write_bytes(b"x")
    assert f.new(here) == {str(d): [f"scan{i:03d}.pdf" for i in range(300)]}
    assert f.new(here) == {str(d): ["late.pdf", "slow.pdf"]}
    assert f.new(here) == {} and f._new[str(d)] == {"empty.pdf": 0}
    assert f._seen[str(d)]["old.pdf"] is None     # its size was never asked for


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a folder this user can't enter")
def test_a_folder_that_could_not_be_entered_starts_afresh(tmp_path):
    f, here = Folders(), {str(tmp_path)}
    (tmp_path / "a.pdf").write_bytes(b"x")
    tmp_path.chmod(0o444)
    try:
        assert f.new(here) == {} and f._seen == {}
    finally:
        tmp_path.chmod(0o755)
    assert f.new(here) == f.new(here) == f.new(here) == {}


def test_folder_names(tmp_path, s, monkeypatch):
    monkeypatch.setattr(schedule.Path, "home", lambda: tmp_path)
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "work").mkdir()
    assert "in Downloads: sort it" in s.handle("when a new file appears in downloads, sort it")
    assert "in work" in s.handle("when a new file appears in work, sort it", [str(tmp_path / "work")])
    assert "couldn't find a folder" in s.handle("when a new file appears in the moon, sort it")


def test_only_one_jester_runs_them(tmp_path):
    import subprocess
    import sys
    lock = Lock(tmp_path / "l")
    assert lock.take() and lock.take()
    code = f"from jester_core.schedule import Lock; print(Lock({str(tmp_path / 'l')!r}).take())"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "False"
    lock.release()
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "True"


def test_wait_is_short_enough(s):
    assert s.wait_s() == 20
    s.handle("in 10 minutes open the shop")
    s.go(minutes=9, seconds=55)
    assert 4 < s.wait_s() <= 5
