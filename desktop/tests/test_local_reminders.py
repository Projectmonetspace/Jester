from jester_core import reminders
from test_background import rig  # noqa: F401


def test_local_reminder_never_submitted_to_planner_or_spoken(rig, monkeypatch):
    spoken, tasks, cards = [], [], []
    rig.ui.say = spoken.append
    monkeypatch.setattr(rig, "start", lambda text, mode: tasks.append(text))
    monkeypatch.setattr(rig.hud, "post", cards.append)
    cmd = "Remind me when I mention the library to bring the books."
    assert rig.submit(cmd) == "answer"
    assert "Turn on" in cards[-1]["reply"] and not tasks
    rig.cfg.memory["context_reminders"] = True
    assert rig.submit(cmd) == "answer"
    assert rig.submit("check the library hours") == "start"
    assert "local reminder" in cards[-1]["note"]["text"]
    assert rig.submit("show my reminder") == "answer"
    assert cards[-1]["reply"] == "bring the books"
    assert tasks == ["check the library hours"] and not spoken and not rig.seen


def test_disabled_no_matching_or_storage(rig, monkeypatch):
    def unexpected(*a):
        raise AssertionError
    monkeypatch.setattr(reminders.Reminders, "match", unexpected)
    monkeypatch.setattr(rig, "start", lambda text, mode: True)
    assert rig.submit("scroll down") == "start"
