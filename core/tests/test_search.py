"""Web searches that need no model. Shared with the phone: fixtures/search.json."""
import pytest

from jester_core import search, spec
from jester_core.config import load
from jester_core.datatypes import ActionResult, Element, Observation
from jester_core.loop import Agent, Begun
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router

F = spec.load_json("fixtures/search.json")


@pytest.mark.parametrize("c", F["cases"], ids=lambda c: c["command"])
def test_what_is_searched_for(c):
    got = search.match(c["command"], c.get("opened", ""))
    assert got == (None if c["query"] is None else (c["app"], c["query"]))


def screen(app, bar, value=""):
    return Observation("desktop", 800, 600, [Element(3, "button", (0, 0, 9, 9), name="Reload"),
                                             Element(4, "text_field", (20, 0, 500, 20), name=bar, value=value, editable=True)], app=app, window_title=app)


@pytest.mark.parametrize("c", F["bars"], ids=lambda c: f"{c['app']}: {c['bar']}")
def test_only_a_browsers_own_address_bar(c):
    got = search.batch("cats", screen(c["app"], c["bar"]))
    assert (got is not None) is c["ok"]
    assert not c["ok"] or got[0]["target"] == {"element": 4} and got[0]["submit"]


class Computer:
    platform = "desktop"

    def __init__(self, app="Desktop", bar="Address and search bar", works=True):
        self.app, self.bar, self.typed, self.did, self.works = app, bar, "", [], works

    def observe(self):
        return screen(self.app, self.bar if self.app != "Desktop" else "Search files", self.typed)

    def perform(self, action, points):
        self.did.append((action["action"], action.get("name") or action.get("text")))
        if action["action"] == "open_app":
            self.app = "Google Chrome"
        elif action["action"] == "type" and self.works:
            self.typed = action["text"]
        return ActionResult(True)


@pytest.fixture
def go(quiet_ui=None):
    def run(task, dev, begun=None, replies=()):
        cfg = load(None)
        cfg.roles = {"planner": ["fake:m"]}
        cfg.planner.update(chooser=False, settle_s=0)
        cfg.providers["fake"] = {"kind": "fake"}
        asked, todo = [], list(replies)

        def model(req):
            asked.append(str(req.messages))
            return todo.pop(0) if todo else '{"thought": "", "plan": "", "actions": [{"action": "done", "summary": "by the model", "success": true}]}'
        from test_loop import UI
        a = Agent(cfg, dev, UI(), Router(cfg, providers={"fake": FakeProvider("fake", responder=model)}), settle_s=0)
        a.begun = begun
        return a.run(task), asked
    return run


def test_open_and_search_takes_no_model(go):
    dev = Computer()
    r, asked = go("Open Chrome and search about transformers in LLM", dev)
    assert dev.did == [("open_app", "Chrome"), ("type", "transformers in LLM"), ("type", "")] and asked == []
    assert r.status == "done" and r.success and r.summary == "Searched the web for “transformers in LLM”"


def test_the_browser_was_opened_while_you_spoke(go):
    dev = Computer("Google Chrome")
    r, asked = go("Open Chrome and search about cats", dev, Begun("Google Chrome", "search about cats"))
    assert dev.did == [("type", "cats"), ("type", "")] and asked == [] and r.success


def test_a_browser_that_shows_no_address_bar_is_for_the_model(go):
    dev = Computer(bar="Who is using this browser?")
    r, asked = go("Open Chrome and search about cats", dev)
    assert dev.did == [("open_app", "Chrome")] and len(asked) == 1 and r.summary == "by the model"


def test_a_search_that_shows_nothing_is_for_the_model(go):
    dev = Computer(works=False)
    r, asked = go("Open Chrome and search about cats", dev)
    assert asked and "Searched the web" not in r.summary


def test_search_the_web_with_something_else_in_front_is_for_the_model(go):
    dev = Computer("Spotify")
    _, asked = go("search the web for cats", dev)
    assert dev.did == [] and asked
