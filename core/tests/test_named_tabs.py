"""A literal named tab is clicked at most once, via the normal action gate."""
import pytest

from jester_core import fastpath
from jester_core.datatypes import ActionResult, Element, Observation
from test_loop import agent


class Tabs:
    platform = "desktop"

    def __init__(self, *, duplicate=False, disabled=False, selected=False, change=False, stays=False):
        self.duplicate, self.disabled, self.selected = duplicate, disabled, selected
        self.change, self.stays = change, stays
        self.reads = self.clicks = 0

    def observe(self):
        self.reads += 1
        elements = [Element(i, "tab", (100 * i, 0, 80, 36), name="Editor", enabled=not self.disabled,
                            clickable=True, selected=self.selected) for i in range(1, 3 if self.duplicate else 2)]
        app = "Other" if self.change and self.reads > 1 else "Mousepad"
        return Observation("desktop", 800, 600, elements, app=app)

    def perform(self, action, points):
        self.clicks += 1
        self.selected = not self.stays
        return ActionResult(True)


@pytest.mark.parametrize("command", ["click the Editor tab", "Select Editor tab", "Please switch to the Editor tab."])
def test_select_tab_once(command):
    dev = Tabs()
    a, fake, _ = agent([], device=dev)
    result = a.run(command)
    assert result.success and result.verified and dev.clicks == 1 and not fake.requests
    again = a.run(command)
    assert again.success and again.verified and dev.clicks == 1 and not fake.requests


@pytest.mark.parametrize("options", [dict(duplicate=True), dict(disabled=True), dict(change=True), dict(stays=True), {}])
def test_never_repeat_an_unverified_click(options):
    dev = Tabs(**options)
    a, fake, _ = agent([], device=dev, safety={"blocked_apps": [] if options else ["Mousepad"]})
    result = a.run("Click the Editor tab")
    assert not result.success and dev.clicks == int(bool(options.get("stays")))
    assert not fake.requests


@pytest.mark.parametrize("command", ["click tab", "switch to the other tab", "click the Editor tab and send",
                                      "don't click the Editor tab", "click the next tab", "select 5 tab"])
def test_ignore_nonliteral_tabs(command):
    assert not fastpath.tab_name(command)


@pytest.mark.parametrize("change", ["window", "duplicate", "disabled", "cancel"])
def test_change_during_recheck(change):
    class Changing(Tabs):
        def observe(self):
            obs = super().observe()
            if self.reads == 2:
                if change == "window":
                    obs.window_title = "Different document"
                elif change == "duplicate":
                    obs.elements.append(Element(2, "tab", (300, 0, 80, 36), name="Editor", clickable=True))
                elif change == "disabled":
                    obs.elements[0].enabled = False
                else:
                    a.control.stop()
            return obs
    dev = Changing()
    a, fake, _ = agent([], device=dev)
    result = a.run("Click the Editor tab")
    assert not result.success and not fake.requests and not dev.clicks
