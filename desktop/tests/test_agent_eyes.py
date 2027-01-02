"""What a connected program is shown: only what you share, and how little of it. The screen is played; the real one is in bench/agent_eyes.py."""
import base64
import io
import json
import sys
import time
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from jester_core.config import load
from jester_core.datatypes import Element, Observation
from jester_core.loop import TaskResult
from jester_core.usage import UsageTracker
from jester_desktop import agent_eyes, agent_tools, launcher, native
from jester_desktop.app import ensure_qapp
from jester_desktop.launcher import Window
from test_agent_link import Runner, decide, linked, session, until

SIZE = (800, 600)


class Map:
    def rect_from_input(self, x, y, w, h):
        return (x, y, w, h)


class Screen:
    """A screen with windows: the front one first. Every window is filled with a colour of its own."""

    def __init__(self):
        self.windows = [Window(1, "Notes - Editor", "editor"), Window(2, "Inbox - Mail", "mail")]
        self.places = {1: (100, 100, 400, 300), 2: (0, 0, 800, 600)}
        self.colors = {1: "white", 2: "green", 3: "red", 4: "blue"}
        self.controls = [Element(1, "button", (110, 110, 60, 20), "Save", clickable=True), Element(2, "text_field", (110, 140, 200, 20), "Name", "Sam", editable=True),
                         Element(3, "button", (600, 20, 60, 20), "Delete mail", clickable=True)]
        self.looks = 0
        self.map, self.link, self.page, self.timings = Map(), None, None, {}

    def image(self):
        im = Image.new("RGB", SIZE, "black")
        for w in reversed(self.windows):
            x, y, a, b = self.places[w.id]
            ImageDraw.Draw(im).rectangle((x, y, x + a - 1, y + b - 1), fill=self.colors[w.id])
        return im

    def observe(self):
        self.looks += 1
        return Observation("desktop", *SIZE, [Element(**vars(e)) for e in self.controls], time.time(), self.windows[0].app, self.windows[0].title, True, self.image())

    def _picture(self):
        self.looks += 1
        return SimpleNamespace(image=self.image(), map=self.map), False

    def end_task(self):
        self.gone = True


@pytest.fixture
def screen(monkeypatch):
    s = Screen()
    monkeypatch.setattr(launcher, "_list", lambda: list(s.windows))
    monkeypatch.setattr(launcher, "with_keyboard", lambda: s.windows[0])
    monkeypatch.setattr(launcher, "in_front", lambda: s.windows[0])
    monkeypatch.setattr(launcher, "bounds", lambda ids: {i: s.places[i] for i in ids if i in s.places})
    monkeypatch.setattr(agent_eyes.Eyes, "_device", lambda self: setattr(self, "device", s) or s)
    monkeypatch.setattr(agent_eyes.Eyes, "_parts", lambda self: (1280, 70, 0.02, 0.05))
    return s


@pytest.fixture
def link(screen):
    app = ensure_qapp()
    runner = Runner()
    runner.cfg = load(None)
    runner.device = screen
    server = linked(runner, run="direct")
    server.choose(server.p, share="demand")
    yield server
    server.close()
    app.processEvents()


def see(s, tool="jester_observe", **args):
    """What the program gets, with the picture as an image."""
    t = s.call(tool, args)
    if "task_id" not in t:
        return t, None
    until(lambda: s.tickets[t["task_id"]].over)
    image = s.tickets[t["task_id"]].image
    return s.call("jester_status", {"task_id": t["task_id"]}), image and Image.open(io.BytesIO(image[1]))


def near(pixel, color):
    return all(abs(a - b) < 12 for a, b in zip(pixel, color))


def test_controls_are_enough_and_the_rest_of_the_screen_isnt_told(link):
    got, image = see(session(link))
    assert got["state"] == "done" and got["app"] == "editor" and image is None
    assert got["controls"] == ["[1] button “Save”", "[2] text field “Name” = “Sam”"] and "mail" not in json.dumps(got).lower()


def test_a_window_without_a_title_is_shown_too_and_nothing_behind_it_covers_it(link, screen, monkeypatch):
    monkeypatch.setattr(launcher, "_list", lambda: screen.windows[1:])       # Windows lists only windows that have a title
    got, image = see(session(link), detail="both")
    assert got["state"] == "done" and got["controls"] and near(image.getpixel((image.width // 2, image.height // 2)), (255, 255, 255))


def test_a_button_is_never_left_out_for_mere_text(link, screen):
    screen.controls = [Element(i, "text", (110, 110, 60, 20), f"0000 {i}") for i in range(1, 150)] + [Element(150, "button", (110, 140, 60, 20), "Equals", clickable=True)]
    got, _ = see(session(link))
    assert got["controls"][0] == "[1] text “0000 1”" and got["controls"][-1] == "[150] button “Equals”" and len(got["controls"]) + got["more"] == 150


def test_an_answer_with_a_picture_has_no_second_form_that_hides_it(link):
    """Real Codex 0.180.0 gives its model only structuredContent where there is one: no picture ever arrived."""
    s = session(link)
    s.initialized = s.ready = True

    def answer(**args):
        t = s.call("jester_observe", args)
        until(lambda: s.tickets[t["task_id"]].over)
        return s.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "jester_status", "arguments": {"task_id": t["task_id"]}}})["result"]
    got = answer(detail="both")
    assert [c["type"] for c in got["content"]] == ["text", "image"] and "structuredContent" not in got and json.loads(got["content"][0]["text"])["controls"]
    got = answer(detail="elements")
    assert [c["type"] for c in got["content"]] == ["text"] and got["structuredContent"]["state"] == "done"


def test_a_picture_is_only_of_the_window_in_front(link, screen):
    _, image = see(session(link), detail="image")
    assert image.size == (400, 300) and all(near(image.getpixel(p), (255, 255, 255)) for p in ((2, 2), (397, 2), (200, 297)))
    screen.windows.insert(0, Window(3, "Secret", "other"))              # lies over it, but the keyboard is in the editor
    screen.places[3] = (400, 300, 300, 200)
    launcher.with_keyboard = lambda: screen.windows[1]
    got, image = see(session(link), detail="image")
    assert got["app"] == "other" or near(image.getpixel((380, 280)), (0, 0, 0))


def test_the_whole_screen_only_if_you_allow_it(link):
    s = session(link)
    _, image = see(s, detail="image", area="screen")
    assert image.size == (400, 300)
    link.choose(link.p, whole=True)
    _, image = see(s, detail="image", area="screen")
    assert image.size == SIZE and near(image.getpixel((790, 590)), (0, 128, 0))


def test_the_desktop_is_called_that(link, screen, monkeypatch):
    """Codex said that it saw "an Explorer window with desktop items"."""
    link.choose(link.p, whole=True)
    screen.windows[0] = Window(1, "Program Manager", "explorer")
    got, _ = see(session(link))
    assert "desktop" in got["window"]
    assert [w["app"] for w in see(session(link), "jester_windows")[0]["windows"]] == ["mail"]
    screen.windows[0] = Window(1, "Calculator", "ApplicationFrameHost")
    assert see(session(link), "jester_windows")[0]["windows"][0]["app"] == see(session(link))[0]["app"] == "Calculator"


@pytest.mark.parametrize("front", ["", "Jester"])
def test_the_desktop_can_be_seen_with_no_window_in_front_but_nothing_of_jesters(link, screen, monkeypatch, front):
    """On a real Mac Jester itself is the program in front once all others are hidden: the desktop couldn't be looked at."""
    nobody, observe = Window(0, "", ""), screen.observe
    monkeypatch.setattr(launcher, "with_keyboard", lambda: nobody)

    def jesters():
        o = observe()
        o.app, o.window_title = front, front and "Jester · Settings"
        return o
    screen.observe = jesters
    monkeypatch.setattr(link, "_own_windows", lambda: [(100, 100, 400, 300)])
    got, image = see(session(link), area="screen")
    assert got["state"] == "unavailable" and image is None                     # the whole screen isn't shared
    link.choose(link.p, whole=True)
    link.runner.cfg.observation["never_share"] = ["mail"]
    got, image = see(session(link), area="screen", detail="both")
    assert got["state"] == "done" and image.size == SIZE and near(image.getpixel((790, 590)), (0, 0, 0))      # what you left out stays out
    assert near(image.getpixel((300, 250)), (0, 0, 0)) and "controls" not in got and "desktop" in got["window"]
    assert not any(w in json.dumps(got) for w in ("Save", "Sam", "Settings"))


def test_asking_for_the_whole_screen_shows_it(link):
    link.choose(link.p, whole=True)
    assert see(session(link), area="screen")[1].size == SIZE and see(session(link))[1] is None


@pytest.mark.parametrize("app,title,setting", [("KeePassXC", "x", {}), ("editor", "x", {"blocked_apps": ["editor"]}), ("firefox", "Online Banking - Firefox", {}),
                                               ("editor", "x", {"never_share": ["edit"]})])
def test_what_is_never_shown(link, screen, app, title, setting):
    link.runner.cfg.safety["blocked_apps"] = setting.get("blocked_apps", [])
    link.runner.cfg.observation["never_share"] = setting.get("never_share", [])
    screen.windows[0] = Window(1, title, app)
    link.choose(link.p, whole=True)
    for args in ({"detail": "both"}, {"detail": "both", "area": "screen"}):
        got, image = see(session(link), **args)
        assert got["state"] == "unavailable" and "doesn't share" in got["reason"] and image is None and title not in json.dumps(got), args
    # Behind another window it is black in the picture of the whole screen, and not in the list of windows.
    screen.windows.insert(0, Window(4, "Paint", "paint"))
    screen.places[4] = (0, 0, 90, 90)
    got, image = see(session(link), detail="both", area="screen")
    assert near(image.getpixel((300, 250)), (0, 0, 0)) and near(image.getpixel((790, 590)), (0, 128, 0)) and "Save" not in json.dumps(got)
    assert app not in json.dumps(see(session(link), "jester_windows")[0])


def test_passwords_and_keys_stay_here(link, screen):
    screen.controls = [Element(1, "text_field", (110, 110, 200, 40), "Password", "hunter2", editable=True, password=True, filled=True),
                       Element(2, "text", (110, 200, 200, 20), "sk-" + "abcdefghijklmnopqrstuvwxyz0123"), Element(3, "button", (110, 300, 50, 20), "OK", clickable=True)]
    got, image = see(session(link), detail="both")
    said = json.dumps(got)
    assert "hunter2" not in said and "abcdefghij" not in said and "(hidden)" in said and near(image.getpixel((50, 25)), (0, 0, 0))


def test_jesters_own_windows_are_covered(link, screen, monkeypatch):
    monkeypatch.setattr(link, "_own_windows", lambda: [(200, 200, 50, 50)])
    _, image = see(session(link), detail="image")
    assert near(image.getpixel((125, 125)), (0, 0, 0)) and near(image.getpixel((90, 125)), (255, 255, 255))


def test_nothing_new_is_said_in_a_word(link, screen):
    s = session(link)
    first, _ = see(s, detail="both")
    again, image = see(s, detail="both", since=first["view"])
    assert again["unchanged"] and again["view"] == first["view"] and image is None and len(json.dumps(again)) < 200
    screen.colors[1] = "yellow"
    now, image = see(s, detail="both", since=first["view"])
    assert "unchanged" not in now and image is not None


def test_places_in_a_picture_are_places_on_the_screen(link):
    s = session(link)
    see(s, detail="image")
    link.set_policy(link.p, "full", 15, ["control"])
    assert s.call("jester_act", {"steps": [{"do": "click", "x": 200, "y": 150}], "observe": "none"})["state"] == "running"
    assert link.runner.direct.steps[0]["target"] == {"x": pytest.approx(300 / 800, abs=0.001), "y": pytest.approx(250 / 600, abs=0.001)}
    link.runner.finished(TaskResult("", "done", "1 step done", True, 1, UsageTracker(), plain=True), False)
    until(lambda: s.latest.over)
    _, image = see(s, region=[100, 100, 50, 40])
    assert image.size == (50, 40)
    s.call("jester_act", {"steps": [{"do": "click", "x": 0, "y": 0}]})
    assert link.runner.direct.steps[0]["target"] == {"x": pytest.approx(200 / 800, abs=0.001), "y": pytest.approx(200 / 600, abs=0.001)}


def test_places_still_mean_the_last_picture_after_answers_without_one(link, screen):
    s = session(link)
    see(s, detail="image")
    for i in range(4):
        screen.controls[0].name = f"Save {i}"
        assert "controls" in see(s, detail="elements")[0]
    link.set_policy(link.p, "full", 15, ["control"])
    assert s.call("jester_act", {"steps": [{"do": "click", "x": 200, "y": 150}], "observe": "none"})["state"] == "running"
    link.runner.finished(TaskResult("", "done", "1 step done", True, 1, UsageTracker(), plain=True), False)
    until(lambda: s.latest.over)
    screen.places[1] = (120, 100, 400, 300)                     # the window was moved: that picture says nothing about it any more
    see(s, detail="elements")
    with pytest.raises(ValueError, match="get one first"):
        s.call("jester_act", {"steps": [{"do": "click", "x": 200, "y": 150}]})


def test_an_action_answers_with_the_screen_when_you_share_that(link, screen):
    link.choose(link.p, share="after")
    link.set_policy(link.p, "full", 15, ["apps"])
    s = session(link)
    t = s.call("jester_open_app", {"app": "Editor"})
    link.runner.finished(TaskResult("", "done", "Opened Editor", True, 1, UsageTracker(), plain=True), False)
    until(lambda: s.latest.over)
    got = s.call("jester_status", {"task_id": t["task_id"]})
    assert got["state"] == "done" and got["summary"] == "Opened Editor" and got["controls"] and got["app"] == "editor"
    screen.windows[0] = Window(1, "x", "Bitwarden")                     # the action counts, though what is there now isn't shown
    t = s.call("jester_open_app", {"app": "Editor"})
    link.runner.finished(TaskResult("", "done", "Opened Editor", True, 1, UsageTracker(), plain=True), False)
    until(lambda: s.latest.over)
    got = s.call("jester_status", {"task_id": t["task_id"]})
    assert got["state"] == "done" and "controls" not in got and "doesn't share" in got["screen"]


def test_no_picture_is_kept_with_what_is_over(link, screen):
    link.choose(link.p, share="after")
    link.set_policy(link.p, "full", 15, ["control"])
    s = session(link)
    see(s, detail="image")
    s.call("jester_act", {"steps": [{"do": "click", "x": 20, "y": 20}]})
    t = s.latest
    assert t.work.what.args["seen"].image is not None                  # its steps are checked against it
    link.runner.finished(TaskResult("", "done", "1 step done", True, 1, UsageTracker(), plain=True), False)
    until(lambda: t.over)
    assert t.seen is None and "seen" not in t.work.what.args


def test_waiting_ends_with_the_change_or_says_there_was_none(link, screen):
    s = session(link)
    got, _ = see(s, "jester_wait", until="change", seconds=0.2)
    assert got["happened"] is False and got["state"] == "done"
    t = s.call("jester_wait", {"until": "text", "text": "ready", "seconds": 10})
    until(lambda: screen.looks > 4)
    screen.controls.append(Element(4, "text", (110, 200, 50, 20), "It is  Ready"))
    until(lambda: s.latest.over, 3)
    assert s.call("jester_status", {"task_id": t["task_id"]})["happened"] is True
    t = s.call("jester_wait", {"until": "gone", "text": "ready", "seconds": 10})
    s.call("jester_cancel", {"task_id": t["task_id"]})
    before = screen.looks
    time.sleep(0.15)
    assert screen.looks <= before + 1


def test_you_see_it_first_if_you_want_to(link):
    link.choose(link.p, look_first=True)
    s = session(link)
    for yes in (False, True):
        s.call("jester_observe", {"detail": "image"})
        until(lambda: link.box)
        assert s.latest.image is None
        decide(link, yes)
        assert (s.latest.image is not None) is yes and s.state == ("done" if yes else "denied")


def test_off_means_no_look_at_all(link, screen):
    link.choose(link.p, share="off")
    s = session(link)
    assert s.call("jester_observe", {})["state"] == "unavailable" and not screen.looks
    link.choose(link.p, share="demand")
    t = s.call("jester_wait", {"until": "change", "seconds": 5})
    link.choose(link.p, share="off")                                    # switched off while it looks: nothing of it is given away
    until(lambda: s.tickets[t["task_id"]].over)
    assert s.latest.image is None and "controls" not in s.latest.outcome
    link.take(link.p)
    until(lambda: link.eyes is None and getattr(screen, "gone", False))      # a look that was still running lets go of it when it ends


def test_no_pictures_when_your_settings_say_never(link):
    link.runner.cfg.observation["send_image"] = "never"
    got, image = see(session(link))
    assert got["controls"] and image is None
    assert see(session(link), detail="image")[0]["state"] == "unavailable"


def test_the_live_view_tells_of_changes_only_while_somebody_follows(link, screen):
    class Pipe:
        def __init__(self):
            self.sent = []

        def write(self, line):
            self.sent.append(json.loads(line))

        def bytesToWrite(self):
            return 0

        def abort(self):
            pass
        deleteLater = abort
    pipe = Pipe()
    s = link.peers[pipe] = session(link)
    s.initialized = s.ready = True

    def ask(method, **params):
        pipe.sent.clear()
        link._reply(pipe, {"jsonrpc": "2.0", "id": 5, "method": method, "params": params})
        until(lambda: any(m.get("id") == 5 for m in pipe.sent))
        return next(m for m in pipe.sent if m.get("id") == 5)
    assert ask("resources/list")["result"]["resources"] == [] and "error" in ask("resources/subscribe", uri=agent_eyes.LIVE)
    link.choose(link.p, share="live")
    assert ask("resources/list")["result"]["resources"][0]["uri"] == agent_eyes.LIVE
    time.sleep(0.2)
    assert not screen.looks and not link.live.isActive()                # allowed, and still nothing is looked at
    assert ask("resources/subscribe", uri=agent_eyes.LIVE)["result"] == {}
    until(lambda: link.eyes.follows.get(s))
    pipe.sent.clear()
    time.sleep(0.2)
    ensure_qapp().processEvents()
    assert not pipe.sent
    screen.colors[1] = "orange"
    until(lambda: pipe.sent)
    assert pipe.sent[0]["method"] == "notifications/resources/updated"
    got = ask("resources/read", uri=agent_eyes.LIVE)["result"]["contents"]
    assert json.loads(got[0]["text"])["app"] == "editor" and Image.open(io.BytesIO(base64.b64decode(got[1]["blob"]))).size == (400, 300)
    link.take(link.p)
    until(lambda: not link.live.isActive())
    assert "error" in ask("resources/read", uri=agent_eyes.LIVE)


@pytest.mark.parametrize("steps", [[], [{"do": "fly"}], [{"do": "click"}], [{"do": "click", "element": 77}], [{"do": "click", "x": 5, "y": 5}], [{"do": "keys", "keys": []}],
                                   [{"do": "type"}], [{"do": "type", "text": "a\x1b"}], [{"do": "scroll"}], [{"do": "wait", "seconds": 60}], [{"do": "open_app", "app": "Jester"}],
                                   [{"do": "click", "element": 1, "extra": 1}], [{"do": "click", "element": 1}] * 11])
def test_steps_that_make_no_sense(link, steps):
    s = session(link)
    see(s)
    with pytest.raises(ValueError):
        s.call("jester_act", {"steps": steps})
    assert not link.runner.actions


def test_a_place_counted_in_thousandths(link):
    """Real models said y 631 in a picture 510 high: many of them count in thousandths, whatever the size."""
    s = session(link)
    see(s, detail="image")
    link.set_policy(link.p, "full", 15, ["control"])
    steps = [{"do": "click", "x": 500, "y": 631}]
    with pytest.raises(ValueError, match="400 × 300 pixels.* places: “thousandths”"):
        s.call("jester_act", {"steps": steps})
    assert s.call("jester_act", {"steps": steps, "places": "thousandths"})["state"] == "running"
    assert link.runner.direct.steps[0]["target"] == {"x": pytest.approx((100 + 200) / 800, abs=0.002), "y": pytest.approx((100 + 189.3) / 600, abs=0.002)}
    for bad in ({"places": "inches"}, {"places": "thousandths", "steps": [{"do": "click", "x": 1001, "y": 5}]}, {"steps": [{"do": "click", "element": 1, "x": 98, "y": 31}]}):
        with pytest.raises(ValueError):
            s.call("jester_act", {"steps": steps, **bad})


def test_what_is_asked_about_steps(link, screen):
    """Ask for approval: one question for all of them, in words. What leads out of the program or closes something isn't covered by an earlier yes."""
    s = session(link)
    with pytest.raises(ValueError, match="Look first"):
        s.call("jester_act", {"steps": [{"do": "type", "text": "x"}]})
    see(s)
    t = s.call("jester_act", {"steps": [{"do": "click", "element": 1}, {"do": "type", "text": "hello"}]})
    assert t["state"] == "pending" and "In editor: click “Save”; type “hello”" in link.box.text()
    decide(link, True)
    link.runner.finished(TaskResult("", "done", "2 steps done", True, 2, UsageTracker(), plain=True), False)
    until(lambda: s.latest.over)
    see(s)
    assert s.call("jester_act", {"steps": [{"do": "type", "text": "more"}]})["state"] == "running"
    link.runner.finished(TaskResult("", "done", "1 step done", True, 1, UsageTracker(), plain=True), False)
    until(lambda: s.latest.over)
    for steps in ([{"do": "keys", "keys": ["cmd" if sys.platform == "darwin" else "ctrl", "w"]}], [{"do": "keys", "keys": ["super", "r"]}], [{"do": "open_app", "app": "Terminal"}, {"do": "type", "text": "ls"}]):
        assert s.call("jester_act", {"steps": steps})["state"] == "pending", steps
        decide(link, False)


@pytest.mark.parametrize("app", ["Taskmgr", "setup"])
def test_a_window_with_administrator_rights_is_shown_and_said_so(link, screen, monkeypatch, app):
    """Codex opened a real Task Manager and could only say that its details weren't exposed."""
    screen.windows[0] = Window(1, "Task Manager", app)
    monkeypatch.setattr(native, "above", lambda h: h == 1)
    got, image = see(session(link))
    assert image is not None and "administrator" in got["note"] and ("jester_load" in got["note"]) == (app == "Taskmgr")
    assert "Restart as administrator" in got["note"] and ("new conversation" in got["note"]) == (app == "Taskmgr")
    assert "administrator" in see(session(link), detail="elements")[0]["note"]
    monkeypatch.setattr(native, "above", lambda h: False)
    assert "note" not in see(session(link))[0]


def test_what_keeps_the_computer_busy(link, screen, monkeypatch):
    from jester_desktop import load
    link.runner.cfg.observation["never_share"] = ["diary"]
    asked = []

    def read(hidden, cancelled, seconds=1.0):
        asked.append([n for n in ("chrome", "diary", "KeePass", "Jester") if hidden(n)])
        return {"processor_percent": 97, "programs": [{"app": "chrome", "processor_percent": 90.0, "memory_mb": 2000}]}
    monkeypatch.setattr(load, "read", read)
    got = see(session(link), "jester_load")[0]
    assert got["state"] == "done" and got["programs"][0]["app"] == "chrome" and asked == [["diary", "KeePass"]] and not screen.looks
    monkeypatch.setattr(load, "read", lambda *a: (_ for _ in ()).throw(OSError("x")))
    assert see(session(link), "jester_load")[0]["state"] == "unavailable"
    link.choose(link.p, share="off")
    assert "jester_load" not in {t["name"] for t in session(link).tools()}


def test_the_list_of_tools_stays_small():
    """A program pays for it in every one of its model's turns."""
    assert len(json.dumps(agent_tools.offered("direct", "demand", False, False))) < 13_100


def test_looking_sets_up_no_keyboard_of_its_own(monkeypatch):
    """A look runs beside the main thread, and there macOS ends a program that sets up a keyboard."""
    from jester_desktop import device
    hands = SimpleNamespace(release_all=lambda: pytest.fail("a look let go of what an action holds"))
    monkeypatch.setattr(device, "InputDriver", lambda *a: pytest.fail("a second keyboard"))
    mine = SimpleNamespace(cfg={}, input=hands)
    eyes = agent_eyes.Eyes.__new__(agent_eyes.Eyes)
    eyes.device, eyes.page, eyes.runner = None, None, SimpleNamespace(device=mine)
    got = eyes._device()
    assert got.input is hands
    got.end_task()
