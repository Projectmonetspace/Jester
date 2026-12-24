"""Before every action: is what was chosen still there? The rules (shared with Kotlin), and the loop that uses them."""

import pytest
from PIL import Image, ImageDraw
from test_loop import UI, agent

from jester_core import spec
from jester_core.datatypes import Element, Observation
from jester_core.observe import again
from jester_core.sim import SimDevice, SimScreen, _el

CASES = spec.load_json("fixtures/again.json")["cases"]


def _obs(d):
    return Observation("desktop", d["width"], d["height"], [Element.from_dict(e) for e in d["elements"]], app=d["app"],
                       window_title=d["window_title"])


@pytest.mark.parametrize("c", CASES, ids=[c["name"] for c in CASES])
def test_the_shared_cases(c):
    act, why = again.find(c["action"], _obs(c["old"]), _obs(c["new"]), c["approved"])
    if "stop" in c:
        assert (act, why) == (None, c["stop"]) and again.WHY[why]
    else:
        assert act is not None, why
        assert act.get("target", {}) == c["target"]


def _picture(*at, text=""):
    img = Image.new("RGB", (1920, 1080), "white")
    d = ImageDraw.Draw(img)
    for x, y in at:
        d.ellipse((x - 40, y - 40, x + 40, y + 40), fill="black")
    if text:
        d.line((960, 520, 960, 550), fill="black", width=2)
    return Observation("desktop", 1920, 1080, [], app="Game", image=img)


def test_a_place_in_a_picture():
    """No element there (a game, a drawing): the picture itself must look the same around the point."""
    click = {"action": "click", "target": {"x": 0.5, "y": 0.5}}
    here, there = _picture((960, 540)), _picture((300, 300))
    assert again.find(click, here, _picture((960, 540), (300, 300))) == (click, "")
    assert again.find(click, here, there) == (None, "picture")
    assert again.find(click, there, _picture((300, 300), text="|")) == (click, "")          # a blinking cursor is no change


# ---------------------------------------------------------------- in the loop

class Moves(SimDevice):
    """Two buttons change places at a moment a test chooses; remembers what the click really hit."""

    def __init__(self, names, when=None, **kw):
        self.names, self.when, self.looks, self.hit = names, when, 0, []
        super().__init__(screens={"home": SimScreen("home", "App", self.two(False), on_click={1: "end", 2: "end"}),
                                  "end": SimScreen("end", "App", [_el(1, "text", "Finished", 0, 0)])}, **kw)

    def two(self, swapped):
        a, b = (300, 100) if swapped else (100, 300)
        return [_el(1, "button", self.names[0], 100, a), _el(2, "button", self.names[1], 100, b)]

    def swap(self):
        self.screens["home"].elements = self.two(True)

    def observe(self):
        obs = super().observe()
        self.looks += 1
        if self.looks == self.when:
            self.swap()
        return obs

    def perform(self, action, points):
        if "target" in points and (e := self._hit(points["target"])):
            self.hit.append(e.name)
        return super().perform(action, points)


DONE = {"action": "done", "summary": "ok", "success": True}


@pytest.mark.parametrize("stream", [True, False])
def test_the_layout_moves_while_the_model_thinks(stream):
    dev = Moves(["Open report", "Archive everything"], when=1)
    a, _, _ = agent([{"action": "click", "target": {"element": 1}}, DONE], device=dev, planner={"stream": stream})
    assert a.run("show me the report").success and dev.hit == ["Open report"]


def test_it_went_away_while_the_model_was_thinking():
    dev = Moves(["Open report", "Archive everything"], when=1)
    dev.two = lambda swapped: [_el(1, "button", "Archive everything", 100, 100)]
    a, fake, _ = agent([{"action": "click", "target": {"element": 1}}, DONE], device=dev)
    a.run("show me the report")
    assert dev.hit == [] and "not done: it isn't there any more" in fake.requests[1].messages[-1].text


def test_the_layout_moves_while_the_card_is_up():
    dev = Moves(["Delete draft", "Delete account"])
    ui = UI(approve=True)
    say = ui.approve
    ui.approve = lambda *args: (dev.swap(), say(*args))[1]
    a, _, _ = agent([{"action": "click", "target": {"element": 1}, "risk": "delete"}, DONE], ui, dev)
    a.run("delete the draft")
    assert len(ui.approvals) == 1 and dev.hit == ["Delete draft"]


def test_what_you_approved_went_away():
    dev = Moves(["Delete draft", "Delete account"])
    ui = UI(approve=True)
    dev.two = lambda swapped: [_el(1, "button", "Delete account", 100, 100)]
    ui.approve = lambda *args: (dev.swap(), True)[1]
    a, fake, _ = agent([{"action": "click", "target": {"element": 1}, "risk": "delete"}, DONE], ui, dev)
    a.run("delete the draft")
    assert dev.hit == [] and "not done" in fake.requests[1].messages[-1].text


def test_you_speak_for_a_while_and_the_layout_moves():
    """While you are speaking the click waits; what is under it then may be another button."""
    dev = Moves(["Open report", "Archive everything"])
    a, _, _ = agent([{"action": "click", "target": {"element": 1}}, DONE], device=dev)
    a.control.hold(0.2)
    wait = a.control.wait_hold
    a.control.wait_hold = lambda: (wait(), dev.swap())[0]
    a.run("show me the report")
    assert dev.hit == ["Open report"]


def test_you_use_the_mouse_for_a_while_and_the_layout_moves():
    """A device that first waits for you to let go of the mouse says so, and the screen is read once more."""
    dev = Moves(["Open report", "Archive everything"])
    dev.make_ready = lambda action: (dev.swap(), True)[1]
    a, _, _ = agent([{"action": "click", "target": {"element": 1}}, DONE], device=dev)
    a.run("show me the report")
    assert dev.hit == ["Open report"] and dev.screens["home"].elements[0].bounds[1] == 300


def test_a_screen_that_never_stands_still_ends():
    class Restless(SimDevice):
        n = 0

        def observe(self):
            self.n += 1
            self.screens["home"].elements = [_el(1, "button", f"Offer number {self.n}", 100, 100)]
            return super().observe()

    a, _, dev = agent([{"action": "click", "target": {"element": 1}}] * 40, device=Restless(), limits={"max_steps": 30})
    res = a.run("take the offer")
    assert res.status == "limit" and res.steps < 12 and dev.performed == []


def test_a_moving_picture_is_clicked_in_the_end():
    """A video or a game: the part around the point is never the same twice. Two looks, then it acts, as long as you
    needn't approve it."""
    class Video(SimDevice):
        n = 0

        def observe(self):
            obs = super().observe()
            self.n += 1
            ImageDraw.Draw(obs.image).rectangle((800, 400, 1100, 700), fill=(80 * (self.n % 4),) * 3)
            return obs

    click = {"action": "click", "target": {"x": 0.5, "y": 0.5}}
    a, _, dev = agent([click, click, click, DONE], device=Video(a11y=False))
    a.run("shoot")
    assert len(dev.performed) == 1
