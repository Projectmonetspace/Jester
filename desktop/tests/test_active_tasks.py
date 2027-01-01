from types import SimpleNamespace

from jester_core.loop import AgentControl
from jester_core.usage import UsageTracker
from jester_desktop.active_tasks import ActiveTasks, entries
from jester_desktop.app import ensure_qapp, DesktopApp
from jester_desktop.background import Background, Job
from jester_desktop.orchestrator import Orchestrator
from test_background import rig, busy  # noqa: F401


def run(lane, text):
    lane.current = Job(text)
    lane.control = AgentControl()
    lane.active_usage = UsageTracker(calls=1, cost_usd=0.01, by_model={"fake:reader": {}})
    lane.step = 2
    return lane


def test_pausing_and_stopping_with_both_lanes_and_a_queue(rig):
    app = ensure_qapp()
    a = run(rig.background, "Museum opening hours")
    b = run(a._second_lane(), "Gallery opening hours")
    b.active_usage.unknown_cost_calls = 1
    b.queue.append(Job("News"))
    w = ActiveTasks(rig)
    assert not w.timer.isActive()
    w.show()
    app.processEvents()
    assert w.timer.isActive() and len(w.rows) == 2
    assert w.count.text() == "2 active   ·   1 queued"
    assert "fake:reader" in w.detail.toPlainText()
    assert "$0.0200 + unpriced" in w.total.text()
    w.listing.setCurrentRow(1)
    w.toggle.click()
    assert b.control.paused and not a.control.paused
    w.pause_all.click()
    assert b.control.paused and a.control.paused
    w.pause_all.click()
    assert b.control.paused and not a.control.paused           # paused by itself before: that is still what you want
    w.toggle.click()
    assert not b.control.paused
    w.pause_all.click()
    w.pause_all.click()
    assert not b.control.paused and not a.control.paused
    w.end.click()
    assert b.control.stopped and not a.control.stopped and len(b.queue) == 1
    w.stop_all()
    assert a.control.stopped and not b.queue
    w.close()
    assert not w.timer.isActive() and not w.rows and not w.detail.toPlainText()


def test_late_selection_approval_and_task_identity(rig):
    lane = run(rig.background, "First")
    entry = entries(rig)[0][0]
    lane.ui = SimpleNamespace(card={"state": "approval"})
    entry.apply("pause")
    assert not lane.control.paused
    run(lane, "First")
    entry.apply("stop")
    assert not lane.control.stopped
    lane.ui = None


def test_team_findings_and_count(rig):
    team = Orchestrator()
    lane = run(rig.background, "Research")
    lane.current.team = team
    team.children = tuple(run(Background(rig, transient=True), text) for text in ("Museum", "Gallery"))
    team._outcomes[1] = "Finished"
    team._findings[1] = "Open Friday"
    team.children[0].sources.append("museum.example")
    fake = SimpleNamespace(session=rig, hud=SimpleNamespace(view=SimpleNamespace(), update=lambda: None))
    DesktopApp._tasks_changed(fake)
    assert fake.hud.view.task_count == 2
    group, a, b = entries(rig)[0]
    assert a.complete and "Open Friday" in a.details() and "museum.example" in a.details()
    assert not b.complete
    b.apply("stop")
    assert team.children[1].control.stopped and not lane.control.stopped
    group.apply("stop")
    assert team._cancelled.is_set()


def test_foreground_resume_cannot_answer_a_card_or_drop_queue(rig, busy):
    rig.current = "Work"
    rig.control = AgentControl()
    rig.queue.append(("Next", None))
    item = entries(rig)[0][0]
    item.apply("pause")
    assert rig.control.paused
    rig.ui.last_state = "approval"
    item.apply("resume")
    assert rig.control.paused and rig.ui.answers.empty()
    rig.ui.last_state = "paused"
    item.apply("resume")
    assert not rig.control.paused and rig.ui.answers.empty()
    item.apply("stop")
    assert rig.control.stopped and rig.queue == [("Next", None)]


def test_virtual_cursors_are_independent_and_cleared_on_reassignment(rig):
    from jester_desktop.background import BackgroundInteraction
    app = ensure_qapp()
    a = run(rig.background, "One")
    b = run(a._second_lane(), "Two")
    for lane in (a, b):
        lane.ui = BackgroundInteraction(lane, lane.control, None)
    a.ui.moved((0, 0), 400, 250)
    b.ui.moved((399, 249), 400, 250)
    w = ActiveTasks(rig)
    w.show()
    app.processEvents()
    icons = [w.listing.item(i).icon().pixmap(56, 32).toImage() for i in range(2)]
    assert all(not icon.isNull() for icon in icons) and icons[0] != icons[1]
    assert "last target (0, 0)" in w.detail.toPlainText()
    w.listing.setCurrentRow(1)
    assert "last target (399, 249)" in w.detail.toPlainText()
    a.ui.moved((400, 250), 400, 250)
    run(b, "Replacement")
    w.refresh()
    assert all(w.listing.item(i).icon().isNull() for i in range(2))
    w.close()
    a.ui = b.ui = None
