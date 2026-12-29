"""Web searches that need no model. Shared with the phone: fixtures/search.json."""
import re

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
    got = search.match(c["command"], c.get("opened", ""), F["have"])
    assert got == (None if c["query"] is None else (c["app"], c["query"], c.get("inside", "")))


def screen(app, bar, value=""):
    return Observation("desktop", 800, 600, [Element(3, "button", (0, 0, 9, 9), name="Reload"),
                                             Element(4, "text_field", (20, 0, 500, 20), name=bar, value=value, editable=True)], app=app, window_title=app)


@pytest.mark.parametrize("c", F["bars"], ids=lambda c: f"{c['app']}: {c['bar']}")
def test_only_a_browsers_own_address_bar(c):
    w, obs = search.Search(c.get("requested", ""), "cats"), screen(c["app"], c["bar"])
    got = search.look(w, obs) if search.in_front(w, obs) else None
    assert (got is not None) is c["ok"]
    assert not c["ok"] or got[0]["target"] == {"element": 4} and got[0]["submit"]


@pytest.mark.parametrize("c", F["steps"], ids=lambda c: c["why"])
def test_the_way_to_the_search_field(c):
    els = [Element(role="text_field" if e.get("editable") else "button", bounds=(0, 50 * i, 300, 40), **e) for i, e in enumerate(c["screen"])]
    got = search.look(search.Search("", "cats", c["inside"]), Observation(c.get("platform", "android"), 800, 600, els, app=c.get("app", "")), c.get("tapped", ()))
    assert [(a["action"], a["target"]["element"]) for a in got or [] if "target" in a] == (
        [("type", c["type"])] if "type" in c else [("tap", c["press"])] if c["press"] else [])
    assert not got or "type" not in c or got[0]["submit"] and got[-1]["action"] == "done"


def test_the_app_you_named_must_be_in_front():
    w = search.Search("Play Store", "cats", "Play Store")
    at = lambda app, title="": Observation("android", 8, 6, [], app=app, window_title=title)      # noqa: E731
    assert search.in_front(w, at("com.android.vending"), "Play Store") and not search.in_front(w, at("com.miui.home"), "Home")
    assert not search.in_front(w, at("com.android.vending")) and search.in_front(w, at("x", "Google Play Store"))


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
    def run(task, dev, begun=None, replies=(), blocked=(), tools=None):
        cfg = load(None)
        cfg.safety["blocked_apps"] = list(blocked)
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
        a.tools = tools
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


class Direct(Computer):
    """It can hand the words to the browser itself."""

    def __init__(self, *a, can=True, **k):
        super().__init__(*a, **k)
        self.can = can

    def search(self, app, query, inside):
        self.did.append(("search", app, query, inside))
        if isinstance(self.can, Exception):
            raise self.can
        return ActionResult(True, data={"window": True}) if self.can else None


@pytest.mark.parametrize("bar", ["Address and search bar", "Restore pages?"])      # a box in front of the browser hides its address bar
def test_the_words_go_to_the_browser_itself(go, bar):
    dev = Direct(bar=bar)
    r, asked = go("Open Chrome and search about transformer in llm", dev)
    assert dev.did == [("search", "Chrome", "transformer in llm", "")] and asked == []
    assert r.success and r.steps == 1 and r.summary == "Searched the web for “transformer in llm”"
    assert re.fullmatch(r"Task done after \d\.\d s: 0\.0 s waiting for models, .* reading the screen, .* acting, 1 step.*", r.where_the_time_went())


def test_directly_after_it_was_opened_while_you_spoke(go):
    dev = Direct("Google Chrome")
    r, asked = go("Open Chrome and search about cats", dev, Begun("Google Chrome", "search about cats"))
    assert dev.did == [("search", "Google Chrome", "cats", "")] and asked == [] and r.success and r.steps == 2


def test_search_the_web_uses_the_browser_you_have(go):
    for front, name in (("Spotify", "browser"), ("msedge", "msedge")):
        dev = Direct(front)
        r, asked = go("search the web for cats", dev)
        assert dev.did == [("search", name, "cats", "")] and asked == [] and r.success


@pytest.mark.parametrize("can", [False, RuntimeError("no")])
def test_where_that_does_not_work_it_types_as_before(go, can):
    dev = Direct(can=can)
    r, asked = go("Open Chrome and search about cats", dev)
    assert dev.did[1:] == [("open_app", "Chrome"), ("type", "cats"), ("type", "")] and asked == [] and r.success


@pytest.mark.parametrize("command,front,blocked", [
    ("Open Chrome and search about cats", "Desktop", "chrome"),              # the app it opens
    ("Open Chrome and search about cats", "My Bank", "my bank"),             # the app you are in
    ("search the web for cats", "Desktop", "firefox"),                       # it isn't known which browser that would be
    ("Open Chrome and search 4111 1111 1111 1111", "Desktop", "")])          # a card number
def test_the_safety_rules_come_first(go, monkeypatch, command, front, blocked):
    dev = Direct(front)
    go(command, dev, blocked=[blocked] if blocked else [])
    assert not [d for d in dev.did if d[0] == "search"]


class Phone:
    """An app that takes a while to load, and shows its search field only after two presses, as Play Store does."""
    platform = "android"

    def __init__(self, front="com.miui.home", loads=3, works=True, ways=("Search", "Search apps & games")):
        self.front, self.loads, self.works, self.ways, self.typed, self.sent, self.did = front, loads, works, list(ways), "", False, []

    def app_names(self):
        return ["Chrome", "Play Store", "Clock"]

    def app_name(self, app):
        return {"com.android.vending": "Play Store", "com.miui.home": "Home", "com.android.deskclock": "Clock"}.get(app)

    def observe(self):
        els = [Element(1, "button", (0, 0, 90, 90), name="Games", clickable=True)]
        if self.front == "com.android.vending" and self.loads > 0:
            self.loads -= 1
            els = [Element(1, "text", (0, 0, 90, 90), name=f"Loading {self.loads}")]
        elif self.front == "com.android.vending" and self.sent:
            els = [Element(1, "text", (0, 0, 90, 90), name="Minecraft, Mojang")]
        elif self.front == "com.android.vending" and self.ways:
            els.append(Element(2, "button", (0, 100, 400, 90), name=self.ways[0], clickable=True))
        elif self.front == "com.android.vending":
            els.append(Element(2, "text_field", (0, 100, 400, 90), name="Search apps & games", value=self.typed, editable=True, focused=True))
        return Observation("android", 1080, 2400, els, app=self.front)

    def perform(self, action, points):
        a = action["action"]
        self.did.append((a, action.get("name") or action.get("text") or action.get("reason")))
        if a == "open_app":
            self.front = {"Play Store": "com.android.vending", "Clock": "com.android.deskclock"}[action["name"]]
        elif a == "tap" and self.works and self.ways:
            self.ways.pop(0)
        elif a == "type":
            self.typed, self.sent = action["text"] or self.typed, action["text"] == ""
        return ActionResult(True)


def test_play_store_is_searched_without_a_model_although_it_loads_slowly(go):
    dev = Phone()
    r, asked = go("Open Play Store and search Minecraft", dev)
    assert dev.did == [("open_app", "Play Store"), ("tap", "Press Search"), ("tap", "Press Search apps & games"), ("type", "Minecraft"),
                       ("type", "Press Enter")] and asked == []
    assert r.success and r.summary == "Searched Play Store for “Minecraft”"


def test_play_store_was_opened_while_you_spoke(go):
    dev = Phone("com.android.vending", ways=["Search apps & games"])
    r, asked = go("Open Play Store and search Minecraft", dev, Begun("Play Store", "search Minecraft"))
    assert [d[0] for d in dev.did] == ["tap", "type", "type"] and asked == [] and r.success


def test_an_app_that_never_shows_a_search_field_is_for_the_model(go, monkeypatch):
    monkeypatch.setattr(search, "FIELD_WAIT_S", 0.3)
    dev = Phone(ways=["Top charts"])
    r, asked = go("Open Play Store and search Minecraft", dev)
    assert [d[0] for d in dev.did] == ["open_app"] and len(asked) == 1 and r.summary == "by the model"


def test_it_never_types_into_the_app_that_was_there_before(go, monkeypatch):
    monkeypatch.setattr(search, "APP_WAIT_S", 0.3)
    dev = Phone("com.android.vending", loads=0, ways=())
    dev.app_name = lambda app: "Something else"
    _, asked = go("Open Play Store and search Minecraft", dev)
    assert [d[0] for d in dev.did] == ["open_app"] and len(asked) == 1


def test_the_app_you_name_first_is_opened_without_a_model(go):
    dev = Phone()
    r, asked = go("Open the Clock and set an alarm for 7", dev)
    assert dev.did == [("open_app", "Clock")] and len(asked) == 1
    assert "set an alarm for 7" in asked[0] and "open_app" in asked[0]


@pytest.mark.parametrize("task", ["open the page about Play Store and read it", "open Play Store, no wait, open the Clock", "open Telegram and write to Sam"])
def test_anything_less_clear_is_for_the_model_from_the_start(go, task):
    dev = Phone()
    _, asked = go(task, dev)
    assert dev.did == [] and asked


@pytest.mark.parametrize("opened", [False, True])
def test_browser_search_avoids_inventory_and_tools(go, monkeypatch, opened):
    picks, inventory = [], []
    monkeypatch.setattr(Agent, "_app_names", lambda self: inventory.append(True) or [])

    class Tools:
        def pick(self, text):
            picks.append(text)
            return {}

    dev = Computer("Google Chrome" if opened else "Desktop")
    rest = "search for the latest developments in artificial intelligence"
    begun = Begun("Google Chrome", rest) if opened else None
    result, asked = go("Open Chrome and " + rest, dev, begun, tools=Tools())
    assert result.success and not asked and not picks and not inventory
    assert dev.did == ([] if opened else [("open_app", "Chrome")]) + [
        ("type", "the latest developments in artificial intelligence"), ("type", "")]


def test_other_browser_gets_no_keystrokes_and_fallback_refreshes(go, monkeypatch):
    monkeypatch.setattr(search, "APP_WAIT_S", 0)
    dev = Computer("Firefox")
    picks = []

    class Tools:
        def pick(self, text):
            picks.append(text)
            dev.app = "Changed during discovery"
            return {}

    task = "Open Chrome and search for cats"
    result, asked = go(task, dev, Begun("Google Chrome", "search for cats"), tools=Tools())
    assert dev.did == [] and picks == [task] and len(asked) == 1
    assert "Changed during discovery" in asked[0]
    assert result.summary == "by the model"
