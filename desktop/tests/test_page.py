"""Joining a web page (from the browser extension) into the accessibility snapshot, and acting through it."""
import contextlib
import time

import pytest

from jester_core.tools import ToolError
from jester_core.tools.browser import Pending
from jester_desktop import page as pg
from jester_desktop.a11y import Node, Snapshot
from jester_desktop.page import PageLink, merge, place


def web(items, *, zoom=1.0, dpr=1.0, sx=100, sy=50, w=1000, h=600, ow=1000, oh=700, **kw):
    return {"title": "Shop", "url": "https://shop.example/cart?x=1", "zoom": zoom, "browser": "Google Chrome", "holes": [],
            "view": {"w": w, "h": h, "sx": sx, "sy": sy, "ow": ow, "oh": oh, "dpr": dpr},
            "items": [{"ref": f"1:d:{i}", "role": r, "name": n, "box": b, **x} for i, (r, n, b, x) in enumerate(items)], **kw}


BUY = ("button", "Buy", [10, 20, 100, 30], {})


@pytest.mark.parametrize("kw,native,want", [
    ({}, True, (100, 150, 1.0)),                                            # 100 px of tabs and toolbar on top
    ({"dpr": 1.5}, True, (150, 225, 1.5)),                                  # Windows at 150 %: physical pixels
    ({"dpr": 2.0}, False, (100, 150, 1.0)),                                 # macOS: points
    ({"zoom": 1.25, "dpr": 1.25, "w": 800, "h": 480}, True, (100, 150, 1.25)),  # page zoomed in
    ({"ow": 1016, "oh": 708}, True, (108, 150, 1.0)),                       # borders left, right and below
    ({"ow": 1300}, True, (100, 150, 1.0)),                                  # a side panel is not a border
])
def test_where_the_page_is(kw, native, want):
    assert place(web([BUY], **kw), [], native)[:3] == pytest.approx(want)


def test_the_accessibility_tree_corrects_it():
    items = [("button", f"B{i}", [10, 40 * i, 100, 30], {}) for i in range(5)]
    seen = [Node("button", (310 + 0, 40 * i + 200, 100, 30), name=f"B{i}") for i in range(4)]  # vertical tabs: 300 to the right
    x, y, s, sure = place(web(items), seen, True)
    assert (x, y, s, sure) == (300, 200, 1.0, True)
    messy = [Node("button", (57 * i * i, 200 + 91 * i, 100, 30), name=f"B{i}") for i in range(4)]
    assert not place(web(items), messy, True)[3]


def test_merge():
    nodes = [Node("tab", (120, 55, 80, 30), name="Shop"), Node("button", (200, 300, 50, 20), name="old Buy"),
             Node("text_field", (520, 420, 50, 20), name="card frame")]
    raw = web([BUY, ("text_field", "Password", [10, 60, 100, 20], {"password": True, "value": "leak", "filled": True, "editable": True}),
               ("bogus", "x", [0, 0, 9, 9], {})], holes=[[400, 250, 200, 100]])
    snap, names = merge(Snapshot(nodes, "chrome.exe", "Shop - Chrome"), raw, True)
    assert [n.name for n in snap.nodes] == ["Shop", "card frame", "Buy", "Password"]
    pw = snap.nodes[-1]
    assert pw.password and pw.filled and pw.value == "" and snap.nodes[2].bounds == (110, 170, 100, 30)
    assert snap.app == "chrome.exe" and "shop.example" in snap.title and names["1:d:0"] == "Buy"
    half = {**raw, "cut": True, "items": raw["items"][:1], "holes": []}
    many = Snapshot([Node("button", (200 + i, 300, 50, 20), name=f"n{i}") for i in range(5)], "chrome.exe", "t")
    assert merge(many, half, True) == (many, {})             # it ran out of time: accessibility's fuller list stays
    alone, _ = merge(None, raw, True)
    assert alone.app == "Google Chrome"


class FakeLink:
    connected = True

    def __init__(self, page, **answers):
        self.page, self.answers, self.log = page, answers, []

    def post(self, op, args=None):
        p = Pending(op, args or {})
        p.sent = True
        self.log.append((op, args))
        a = self.page if op == "page" else self.answers.get(op, {})
        if a is None:
            return None
        if a != "silent":
            p.settle({"ok": not isinstance(a, str), "data": a, "error": a})
        return p


class Mouse:
    def __init__(self):
        self.did = []

    def __getattr__(self, name):
        return lambda *a, **k: self.did.append((name, *a))

    def position(self):
        return 1.0, 1.0


def device(link):
    from jester_desktop.capture import Frame, Monitor, ScreenMap
    from jester_desktop.device import DesktopDevice
    from PIL import Image

    d = DesktopDevice.__new__(DesktopDevice)
    mon = Monitor(1, 0, 0, 1280, 860)
    d.cfg, d.link, d.pointer, d.on_wait, d.max_elements, d._refs, d.timings = {}, None, "share", None, 150, {}, {}
    d.map = None
    d.input, d.page = Mouse(), PageLink(link)
    d.injected = type("I", (), {"user_idle_s": lambda s, keys_only=False: 9.0})()
    d.capturer = type("C", (), {"grab": lambda s: Frame(Image.new("RGB", (1280, 860)), ScreenMap(mon, 1280, 860), 0.0)})()
    d.a11y = type("A", (), {"snapshot": lambda s: Snapshot([], "chrome", "Shop")})()
    return d


def go(d, action, name="Buy", **kw):
    obs = d.observe()
    e = next(e for e in obs.elements if e.name == name)
    return d.perform({"action": action, "target": {"element": e.id}, **kw}, {"target": (int(e.center[0]), int(e.center[1]))})


def test_click_through_the_page_and_when_not():
    FIELD = ("text_field", "Name", [10, 60, 100, 20], {"editable": True})
    page = web([BUY, FIELD])
    d = device(FakeLink(page))
    assert go(d, "click").ok and d.input.did == [] and d.page.link.log[-1] == ("click", {"ref": "1:d:0", "name": "Buy"})
    d = device(FakeLink(page, click={"native": True}, hovered=True))
    assert go(d, "click").ok and [x[0] for x in d.input.did] == ["move", "click", "put_back"]
    d = device(FakeLink(page, click={"native": True}, hovered=False))
    r = go(d, "click")
    assert not r.ok and "click" not in [x[0] for x in d.input.did]          # the page says the pointer is elsewhere
    d = device(FakeLink(page, click="that changed to something else; look again"))
    r = go(d, "click")
    assert not r.ok and "changed" in r.error and d.input.did == []
    d = device(FakeLink(page, hovered=True))
    assert go(d, "click", button="right").ok and "click" in [x[0] for x in d.input.did]
    d = device(FakeLink(page, type={"typed": True}))
    assert go(d, "type", "Name", text="Sam", submit=True).ok and d.input.did == [("hotkey", ["enter"])]
    d = device(FakeLink(page, type="that is a password, card or code field: the user must fill it in"))
    assert not go(d, "type", "Name", text="Sam").ok and d.input.did == []


def test_your_mouse_is_yours_while_jester_works_in_the_page(monkeypatch):
    from jester_desktop import device as dv
    from jester_desktop.input import InjectionLog

    monkeypatch.setattr(dv, "WAIT_FOR_YOU_S", 0.1)
    page = web([BUY, ("text_field", "Name", [10, 60, 100, 20], {"editable": True})])
    d = device(FakeLink(page, type={"typed": True}))
    d.injected, hands = InjectionLog(), []
    d.on_hands = hands.append
    d.injected.user_input()                                                 # you are moving the mouse
    assert go(d, "click").ok and go(d, "type", "Name", text="Sam").ok and hands == [False, False]
    d.injected.user_input(key=True)                                         # you are typing
    r = go(d, "type", "Name", text="Sam")
    assert not r.ok and "kept typing" in r.error
    assert go(d, "click").ok
    d = device(FakeLink(page, click={"native": True}, hovered=True))
    d.on_hands = hands.append
    hands.clear()
    assert go(d, "click").ok and hands == [False, True]                     # the real mouse: watch for you again


def test_an_order_that_may_have_worked_is_not_repeated(monkeypatch):
    monkeypatch.setattr(pg, "ACT_S", 0.05)
    d = device(FakeLink(web([BUY]), click="silent"))
    r = go(d, "click")
    assert not r.ok and "look at the screen" in r.error and d.input.did == []


def test_a_silent_browser_is_left_alone(monkeypatch):
    monkeypatch.setattr(pg, "PAGE_S", 0.02)
    link = FakeLink("silent")
    d = device(link)
    for _ in range(5):
        d.observe()
    assert len(link.log) == 2
    d.page._rest_until = time.monotonic() - 1
    link.page = "another program is in front"
    d.observe()
    link.page = {"nonsense": 1}
    d.observe()
    assert len(link.log) == 4 and not d.page.active


def test_the_extension_folder_is_kept_up_to_date():
    from jester_desktop import __version__

    folder = pg.install_extension()
    assert pg.extension_version(folder) == __version__  # an update reaches the browser only with a new number
    assert (folder / "manifest.json").is_file() and pg.extension_version(folder)
    (folder / "page.js").write_text("old")
    pg.install_extension()
    assert (folder / "page.js").read_bytes() == (pg.shipped_extension() / "page.js").read_bytes()


def test_tool_errors_say_nothing_was_done():
    with pytest.raises(ToolError):
        Pending("x", {}).result(1, type("E", (), {"is_set": lambda s: True})())


def test_link_lost_during_hover_refuses_real_click():
    link = FakeLink(web([BUY]), click={"native": True}, hovered=True)
    d = device(link)

    def stale(_):
        link.connected = False
        return True

    d.page.hovered = stale
    assert not go(d, "click").ok
    assert "click" not in [event[0] for event in d.input.did]


def test_takeover_while_checking_a_page_keeps_the_pointer():
    from jester_desktop.input import InjectionLog
    d = device(FakeLink(web([BUY]), click={"native": True}, hovered=True))
    d.injected = InjectionLog()

    def takeover(_):
        d.injected.user_input()
        return True

    d.page.hovered = takeover
    assert not go(d, "click").ok
    assert [event[0] for event in d.input.did] == ["move"]


def test_verified_click_does_not_move_again_and_rejects_displacement():
    from jester_desktop.input import InjectionLog, InputDriver

    calls = []
    driver = InputDriver.__new__(InputDriver)
    driver.log = InjectionLog()
    driver._buttons = {"left": 1}
    driver.move = lambda *_: pytest.fail("second movement")
    driver._held_buttons = set()

    class Mouse(contextlib.nullcontext):
        position = (120, 150)
        def press(self, b): calls.append(("press", b))
        def release(self, b): calls.append(("release", b))
    driver.mouse = Mouse()
    driver.click(120, 150, verified=True)
    driver.mouse.position = (150, 160)
    with pytest.raises(ValueError, match="pointer"):
        driver.click(120, 150, verified=True)
    assert calls == [("press", 1), ("release", 1)]


@pytest.mark.parametrize("reply", [True, "silent", "tab closed", None])
def test_linux_native_click_waits_for_release_before_restoring_once(monkeypatch, reply):
    import sys

    monkeypatch.setattr(sys, "platform", "linux")
    link = FakeLink(web([BUY]), click={"native": True}, hovered=True)
    d = device(link)
    post = link.post

    def answer(op, args=None):
        if op == "hovered" and args.get("waitRelease"):
            d.input.did.append(("release",))
            link.answers[op] = reply
        return post(op, args)

    link.post = answer
    assert go(d, "click").ok
    assert [x[0] for x in d.input.did] == ["move", "click", "release", "put_back"]
    watch, wait = [args for op, args in link.log if op == "hovered"]
    assert watch["watchRelease"] and watch["ref"] == wait["ref"]


def test_no_release_round_trip_on_windows(monkeypatch):
    import sys

    d = device(FakeLink(web([BUY]), click={"native": True}, hovered=True))
    monkeypatch.setattr("jester_desktop.native.barred", lambda at=None: "")      # asks the real Windows
    monkeypatch.setattr(sys, "platform", "win32")
    assert go(d, "click").ok
    assert [args for op, args in d.page.link.log if op == "hovered"] == [{"ref": "1:d:0", "name": "Buy"}]
