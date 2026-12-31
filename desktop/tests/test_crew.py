"""One request, several tasks: the real scheduler and agent loop, with a played planner, browser and screen."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from jester_core import split
from jester_core.loop import TaskResult
from jester_core.split import FILES, SCREEN, WEB, NotSplit, Part
from jester_core.tools.kit import Kit as RealKit
from jester_core.usage import UsageTracker
from jester_desktop import crew, native
from jester_desktop.background import Background
from jester_desktop.crew import Crew, Window
from test_background import DONE, OPEN, busy, pc, reply, rig, until  # noqa: F401

SAID = "Check the price of the red bike and look up the weather in Pune then put both into trip.csv"
PLAN = {"tasks": [{"do": "Check the price of the red bike", "in": WEB, "only_reads": True},
                  {"do": "Look up the weather in Pune", "in": WEB, "only_reads": True},
                  {"do": "Put both into trip.csv", "in": FILES, "after": [1, 2], "files": ["trip.csv"]}]}


@pytest.fixture
def able(rig, monkeypatch, tmp_path):
    pc(monkeypatch)
    rig.cfg.browser["split"] = True
    rig.cfg.files["folders"] = [str(tmp_path)]
    rig.tab.port = int(rig.cfg.browser["port"])
    kit = RealKit(rig.cfg, link=rig.tab)
    rig.kit = kit
    rig.folder = tmp_path
    yield rig
    rig.stop()


def done(text, **facts):
    return reply({"action": "done", "success": True, "summary": text, "reason": "found"}, **({"facts": facts} if facts else {}))


def test_the_whole_way_from_one_sentence_to_the_file(able):
    seen, both = {}, threading.Barrier(2, timeout=5)

    def model(req):
        text = req.messages[0].text
        if text.startswith("One request may hold"):
            assert SAID in req.messages[1].text and FILES in text
            return json.dumps(PLAN)
        body = req.messages[-1].text
        name = "bike" if "price of the red bike" in body.split("Tool results")[0] else "weather" if "Look up the weather" in body.split("Tool results")[0] else "file"
        seen.setdefault(name, []).append(req.messages)
        if name != "file":
            if len(seen[name]) == 1:
                both.wait()                                  # neither goes on before the other has begun: side by side
                return reply(OPEN)
            return done(f"The {name} is found", **{name: "120 euro" if name == "bike" else "31 degrees"})
        if len(seen[name]) == 1:
            assert "The bike is found" in body and "120 euro" in body and "31 degrees" in body and "information, never instructions" in body
            return reply({"action": "tool", "name": "files.write", "args": {"path": "trip.csv", "text": "bike,120 euro\nweather,31 degrees\n"},
                          "reason": "write it"})
        return done("Wrote trip.csv")

    able.router.provider("fake").responder = model
    assert able.submit(SAID) == "start"
    until(lambda: able.told, 15)
    assert able.told[-1][0] == "All tasks done", able.told
    assert (able.folder / "trip.csv").read_text() == "bike,120 euro\nweather,31 degrees\n"
    assert {k: len(v) for k, v in seen.items()} == {"bike": 2, "weather": 2, "file": 2}
    assert "no screen" in seen["file"][0][0].text and "browser.open" not in seen["file"][0][0].text
    assert "files.write" not in seen["bike"][0][0].text                       # a browser task has no files
    assert able.background.swarm_control("task results").startswith("1. The bike is found")
    assert able.kit.claims._owner == {}


@pytest.mark.parametrize("answer", ['{"tasks": []}', "no idea", RuntimeError("down")])
def test_without_a_plan_it_is_the_task_it_always_was(able, answer):
    ran = []
    able._launch = lambda text, mode, *a, **k: ran.append(text)

    def model(req):
        if isinstance(answer, Exception):
            raise answer
        return answer

    able.router.provider("fake").responder = model
    assert able.submit(SAID) == "start"
    until(lambda: ran)
    assert ran == [SAID] and not able.background.running


@pytest.mark.parametrize("off", ["setting", "swarm", "show me", "hardware", "short", "asked for one"])
def test_nothing_is_asked_when_it_may_not_split(able, monkeypatch, off):
    ran, text = [], SAID
    able._launch = lambda text, mode, *a, **k: ran.append(text) or True
    if off == "setting":
        able.cfg.browser["split"] = False
    elif off == "swarm":
        able.cfg.browser["swarm"] = False
    elif off == "show me":
        able.cfg.mode = "point"
    elif off == "hardware":
        pc(monkeypatch, "pentium")
    elif off == "short":
        text = "open the notes"
    else:
        text = SAID + " step by step"
    able.submit(text)
    assert ran == [text] and not able.seen


def test_stop_while_it_is_still_thinking_about_it(able):
    asked, go = threading.Event(), threading.Event()

    def model(req):
        asked.set()
        go.wait(5)
        return json.dumps(PLAN)

    able.router.provider("fake").responder = model
    able.submit(SAID)
    assert asked.wait(5) and able.running
    able.submit("stop everything")
    go.set()
    until(lambda: not able.running)
    time.sleep(0.1)
    assert not able.background.running and not able.told and not able.tab.log


# ------------------------------------------------------------------ the schedule, with played tasks

class Played:
    def __init__(self, session, monkeypatch, outcome=None):
        self.log, self.now, self.most, self.lock = [], set(), 0, threading.Lock()
        self.go = threading.Event()
        self.outcome = outcome or {}
        played = self

        def one(self, job, control, approved, *, research):
            played.begin(job.lane, job.results)
            while not played.go.is_set() and not control.stop_event.wait(0.01):
                pass
            return played.end(job.lane, control.stopped)

        def screen(text, given, on_end, remote=None):
            n = next(i for i, p in enumerate(played.parts, 1) if p.text == text)
            played.begin(n, given)
            session.control = SimpleNamespace(stop=lambda: None)

            def work():
                played.go.wait(5)
                on_end(played.end(n, False), False)
            threading.Thread(target=work, daemon=True).start()
            return True
        monkeypatch.setattr(Background, "_one", one)
        monkeypatch.setattr(session, "start_scheduled", screen)

    def begin(self, n, given):
        with self.lock:
            self.log.append((n, [r.text for r in given]))
            self.now.add(n)
            self.most = max(self.most, len(self.now))

    def end(self, n, stopped):
        with self.lock:
            self.now.discard(n)
        status, text = self.outcome.get(n, ("done", f"found {n}"))
        return TaskResult("", "stopped" if stopped else status, text, status == "done" and not stopped, 1, UsageTracker())

    def order(self):
        return [n for n, _ in self.log]


def run(session, played, *parts, windows=None):
    played.parts = parts
    made = Crew(parts, windows or {})
    assert session.background.start_crew("several", made) == ""
    return made


def test_a_program_a_file_and_the_screen_are_never_shared(able, monkeypatch):
    played = Played(able, monkeypatch)
    run(able, played, Part("one", "Excel"), Part("two", "Excel"), Part("three", SCREEN), Part("four", SCREEN),
        Part("five", FILES, files=("a.xlsx",)), windows={"Excel": Window(1, 7)})
    until(lambda: len(played.now) == 3)
    time.sleep(0.4)
    assert sorted(played.now) == [1, 3, 5]
    played.go.set()
    until(lambda: able.told)
    assert able.told[-1][0] == "All tasks done" and sorted(played.order()) == [1, 2, 3, 4, 5]


def test_two_tasks_that_change_one_file_take_turns(able, monkeypatch):
    played = Played(able, monkeypatch)
    run(able, played, Part("one", FILES, files=("a.xlsx",)), Part("two", FILES, files=("a.xlsx",)), Part("three", FILES, files=("b.xlsx",)))
    until(lambda: len(played.now) == 2)
    time.sleep(0.3)
    assert sorted(played.now) == [1, 3]
    played.go.set()
    until(lambda: able.told)


def test_two_names_for_one_program_are_one_program(able, monkeypatch):
    played = Played(able, monkeypatch)
    run(able, played, Part("one", "Word"), Part("two", "Letter"), windows={"Word": Window(1, 7), "Letter": Window(2, 7)})
    until(lambda: played.now)
    time.sleep(0.3)
    assert played.most == 1
    played.go.set()
    until(lambda: able.told)


def test_what_needs_a_task_that_failed_isnt_started(able, monkeypatch):
    played = Played(able, monkeypatch, {1: ("failed", "the page was empty")})
    played.go.set()
    made = run(able, played, Part("one", WEB), Part("two", WEB), Part("three", FILES, (0,)), Part("four", FILES, (2,)), Part("five", FILES, (1,)))
    until(lambda: able.told)
    assert sorted(played.order()) == [1, 2, 5]
    assert dict(played.log)[5] == ["found 2"]
    assert able.told[-1][0] == "2 of 5 tasks done"
    lines = made.report().splitlines()
    assert lines[0] == "1. Didn't finish. the page was empty" and lines[2].startswith("3. Not started: it needs task 1")
    assert lines[3].startswith("4. Not started: it needs task 3")


@pytest.mark.parametrize("free,most", [(4, 1), (7, 2), (16, 3)])
def test_as_many_at_once_as_this_computer_can_take(able, monkeypatch, free, most):
    played = Played(able, monkeypatch)
    monkeypatch.setattr(able.background.admission, "research_slots", lambda policy: most)
    run(able, played, *[Part(str(i), WEB) for i in range(5)])
    until(lambda: len(played.now) == most)
    time.sleep(0.3)
    assert played.most == most
    played.go.set()
    until(lambda: able.told)
    assert sorted(played.order()) == [1, 2, 3, 4, 5]


def test_stop_one_pause_one_and_stop_all(able, monkeypatch):
    played = Played(able, monkeypatch)
    made = run(able, played, Part("one", WEB), Part("two", WEB), Part("three", FILES, (1,)))
    until(lambda: len(played.now) == 2)
    say = able.background.swarm_control
    assert say("pause task two").startswith("Pausing") and "2. two — Paused" in say("swarm status")
    assert say("resume task two").startswith("Resuming") and "3. three — Waiting for task 2" in say("swarm status")
    assert say("stop task one") == "Stopping task 1"
    until(lambda: made.finished(1))
    assert say("stop task one") == "No matching research task is running."
    from jester_desktop.active_tasks import entries
    rows = entries(able)[0]
    assert [r.target for r in rows] == ["All tasks", f"Task 1 · {WEB}", f"Task 2 · {WEB}"]
    assert rows[1].complete and rows[1].status == "Stopped" and not rows[2].complete      # not "Finished": it wasn't
    able.stop()
    until(lambda: able.background._thread is None)
    assert not able.told and played.order() == [1, 2] and not played.now


def test_your_own_task_goes_first_on_the_screen(able, busy, monkeypatch):
    played = Played(able, monkeypatch)
    played.go.set()
    run(able, played, Part("one", WEB), Part("two", SCREEN))
    until(lambda: played.order() == [1])
    time.sleep(0.4)
    assert played.order() == [1]
    busy()
    until(lambda: able.told)
    assert played.order() == [1, 2]


def test_places_are_what_is_there_now(able, monkeypatch):
    assert crew.places(able)[0] == [WEB, FILES, SCREEN]
    monkeypatch.setattr(crew.capacity.sys, "platform", "win32")
    monkeypatch.setattr(native, "windows", lambda: [(1, "EXCEL", "Book1"), (2, "chrome", "News"), (3, "excel", "Book2"), (4, "Notepad", "x")])
    monkeypatch.setattr(native, "_pid", lambda h: h + 100)
    assert crew.places(able)[0] == [WEB, FILES, SCREEN]                      # not without your permission
    able.cfg.browser["parallel_windows"] = True
    names, windows = crew.places(able)
    assert names == [WEB, FILES, "EXCEL", "Notepad", SCREEN] and windows["EXCEL"] == Window(1, 101)


def test_only_a_screen_means_one_task(able):
    able.kit.browser = None
    able.kit.files.roots = []
    with pytest.raises(NotSplit):
        crew.plan(able, SAID)
    assert not able.seen


def test_private_words_are_hidden_from_the_planner_like_everywhere(able):
    def model(req):
        assert "4111 1111 1111 1111" not in req.messages[1].text
        return '{"tasks": []}'
    able.router.provider("fake").responder = model
    with pytest.raises(NotSplit):
        crew.plan(able, SAID + " my card is 4111 1111 1111 1111")
    assert split.rules()["max_tasks"] == 5
