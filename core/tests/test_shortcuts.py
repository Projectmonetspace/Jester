"""Everyday orders that are one key press: no model is asked, and the gate still decides."""
import pytest

from jester_core import fastpath
from jester_core.datatypes import ActionResult, Observation
from test_loop import UI, agent


class Screen:
    platform = "desktop"

    def __init__(self, app="Google Chrome"):
        self.app, self.did = app, []

    def observe(self):
        return Observation("desktop", 800, 600, [], app=self.app)

    def perform(self, action, points):
        self.did.append(action["keys"])
        return ActionResult(True)


ASKED = [{"action": "done", "summary": "The model did it.", "success": True}]


@pytest.mark.parametrize("command, keys, said", [
    ("new tab", ["mod", "t"], "Opened a new tab"), ("Reload the page.", ["mod", "r"], "Reloaded the page"),
    ("next tab", ["ctrl", "tab"], "Switched to the next tab"), ("volume up", ["volumeup"], "Pressed volume up")])
def test_a_browser_order_needs_no_model(command, keys, said):
    dev = Screen()
    a, fake, _ = agent(ASKED, device=dev)
    result = a.run(command)
    assert result.success and result.summary.startswith(said) and dev.did == [keys] and not fake.requests


@pytest.mark.parametrize("app", ["Visual Studio Code", "Windows Terminal", "", "Files"])
def test_elsewhere_the_same_keys_mean_something_else(app):
    dev = Screen(app)
    a, fake, _ = agent(ASKED, device=dev)
    assert a.run("refresh").summary.startswith("The model did it") and not dev.did and len(fake.requests) == 1


def test_music_keys_work_whatever_is_in_front():
    dev = Screen("Files")
    a, fake, _ = agent(ASKED, device=dev)
    assert a.run("next song").success and dev.did == [["nexttrack"]] and not fake.requests


@pytest.mark.parametrize("command", ["new tab", "next song"])
def test_a_blocked_app_stays_blocked(command):
    dev = Screen()
    a, _, _ = agent(ASKED, device=dev, safety={"blocked_apps": ["Google Chrome"]})
    a.run(command)
    assert not dev.did


def test_stopped_before_it_was_pressed():
    class Stopping(Screen):
        def observe(self):
            a.control.stop()
            return super().observe()
    dev = Stopping()
    a, fake, _ = agent(ASKED, device=dev)
    assert not a.run("new tab").success and not dev.did and not fake.requests


@pytest.mark.parametrize("platform", ["browser", "window", "android"])
def test_only_on_a_desktop(platform):
    assert fastpath.page_keys("new tab", platform) is None and fastpath.match("volume up", platform) is None


@pytest.mark.parametrize("keys", [["mod", "enter"], ["primary", "return"], "Mod+Enter", ["windows", "enter"]])
def test_no_other_name_for_a_key_gets_past_the_question(keys):
    """The key driver takes "mod" for Ctrl or Cmd; the gate did not know it, so Mod+Enter sent an e-mail without asking."""
    dev, ui = Screen("Outlook"), UI(approve=False)
    a, _, _ = agent([{"action": "hotkey", "keys": keys, "reason": "Confirming"}, *ASKED], ui, dev)
    a.run("send the e-mail")
    assert not dev.did and len(ui.approvals) == 1


class Quick(Screen):
    """Says what has the keyboard without a picture, as the desktop does."""

    def __init__(self, app="Google Chrome", then=None):
        super().__init__(app)
        self.looked, self.fronts, self.then, self.waits = 0, 0, then, False

    def with_keyboard(self):
        self.fronts += 1
        return Observation("desktop", 0, 0, app=self.then if self.then is not None and self.fronts > 1 else self.app)

    def make_ready(self, action):
        return self.waits

    def observe(self):
        self.looked += 1
        return super().observe()


def test_a_browser_in_front_needs_no_picture():
    dev = Quick()
    a, fake, _ = agent(ASKED, device=dev)
    result = a.run("new tab")
    assert result.success and result.summary == "Opened a new tab" and result.steps == 1
    assert dev.did == [["mod", "t"]] and not dev.looked and not fake.requests


@pytest.mark.parametrize("app", ["Visual Studio Code", "", "Files"])
def test_without_one_the_screen_is_read_and_the_model_asked(app):
    dev = Quick(app)
    a, fake, _ = agent(ASKED, device=dev)
    a.run("new tab")
    assert not dev.did and dev.looked and len(fake.requests) == 1


def test_blocked_apps_always_get_the_whole_screen():
    """A site can be blocked by its address, which only the screen shows."""
    dev = Quick()
    a, _, _ = agent(ASKED, device=dev, safety={"blocked_apps": ["mybank"]})
    assert a.run("new tab").success and dev.looked and not dev.fronts and dev.did == [["mod", "t"]]


def test_another_program_came_to_the_front_while_it_waited_for_you():
    dev = Quick(then="Visual Studio Code")
    dev.waits, dev.observe = True, lambda: Observation("desktop", 800, 600, [], app="Visual Studio Code")
    a, fake, _ = agent(ASKED, device=dev)
    a.run("reload the page")
    assert not dev.did and len(fake.requests) == 1


def test_a_key_press_that_failed_is_not_repeated():
    class Failing(Quick):
        def perform(self, action, points):
            super().perform(action, points)
            return ActionResult(False, "the user kept using the keyboard")
    dev = Failing()
    a, fake, _ = agent(ASKED, device=dev)
    a.run("new tab")
    assert dev.did == [["mod", "t"]] and fake.requests and "failed: the user kept using" in str(fake.requests[0].messages)


def test_stopped_while_it_looked():
    class Stopping(Quick):
        def with_keyboard(self):
            a.control.stop()
            return super().with_keyboard()
    dev = Stopping()
    a, fake, _ = agent(ASKED, device=dev)
    assert a.run("new tab").status == "stopped" and not dev.did and not fake.requests


def test_a_front_that_cannot_be_told():
    class Broken(Quick):
        def with_keyboard(self):
            raise OSError("no window manager")
    dev = Broken()
    a, fake, _ = agent(ASKED, device=dev)
    assert a.run("new tab").success and dev.looked and dev.did == [["mod", "t"]] and not fake.requests


@pytest.mark.parametrize("device", [Quick, Screen])
def test_a_task_that_was_cut_off_does_not_press_it_again(device):
    dev = device()
    a, fake, _ = agent(ASKED, device=dev)
    a.earlier = [{"text": "Opening a new tab"}]
    a.run("new tab")
    assert not dev.did and len(fake.requests) == 1


def test_what_you_said_meanwhile_is_read_first():
    dev = Quick()
    a, fake, _ = agent(ASKED, device=dev)
    a.control.steer("no, close it instead")
    a.run("new tab")
    assert dev.looked and "close it instead" in str(fake.requests[0].messages) and not dev.did


def test_the_gate_says_the_same_with_and_without_the_screen():
    """Or the way without a picture would press what the other way asks about."""
    from jester_core import spec
    from jester_core.datatypes import Element
    from jester_core.safety.gate import RiskGate
    screens = [c["obs"] for c in spec.load_json("fixtures/risk.json")["cases"] if c["obs"]["platform"] == "desktop"]
    for row in (r for r in spec.load_json("shortcuts.json")["keys"] if r.get("browser")):
        press = {"action": "hotkey", "keys": row["keys"], "reason": row["reason"]}
        for o in screens:
            title = o.get("window_title", "")
            whole = Observation("desktop", o["width"], o["height"], [Element.from_dict(e) for e in o["elements"]], app="Google Chrome", window_title=title)
            light = Observation("desktop", 0, 0, app="Google Chrome", window_title=title)
            assert RiskGate().evaluate(press, whole).decision == RiskGate().evaluate(press, light).decision == "allow"


@pytest.mark.parametrize("command", ["go back", "peeche jao"])
def test_back_on_a_mac_is_pressed_only_in_a_browser(monkeypatch, command):
    """Option+Left moves the cursor there, and Cmd+[ moves a line to the left in an editor."""
    monkeypatch.setattr(fastpath, "MAC", True)
    dev = Quick()
    a, fake, _ = agent(ASKED, device=dev)
    assert a.run(command).summary == "Went back" and dev.did == [["mod", "["]] and not fake.requests
    dev = Quick("Visual Studio Code")
    a, fake, _ = agent(ASKED, device=dev)
    a.run(command)
    assert not dev.did and len(fake.requests) == 1


def test_back_elsewhere_is_what_it_was():
    assert fastpath.match("go back", "desktop")[0]["keys"] == ["alt", "left"] and fastpath.page_keys("go back", "desktop") is None


def test_back_said_during_a_task_on_a_mac_reaches_the_task(monkeypatch):
    monkeypatch.setattr(fastpath, "MAC", True)
    assert fastpath.while_busy("go back", "desktop") == "now" and fastpath.match("go back", "desktop") is None
    dev = Quick("Files")
    a, fake, _ = agent(ASKED, device=dev)
    a.control.steer("go back")
    a.run("tidy my downloads")
    assert not dev.did and "go back" in str(fake.requests[0].messages)
