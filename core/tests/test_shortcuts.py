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
