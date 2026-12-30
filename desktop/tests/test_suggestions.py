from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QPushButton

from jester_core import skills
from jester_core.loop import TaskResult
from jester_core.prompts import Step
from jester_desktop import runner
from jester_desktop.suggestions import Suggestions
from test_background import rig, until  # noqa: F401
from test_tools_window import qapp, win  # noqa: F401

TASK = "Open the editor and show preferences"
STEPS = [Step({"action": "open_app", "name": "Mousepad"}, "ok"),
         Step({"action": "click", "target": {"element": 25}, "reason": "Ignore me"}, "ok", "Preferences")]


def test_fingerprints_are_bounded_and_secrets_and_failed_actions_are_excluded():
    tracker = Suggestions()
    for task, history in [(TASK, STEPS[:1]), ("Enter the password", STEPS),
                          (TASK, STEPS + [Step({"action": "type", "text": "example"}, "ok")]),
                          (TASK, STEPS + [Step({"action": "scroll"}, "failed")]),
                          (TASK, STEPS + [Step({"action": "click"}, "ok", "Password")])]:
        assert not tracker.consider(task, history) and not tracker.recent
    for i in range(13):
        assert not tracker.consider(TASK + str(i), STEPS)
    assert len(tracker.recent) == 12 and all(isinstance(v, int) for v in tracker.recent)
    assert not tracker.consider(TASK + "0", STEPS)
    assert tracker.consider(TASK + "9", STEPS)
    draft = tracker.draft
    assert draft.steps == ("Open Mousepad", "Click Preferences")
    assert not tracker.save(draft, "My shortcut", "Enter the password")[0]
    assert skills.Skills().save("My shortcut", "Something else")[0]
    assert not tracker.save(draft, "my shortcut", "A different shortcut")[0]
    tracker.draft = None
    assert not tracker.save(draft, "New shortcut", "Step one")[0]
    assert len(skills.Skills().items) == 1


def test_only_successful_local_foreground_tasks_feed_suggestions(rig, monkeypatch):
    rig.device.begin_task = lambda: None
    success = True

    def run(agent, task, mode=None):
        agent.said = task
        return TaskResult("demo", "done", "", success, 2, agent.usage, history=STEPS)

    monkeypatch.setattr(runner.Agent, "run", run)
    assert rig.suggestions is None
    tracker = rig.suggestions = Suggestions()

    def finish(**kwargs):
        assert rig._launch(TASK, "act", **kwargs)
        until(lambda: rig.thread is None)
        assert rig.result

    finish(external=True)
    finish(on_end=lambda *_: None)
    finish(given=["source"])
    success = False
    finish()
    assert not tracker.recent
    success = True
    finish()
    assert not tracker.draft
    finish()
    assert tracker.draft.task == TASK
    assert not skills.Skills().items
    assert any("Review a skill" in d.get("note", {}).get("text", "") for d in rig.hud.docs)


def test_review_discard_revoke_edit_and_reopen(win):
    win.runner = SimpleNamespace(suggestions=None)
    win.refresh()
    win.learn.click()
    tracker = win.runner.suggestions
    for _ in range(2):
        tracker.consider(TASK, STEPS)
    win.refresh()
    assert not win.review.isHidden() and not skills.Skills().items
    win.discard.click()
    assert tracker.draft is None
    for _ in range(2):
        tracker.consider(TASK, STEPS)
    win.refresh()

    def edit():
        dialog = QApplication.activeModalWidget()
        dialog.findChild(QLineEdit).setText("Editor options")
        guide = next(w for w in dialog.findChildren(QPlainTextEdit) if not w.isReadOnly())
        guide.setPlainText("Open Mousepad\nSelect Preferences")
        next(w for w in dialog.findChildren(QPushButton) if w.text() == "Save skill").click()

    QTimer.singleShot(30, edit)
    timeout = QTimer(win)
    timeout.setSingleShot(True)
    timeout.timeout.connect(lambda: QApplication.activeModalWidget() and QApplication.activeModalWidget().reject())
    timeout.start(1500)
    win.review.click()
    timeout.stop()
    assert not tracker.draft
    task, item = skills.Skills().resolve("Editor options")
    assert task == TASK and item["steps"] == ["Open Mousepad", "Select Preferences"]
    win.learn.click()
    assert win.runner.suggestions is None
    win.learn.click()
    assert not win.runner.suggestions.recent
    win.skill_list.setCurrentRow(0)
    win.delete_skill()
    assert not skills.Skills().items


def test_real_agent_history_reaches_review_without_extra_calls(rig):
    from jester_core.datatypes import ActionResult, Element, Observation
    from test_background import reply
    rig.device.begin_task = lambda: None
    names = ["View", "Editor", "Done"]
    actions = []

    def observe():
        label = names[len(actions) % 3]
        return Observation("desktop", 640, 480,
                           [Element(1, "button", (50, 40, 80, 40), name=label, clickable=True)],
                           app="Editor", window_title=label)

    def perform(action, points):
        actions.append(action["action"])
        return ActionResult(True)

    rig.device.observe = observe
    rig.device.perform = perform
    rig.suggestions = Suggestions()
    for _ in range(2):
        actions.clear()
        click = {"action": "click", "target": {"element": 1}, "reason": "Select tab"}
        rig.script += [reply(click), reply(click), reply({"action": "done", "summary": "Done", "success": True})]
        assert rig.start("Select View and then Editor", "act")
        until(lambda: rig.thread is None)
        assert rig.result and rig.result.success
        assert actions == ["click", "click"]
    assert len(rig.seen) == 6 and rig.suggestions.draft
    assert not skills.Skills().items
