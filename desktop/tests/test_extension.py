"""The browser extension in a real Chromium on a virtual screen, driven through DesktopDevice the way a task does.
Skipped where Chromium, Playwright or a window manager is missing (CI): run it on a machine that has them."""
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _can_run() -> bool:
    if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY") or not shutil.which("openbox"):
        return False
    try:
        return subprocess.run(["node", "-e", "require('fs').accessSync(require('playwright').chromium.executablePath())"],
                              capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _can_run(), reason="needs Chromium, Playwright and openbox on an X display")


class Browser:
    def __init__(self, ext, profile):
        self.p = subprocess.Popen(["node", str(HERE / "browser_driver.js"), str(ext), str(profile)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert json.loads(self.p.stdout.readline()).get("ready")

    def do(self, what, **kw):
        self.p.stdin.write(json.dumps({"do": what, **kw}) + "\n")
        self.p.stdin.flush()
        r = json.loads(self.p.stdout.readline())
        assert "error" not in r, r
        return r["ok"]

    def js(self, code):
        return self.do("eval", js=code)


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    from jester_core.tools.browser import Link
    from jester_desktop.device import DesktopDevice
    from jester_desktop.page import PageLink, shipped_extension

    tmp = tmp_path_factory.mktemp("browser")
    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    handler = functools.partial(Quiet, directory=str(HERE))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    link = Link(0, store=tmp / "browser.json")
    assert link.start()
    b = Browser(shipped_extension(), tmp / "profile")
    dev = DesktopDevice({"pointer": "share"})
    dev.page = PageLink(link)
    dev.begin_task()
    try:
        yield b, link, dev, f"http://127.0.0.1:{web.server_address[1]}/page_test.html"
    finally:
        b.do("close")
        link.stop()
        web.shutdown()
        wm.terminate()


def look(dev, want=True):
    for _ in range(20):
        obs = dev.observe()
        if dev.page.active == want:
            return obs
        time.sleep(0.2)
    raise AssertionError("the page never showed up")


def el(obs, name, role=None):
    hits = [e for e in obs.elements if e.label() == name and (role is None or e.role == role)]
    assert len(hits) == 1, (name, [(e.role, e.label()) for e in obs.elements])
    return hits[0]


def act(dev, obs, name, action="click", role=None, **kw):
    e = el(obs, name, role)
    return dev.perform({"action": action, "target": {"element": e.id}, **kw}, {"target": tuple(map(int, e.center))})


def test_pairing_then_everything_a_task_needs(rig):
    b, link, dev, url = rig
    assert not link.connected
    link.new_code()
    assert "Wrong" in b.do("pair", code="000000" if link._code != "000000" else "111111", port=link.port)["error"]
    assert b.do("pair", code=link.new_code(), port=link.port) == {"error": "", "state": "Connected"}
    assert link.connected and link.paired
    b.do("goto", url=url)

    t0 = time.monotonic()
    obs = look(dev)
    print("one look:", round((time.monotonic() - t0) * 1000), "ms", dev.timings)
    names = [e.label() for e in obs.elements]
    assert {"deals today", "Add to basket", "Inside frame", "Shadow button", "On top", "Weekly basket"} <= set(names)
    assert "Covered" not in names and "Far below" not in names and "The last line of the page: order 4417." not in names
    assert not el(obs, "Sold out").enabled
    pw, cc = el(obs, "Password"), el(obs, "Card number")
    assert pw.filled and cc.filled                             # that much is told, and nothing of what is in them
    assert pw.password and cc.password and "hunter2" not in str(obs.to_dict()) and "4111" not in str(obs.to_dict())
    assert "127.0.0.1" in obs.window_title

    # where it says things are is where they are on screen
    x, y = dev.map.to_input(*el(obs, "Add to basket").center)
    dev.input.move(x, y)
    time.sleep(0.2)
    assert b.js("document.getElementById('add').matches(':hover')")

    # clicks leave the mouse alone
    dev.input.move(5, 5)
    for name, check in (("Add to basket", "document.getElementById('count').textContent === '1'"),
                        ("Shadow button", "window.shadowed === 1"), ("Inside frame", "window.framed === 1"),
                        ("Gift wrap", "document.getElementById('gift').checked"),
                        ("deals today", "location.hash === '#deals'")):
        assert act(dev, obs, name).ok, name
        assert b.js(check), name
    fancy = [e for e in obs.elements if "Fancy box" in e.label()]
    assert fancy and fancy[0].role == "checkbox"
    assert dev.input.position() == (5.0, 5.0)

    # typing: replaces, appends, presses a real Enter, works in rich editors; secrets are refused
    assert act(dev, obs, "Search", "type", text="नमस्ते two  words", clear=True, submit=True).ok
    time.sleep(0.2)
    assert b.js("window.entered") == ["नमस्ते two  words", True]
    assert act(dev, obs, "Message", "type", text=" there").ok
    assert b.js("document.getElementById('rich').innerText.trim()") == "Hi there"
    r = act(dev, obs, "Password", "type", text="x")
    assert not r.ok and "user must fill it in" in r.error
    assert b.js("document.getElementById('pw').value") == "hunter2"
    assert dev.input.position() == (5.0, 5.0)

    # a click that did nothing is done with the real mouse the next time, once the page confirms where it is
    dev.injected.user_at = 0
    assert act(dev, obs, "Trusted only").ok
    assert b.js("window.log") == [False]
    r = act(dev, obs, "Trusted only")  # the page has scrolled since that look: the pointer would land elsewhere
    assert not r.ok and "didn't land" in r.error and b.js("window.log") == [False]
    obs = look(dev)
    assert act(dev, obs, "Trusted only").ok
    # The X server and the renderer deliver the native click asynchronously.
    # Wait for its receipt without ever repeating the click.
    end = time.monotonic() + 2
    while b.js("window.log") == [False] and time.monotonic() < end:
        time.sleep(0.03)
    assert b.js("window.log") == [False, True]

    # a button that turned into another one is not clicked
    b.js("document.getElementById('swap').textContent = 'Pay now'")
    r = act(dev, obs, "Cancel order")
    assert not r.ok and "look again" in r.error and "swap" not in b.js("window.log")

    # scrolling, and reading what isn't on screen
    was = b.js("scrollY")
    assert dev.perform({"action": "scroll", "direction": "down", "amount": 5}, {}).ok
    assert b.js("scrollY") == was + 500
    from jester_core.tools.browser import tools
    t = {x.name: x for x in tools(link, ["mybank"])}
    assert "order 4417" in t["browser.read"].run({}, None) and "hunter2" not in t["browser.read"].run({}, None)

    # tabs
    assert "Shop test page" in t["browser.open"].run({"url": url + "?two"}, None)
    rows = t["browser.tabs"].run({}, None).splitlines()
    assert len(rows) == 2 and "← on screen" in rows[1]
    assert not act(dev, obs, "Add to basket").ok  # another tab is in front now
    t["browser.switch"].run({"tab": int(rows[0].split(":")[0])}, None)
    names = [e.label() for e in look(dev).elements]                  # the scrolled one
    assert "Add to basket" not in names and "Chat with us" in names  # a fixed button in a box that scrolled away


def test_a_whole_task_through_the_agent(rig):
    """The real loop and approval gate with a scripted model: clicks and types in the page, reads all of it, and still
    needs your click before it sends."""
    from jester_core import config, tools
    from jester_core.loop import Agent
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_core.tools import browser

    b, link, dev, url = rig
    b.do("goto", url=url + "?task")
    b.js("document.getElementById('swap').textContent = 'Send order'")
    look(dev)
    seen = []

    def model(req):
        text = req.messages[-1].text
        seen.append(text)

        def n(label):
            return int(next(ln for ln in text.splitlines() if f'"{label}"' in ln and ln.startswith("[")).split("]")[0][1:])
        return json.dumps([
            lambda: {"actions": [{"action": "click", "target": {"element": n("Add to basket")}, "reason": "Adding"},
                                 {"action": "type", "target": {"element": n("Name")}, "text": "Sam", "reason": "Name"}]},
            lambda: {"actions": [{"action": "tool", "name": "browser.read", "args": {}, "reason": "Reading"}]},
            lambda: {"actions": [{"action": "click", "target": {"element": n("Send order")}, "reason": "Sending"}]},
            lambda: {"actions": [{"action": "done", "summary": "Sent order 4417", "success": True}]},
        ][len(seen) - 1]())

    asked = []

    class You:
        def hud(self, doc): ...
        def ask(self, *a, **k): return None
        def point(self, *a, **k): return True
        def handoff(self, *a, **k): return False

        def approve(self, prompt, category, *a, **k):
            asked.append((prompt, category))
            return True

    cfg = config.load(None)
    cfg.roles = {"planner": ["fake:demo"]}
    cfg.planner["chooser"] = False
    agent = Agent(cfg, dev, You(), Router(cfg, providers={"fake": FakeProvider("fake", responder=model)}), settle_s=0.2)
    agent.tools = tools.ToolBox()
    agent.tools.add_source(lambda: browser.tools(link))
    dev.input.move(5, 5)
    res = agent.run("add it to the basket, put Sam as the name and send the order")
    assert res.status == "done" and res.success, res.summary
    assert b.js("[document.getElementById('count').textContent, document.getElementById('name').value]") == ["1", "Sam"]
    assert "order 4417" in seen[2]                                   # below the fold, read as a tool result
    assert len(asked) == 1 and "Send order" in asked[0][0] and b.js("window.log") == ["swap"]
    assert dev.input.position() == (5.0, 5.0)


def test_a_list_and_a_date_on_a_page_from_the_old_days(rig):
    """No doctype: there ":hover" alone only counts for links, so a list could never be clicked."""
    b, link, dev, url = rig
    b.do("goto", url=url.replace("page_test", "old_page_test"))
    dev.input.move(5, 5)
    obs = look(dev)
    assert b.js("document.compatMode") == "BackCompat" and el(obs, "City").options == ["Berlin", "Pune", "Lyon"]
    assert act(dev, obs, "City", "type", text="pune").ok and act(dev, obs, "Day", "type", text="2026-12-25").ok
    assert b.js("[city.value, day.value, changed.join()]") == ["Pune", "2026-12-25", "city,day"]
    assert dev.input.position() == (5.0, 5.0)                        # without opening anything
    r = act(dev, obs, "City", "type", text="Rome")
    assert not r.ok and "Berlin, Pune, Lyon" in r.error
    assert act(dev, obs, "City").ok                                   # with the real mouse, if that is asked for
    end = time.monotonic() + 2
    while b.js("window.pressed") != "city" and time.monotonic() < end:
        time.sleep(0.03)
    assert b.js("window.pressed") == "city"
    dev.input.hotkey(["esc"])


def test_moving_your_mouse_meanwhile_does_not_pause_it(rig):
    from jester_desktop.guard import Guard, GuardCallbacks
    from jester_desktop.runner import QtInteraction

    b, link, dev, url = rig
    b.do("goto", url=url + "?mine")
    took = []
    guard = Guard(dev.injected, GuardCallbacks(takeover=took.append))
    assert guard.start()
    ui = QtInteraction(lambda doc: None, guard, {"acting"})
    stop = threading.Event()

    def wiggle():
        x = 0
        while not stop.is_set():
            x = (x + 40) % 900
            subprocess.run(["xdotool", "mousemove", str(100 + x), "790"], check=True)
            time.sleep(0.03)
    t = threading.Thread(target=wiggle)
    t.start()

    def five_clicks():
        for _ in range(5):
            obs = look(dev)
            ui.hud({"state": "acting"})
            assert act(dev, obs, "Add to basket").ok
            time.sleep(0.25)
            ui.hud({"state": "thinking"})
    try:
        dev.on_hands = lambda using: guard.arm() if using else guard.disarm()
        five_clicks()
        assert took == [] and b.js("document.getElementById('count').textContent") == "5"
        dev.on_hands = None                                          # and the mouse really was moving:
        five_clicks()
        assert took
    finally:
        dev.on_hands = None
        stop.set()
        t.join()
        guard.stop_listening()


# ------------------------------------------------------------------------------ background tasks, in a tab of their own

def bg_look(dev, want=None):
    for _ in range(25):
        obs = dev.observe()
        if obs.elements and (want is None or want in " ".join([obs.window_title, *(e.label() for e in obs.elements)])):
            return obs
        time.sleep(0.2)
    raise AssertionError((want, obs.window_title, [e.label() for e in obs.elements]))


def test_a_background_tab_never_touches_yours(rig):
    from jester_core.tools import ToolError
    from jester_core.tools.browser import own_tab_tools
    from jester_desktop.background import BackgroundDevice

    b, link, dev, url = rig
    b.do("goto", url=url + "?mine")
    look(dev)
    b.js("document.getElementById('name').focus()")
    dev.input.move(5, 5)
    page = url.replace("page_test", "background_test")
    bg = BackgroundDevice(link)
    assert "no page is open" in bg.observe().window_title
    t = {x.name: x for x in own_tab_tools(bg.ask, ["mybank"])}
    with pytest.raises(ToolError, match="no page is open"):
        t["browser.read"].run({}, None)
    with pytest.raises(ToolError, match="blocked"):
        t["browser.open"].run({"url": "https://mybank.example"}, None)
    assert "Travel desk" in t["browser.open"].run({"url": page}, None)

    def mine():  # your tab is still in front, with your cursor in the same field, and the mouse never moved
        assert b.js("[document.visibilityState, document.activeElement.id, location.search]") == ["visible", "name", "?mine"]
        assert dev.input.position() == (5.0, 5.0)

    obs = bg_look(bg)
    mine()
    assert obs.image is None and obs.platform == "browser" and "127.0.0.1" in obs.window_title
    assert el(obs, "Class").options == ["Sleeper", "Third AC", "Second AC"]
    from jester_core.grounding import som
    assert 'options="Sleeper | Third AC | Second AC"' in som.render(obs)

    assert act(bg, obs, "Going to", "type", text="Goa").ok
    r = act(bg, obs, "Day", "type", text="Friday")
    assert not r.ok and "2026-12-31" in r.error
    assert act(bg, obs, "Day", "type", text="2026-12-25").ok
    r = act(bg, obs, "Class", "type", text="First")
    assert not r.ok and "Third AC" in r.error
    assert "use type" in act(bg, obs, "Class").error
    assert act(bg, obs, "Class", "type", text="third ac").ok
    r = act(bg, obs, "PIN", "type", text="1234")
    assert not r.ok and "user must fill it in" in r.error
    assert act(bg, obs, "Note", "type", text="window seat").ok
    assert act(bg, obs, "Remarks", "type", text=" there").ok
    obs = bg_look(bg)
    assert el(obs, "Note").value == "window seat" and "Hi there" in el(obs, "Remarks").value
    assert "screen" in act(bg, obs, "Ticket file").error
    assert not bg.perform({"action": "hotkey", "keys": ["ctrl", "t"]}, {}).ok
    mine()

    # a click that does nothing says so in the end instead of taking the mouse
    assert act(bg, obs, "Dead button").ok and act(bg, obs, "Dead button").ok
    r = act(bg, obs, "Dead button")
    assert not r.ok and "nothing" in r.error
    assert act(bg, obs, "Hold seat").ok
    bg_look(bg, "Seat held")

    # Enter sends the form, like a real one
    obs = bg_look(bg)
    assert act(bg, obs, "Going to", "type", text="Goa", clear=True, submit=True).ok
    obs = bg_look(bg, "Trains to Goa on 2026-12-25 in 3a: 3 found")
    assert "Results" in obs.window_title
    # reading all of it, scrolling, a link that wants a new tab stays in ours, and back
    assert "Reference R-2291" in t["browser.read"].run({}, None)
    assert bg.perform({"action": "scroll", "direction": "down", "amount": 20}, {}).ok
    bg.perform({"action": "scroll", "direction": "up", "amount": 20}, {})
    obs = bg_look(bg, "Offers")
    assert act(bg, obs, "Offers").ok
    bg_look(bg, "Offers page")
    assert "Results" in t["browser.back"].run({}, None)
    mine()

    # it can only work in tabs Jester opened
    from jester_core.tools.browser import tools
    rows = {x.name: x for x in tools(link)}["browser.tabs"].run({}, None).splitlines()
    front = int(next(r for r in rows if "on screen" in r).split(":")[0])
    other = BackgroundDevice(link)
    other.tab = front
    assert "isn't Jester's" in other.observe().window_title
    n = len(rows)
    bg.close()
    assert len({x.name: x for x in tools(link)}["browser.tabs"].run({}, None).splitlines()) == n - 1
    assert "closed" in bg.observe().window_title or "isn't" in bg.observe().window_title
    assert "Travel desk" in {x.name: x for x in own_tab_tools(bg.ask)}["browser.open"].run({"url": page}, None)
    bg.show()
    time.sleep(0.4)
    assert "Travel desk" in look(dev).window_title
    bg.close()  # you are looking at it: it stays
    assert "Travel desk" in bg.observe().window_title


def test_concurrent_background_tabs_keep_their_own_fields(rig):
    from concurrent.futures import ThreadPoolExecutor
    from jester_desktop.background import BackgroundDevice

    b, link, _, url = rig
    b.do("goto", url=url + "?mine")
    b.js("document.getElementById('name').focus()")
    tabs = [BackgroundDevice(link), BackgroundDevice(link)]
    together = threading.Barrier(2, timeout=8)

    def fill(tab, city):
        together.wait()
        tab.ask("bg_open", {"url": url.replace("page_test", "background_test")}, 20)
        assert act(tab, bg_look(tab), "Going to", "type", text=city).ok
        together.wait()
        assert el(bg_look(tab), "Going to").value == city

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(fill, tabs, ["Goa", "Pune"]))
        assert tabs[0].tab != tabs[1].tab
        assert b.js("[document.visibilityState, document.activeElement.id, location.search]") == ["visible", "name", "?mine"]
    finally:
        for tab in tabs:
            tab.close()


def test_the_whole_page_as_a_list(rig):
    """What jester_page "snapshot" gives a connected program."""
    b, link, dev, url = rig
    b.do("goto", url=url)
    end = time.monotonic() + 8
    while not link.connected and time.monotonic() < end:
        time.sleep(0.05)
    got = dev.page.link.post("outline", {}).result(6)
    lines = got["text"].split("\n")
    assert got["url"].startswith(url) and lines[0] == "# Weekly basket" and not got["cut"]
    assert "[field] Search: old words" in lines and "[field] Password: (filled, not shown)" in lines and "[field] Card number: (filled, not shown)" in lines
    assert any(x.startswith("[link] ") and " -> http" in x for x in lines) and any(x.startswith("[button] ") for x in lines)
    assert "hunter2" not in got["text"] and "4111" not in got["text"] and len(lines) == len([x for x in lines if x.strip()])
    print(got["text"])


def test_a_pages_errors_are_only_heard_once_asked_for(rig):
    b, link, dev, url = rig
    b.do("goto", url=url)
    end = time.monotonic() + 8
    while not link.connected and time.monotonic() < end:        # the test before may have let the connection rest
        time.sleep(0.05)
    assert link.connected

    def ask(op="errors"):
        return dev.page.link.post(op, {}).result(6)
    b.do("goto", url=url)
    time.sleep(0.3)
    assert b.js("typeof window.__jesterErrors") == "undefined"
    b.js("console.error('before')")
    first = ask()
    assert first["errors"] == [] and first["since"] == "asked" and first["url"].startswith(url)
    b.js("(console.error('wrong total', {sum: 3}), setTimeout(() => { missing.call() }, 0), Promise.reject(new Error('no network')), 1)")
    end = time.monotonic() + 3
    while len(got := ask()["errors"]) < 3 and time.monotonic() < end:
        time.sleep(0.05)
    assert got[0] == 'wrong total {"sum":3}' and any("missing is not defined" in x for x in got) and any("no network" in x for x in got)
    # A reload is heard from its start: that is how an app is developed.
    b.do("goto", url=url + "?again")
    again = ask()
    assert again["since"] == "load" and "before" not in str(again)
    ask("errors_off")
    assert b.js("typeof window.__jesterErrors") == "undefined"
    b.do("goto", url=url + "?off")
    assert b.js("typeof window.__jesterErrors") == "undefined"


def test_paused_by_unpairing(rig):
    b, link, dev, url = rig
    link.forget_all()
    assert not link.connected
    obs = look(dev, want=False)
    assert obs.image is not None and dev.page.do("click", {"ref": "1:x:1"}) is None
