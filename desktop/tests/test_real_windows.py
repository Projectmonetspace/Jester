"""The whole way on a real Windows screen: Jester sees a real program, moves the real mouse, types with the real keyboard, asks you
before it sends, and stops. Only the model is a script (it picks elements by name from the prompt it gets, as a model would)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="a real Windows screen")

from jester_core.config import load
from jester_core.loop import Agent, AgentControl, NullInteraction
from jester_core.providers.base import ProviderError
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_core.taskstore import TaskStore, done_steps, resume_text
from jester_desktop import native
from jester_desktop.device import DesktopDevice

DONE = {"action": "done", "summary": "Done", "success": True}


@pytest.fixture
def book():
    p = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path(__file__).with_name("form.ps1"))])
    try:
        end = time.monotonic() + 60
        while (got := native.pick("in TestBook, x", native.windows())) is None:
            assert time.monotonic() < end and p.poll() is None, "the test program didn't open"
            time.sleep(0.3)
        time.sleep(0.5)
        u, _ = native._win()
        u.SetWindowPos(got[0], -1, 0, 0, 0, 0, 0x0003)                # above everything the runner shows
        front(u, got[0])
        yield got[0]
    finally:
        p.kill()


def front(u, hwnd):
    """Windows gives the front only to whoever has the keyboard: click on its title bar, as you would."""
    if u.GetForegroundWindow() != hwnd:
        from pynput.mouse import Button, Controller
        x0, y0, x1, _ = native._rect(hwnd)
        m = Controller()
        m.position = ((x0 + x1) // 2, y0 + 12)
        m.click(Button.left)
        time.sleep(0.4)


class You(NullInteraction):
    def __init__(self, yes=True):
        super().__init__()
        self.yes, self.asked = yes, []

    def approve(self, prompt, category, timeout_s, control):
        self.asked.append((category, prompt))
        return self.yes


def run(task, turns, you=None, control=None, hook=None, **attrs):
    """turns: per reply a list of actions (or a function that gives it); "@Name" as a target is looked up in the prompt."""
    left = list(turns)

    def model(req):
        now = left.pop(0)
        now = now() if callable(now) else now             # something happens while the model is thinking
        if isinstance(now, Exception):
            raise now
        text = req.messages[-1].text
        out = []
        for a in now:
            a = dict(a)
            if isinstance(a.get("target"), str):
                m = re.search(r"^\[(\d+)\][^\n]*" + re.escape(a["target"][1:]), text, re.M)     # in the list of the screen, not in what was done
                assert m, f"{a['target']} isn't in the prompt:\n{text[-3000:]}"
                a["target"] = {"element": int(m[1])}
            out.append(a)
        return json.dumps({"actions": out})
    cfg = load(None, {"roles": {"planner": ["fake:m"]}, "planner": {"stream": False, "chooser": False}})
    dev = DesktopDevice(cfg.desktop)
    a = Agent(cfg, dev, you or You(), Router(cfg, providers={"fake": FakeProvider("fake", responder=model)}), control=control, settle_s=0.5)
    a.model_waits = (0.1, 0.1, 0.1)
    for k, v in attrs.items():
        setattr(a, k, v)
    dev.input.cancelled = lambda: a.control.stopped
    if hook is not None:
        hook(a, dev)
    dev.begin_task()
    try:
        return a.run(task), a, dev
    finally:
        dev.end_task()


def shown(dev, start):
    return next((e.name for e in dev.observe().elements if e.name.startswith(start)), "")


def test_fill_in_and_press(book):
    res, _, dev = run("add Asha Rao to the list of people", [
        [{"action": "click", "target": "@Name", "reason": "The name field"}, {"action": "type", "text": "Asha Rao", "reason": "Her name"}],
        [{"action": "click", "target": "@Add", "reason": "Adding her"}],
        [{**DONE, "evidence": "Asha Rao"}]])
    assert res.success and res.verified is True, (res, res.history)
    assert shown(dev, "Asha Rao")


# ------------------------------------------------------------------ the screen changes after it was read
# A button that moved with what stands beside it is followed. One that now stands beside something else might be another one with
# the same name ("Delete", in a list), so Jester doesn't guess: it looks again, and asks you again.

def child(form, text="", kind=""):
    import ctypes
    u = ctypes.WinDLL("user32")
    u.FindWindowExW.restype, u.FindWindowExW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    h = u.FindWindowExW(form, None, None, text or None)
    while h and kind:
        name = ctypes.create_unicode_buffer(200)
        native._win()[0].GetClassNameW(h, name, 200)
        if kind in name.value.upper():
            break
        h = u.FindWindowExW(form, h, None, None)
    assert h, f"no {text or kind}"
    return h


def people(form):
    import ctypes
    n = ctypes.c_size_t()
    assert native._win()[0].SendMessageTimeoutW(child(form, kind="LISTBOX"), 0x018B, 0, None, 2, 5000, ctypes.byref(n))      # LB_GETCOUNT
    return n.value


def change_places(form, a="Add", b="Send"):
    """What a program does when it lays itself out again. The two buttons are the same size."""
    import ctypes
    from ctypes import wintypes
    u, corner = ctypes.WinDLL("user32"), wintypes.POINT(0, 0)
    u.ClientToScreen.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.POINT)]
    u.ClientToScreen(form, ctypes.byref(corner))
    a, b = child(form, a), child(form, b)
    at = {b: native._rect(a), a: native._rect(b)}
    for h, r in at.items():
        native._win()[0].SetWindowPos(h, None, r[0] - corner.x, r[1] - corner.y, 0, 0, 0x0015)      # keep size, order and focus
    time.sleep(0.4)
    assert all(native._rect(h)[:2] == r[:2] for h, r in at.items())


ADD = [{"action": "click", "target": "@Add", "reason": "Adding her"}]
NAME = {"action": "type", "target": "@Name", "text": "Asha Rao", "clear": True, "reason": "Her name"}
SEND = [{"action": "click", "target": "@Send", "reason": "Sending it"}]


def test_the_old_place_is_the_wrong_button(book):
    """So that the next tests mean something: whoever presses where "Add" was, sends."""
    from pynput.mouse import Button, Controller
    x0, y0, x1, y1 = native._rect(child(book, "Add"))
    change_places(book)
    m = Controller()
    m.position = ((x0 + x1) // 2, (y0 + y1) // 2)
    m.click(Button.left)
    time.sleep(0.5)
    assert shown(DesktopDevice(load(None).desktop), "Sent 1") and people(book) == 40


def test_the_buttons_change_places_while_the_model_thinks(book):
    res, _, dev = run("add Asha Rao to the list of people", [[NAME], lambda: (change_places(book), ADD)[1], ADD, [{**DONE, "evidence": "Asha Rao"}]])
    assert "not done" in res.history[1].outcome and res.success and people(book) == 41 and shown(dev, "Asha Rao") and shown(dev, "Nothing sent"), res.history


def test_the_window_moves_while_the_model_thinks(book):
    def moved():
        x, y = native._rect(book)[:2]
        native._win()[0].SetWindowPos(book, None, x + 230, y + 90, 0, 0, 0x0015)
        time.sleep(0.4)
        return ADD
    res, _, dev = run("add Asha Rao to the list of people", [[NAME], moved, [{**DONE, "evidence": "Asha Rao"}]])
    assert [s.outcome for s in res.history] == ["ok", "ok"] and res.success and people(book) == 41 and shown(dev, "Asha Rao") and shown(dev, "Nothing sent"), res.history


class Slow(You):
    """While you read the question, something happens."""

    def __init__(self, then):
        super().__init__()
        self.then = then

    def approve(self, *args):
        if not self.asked:
            self.then()
        return super().approve(*args)


def test_the_buttons_change_places_while_you_decide(book):
    you = Slow(lambda: change_places(book))
    res, _, dev = run("send the note", [SEND, SEND, [{**DONE, "evidence": "Sent 1"}]], you)
    assert "not done" in res.history[0].outcome and res.success and res.verified is True and len(you.asked) == 2 and shown(dev, "Sent 1") and people(book) == 40, res.history


def test_what_you_said_yes_to_is_gone(book):
    def gone():
        change_places(book)
        native._win()[0].ShowWindow(child(book, "Send"), 0)
        time.sleep(0.3)
    res, _, dev = run("send the note", [SEND, [{**DONE, "success": False, "summary": "The button is gone"}]], Slow(gone))
    assert not res.success and any("not done" in s.outcome for s in res.history) and shown(dev, "Nothing sent") and people(book) == 40, res.history


def test_your_phone_says_yes_and_the_screen_has_changed(book, tmp_path, monkeypatch):
    """The whole computer side with its real screen, mouse and keyboard, and a pretend phone over a real encrypted connection. The buttons
    change places twice: while the model thinks, and while the question is on the phone."""
    from fake_phone import Phone
    from jester_desktop import runner, scheduler
    from jester_desktop.peer import Peers
    from jester_desktop.together import Together
    from test_background import Hud, Kit, Tab, until
    monkeypatch.setattr(scheduler, "screen_locked", lambda: False)
    turns = [lambda: (change_places(book), SEND)[1], SEND, SEND, [{**DONE, "evidence": "Sent 1"}]]

    def model(req):
        now = turns.pop(0)
        text = req.messages[-1].text                          # read before anything moves
        out = [dict(a) for a in (now() if callable(now) else now)]
        for a in out:
            if "target" in a:
                a["target"] = {"element": int(re.search(r"^\[(\d+)\][^\n]*Send", text, re.M)[1])}
        return json.dumps({"actions": out})
    cfg = load(None, {"roles": {"planner": ["fake:m"]}, "planner": {"stream": False, "chooser": False}})
    s = runner.Session(cfg, Hud(), router=Router(cfg, providers={"fake": FakeProvider("fake", responder=model)}), resident=True, kit=Kit(Tab()))
    t = Together(s, Peers(port=0, folder=tmp_path / "link", name="My PC"))
    phone = Phone(0)
    try:
        code = t.peers.open_pairing()
        phone.port = t.peers.port
        assert phone.pair(code) == "" and phone.connect() == ""
        t.start()
        until(t.peers.connected)
        phone.say({"t": "task", "id": "t1", "text": "send the note"})
        ask = phone.get("ask", timeout=40)
        assert ask["category"] == "send" and shown(DesktopDevice(cfg.desktop), "Nothing sent")
        change_places(book)
        phone.say({"t": "answer", "id": "t1", "q": ask["q"], "kind": "approve"})
        again = phone.get("ask", timeout=40)                    # that yes was for the screen as it was
        assert again["q"] != ask["q"] and shown(DesktopDevice(cfg.desktop), "Nothing sent") and people(book) == 40
        phone.say({"t": "answer", "id": "t1", "q": again["q"], "kind": "approve"})
        end = phone.get("state", timeout=40, where=lambda m: m["state"] == "ended")
        assert end["ok"] and shown(DesktopDevice(cfg.desktop), "Sent 1") and people(book) == 40, end
    finally:
        phone.close()
        t.close()
        s.stop()
        s.background.stop()


def test_nothing_is_sent_without_your_yes_and_not_twice_unseen(book):
    send = [{"action": "click", "target": "@Send", "reason": "Sending it"}]
    no = You(yes=False)
    res, _, dev = run("send the note", [send], no)
    assert res.status == "cancelled" and no.asked[0][0] == "send" and shown(dev, "Nothing sent")
    yes = You()
    res, _, dev = run("send the note", [send, [{**DONE, "evidence": "Sent 1"}]], yes)
    assert res.success and res.verified is True and shown(dev, "Sent 1") and len(yes.asked) == 1


def test_a_dropped_connection_in_the_middle(book):
    res, _, dev = run("send the note", [ProviderError("connection reset"), [{"action": "click", "target": "@Send", "reason": "Sending it"}],
                                        ProviderError("503", status=503), [{**DONE, "evidence": "Sent 1"}]])
    assert res.success and shown(dev, "Sent 1")


def test_stop_ends_a_long_text(book):
    control, long, pieces = AgentControl(), "all work and no play " * 230, []       # 5,000 letters are the most for one step

    def stop_soon(a, dev):
        real = dev.input._type
        dev.input._type = lambda text: (pieces.append(text), len(pieces) == 20 and control.stop(), real(text))[2]
    t = time.monotonic()
    res, _, dev = run("write the long text into the note", [
        [{"action": "type", "target": "@Note", "text": long, "clear": True, "reason": "Writing"}], [DONE]], control=control, hook=stop_soon)
    assert res.status == "stopped" and len(pieces) == 20 and time.monotonic() - t < 15
    time.sleep(1.5)                                       # the program still draws the last piece it was sent
    note = next(e.value for e in dev.observe().elements if e.name == "Note")
    assert note.startswith("all work") and len(note) < 900       # "First line" was cleared away, though this box doesn't know Ctrl+A
    time.sleep(1)
    assert next(e.value for e in dev.observe().elements if e.name == "Note") == note      # nothing goes on typing afterwards


def test_killed_in_the_middle_of_a_send(book, tmp_path):
    """The program dies after the click and before it could note it down: the next start knows, and warns you."""
    store = TaskStore(tmp_path / "tasks.json")
    store.begin("send the note", "act", [])

    class Died(BaseException):
        pass

    def die(*_):
        raise Died
    with pytest.raises(Died):
        run("send the note", [[{"action": "click", "target": "@Send", "reason": "Sending it"}]], on_intent=store.intent, on_checkpoint=die)
    rec = TaskStore(tmp_path / "tasks.json").recover()
    assert "not known whether this worked" in resume_text(rec)
    no = You(yes=False)
    res, a, dev = run(resume_text(rec), [[{"action": "click", "target": "@Send", "reason": "Sending it"}]], no, earlier=done_steps(rec["task"]))
    assert res.status == "cancelled" and shown(dev, "Sent 1")                              # once, not twice
    assert any("may have happened" in str(s.get("reply")) for s in no.states)


@pytest.fixture
def edge(tmp_path):
    """Microsoft Edge as somebody who has used it before finds it: without its welcome page."""
    import winreg

    from jester_desktop import launcher
    exe = launcher._program("msedge.exe")
    assert exe, "no Edge here"
    policies = r"SOFTWARE\Policies\Microsoft\Edge"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, policies) as k:
        winreg.SetValueEx(k, "HideFirstRunExperience", 0, winreg.REG_DWORD, 1)

    def end():
        subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], capture_output=True)
        time.sleep(1)
    subprocess.Popen([exe, "--no-first-run", "about:blank"])
    time.sleep(4)
    end()
    yield
    end()


def test_a_search_opens_its_results_with_no_model_and_no_keys(edge):
    for start in ("closed", "open"):
        t = time.monotonic()
        res, _, dev = run("Open Edge and search about transformer in llm", [])            # a model would have nothing to say
        took = time.monotonic() - t
        print(f"\nEdge was {start}: {took:.2f} s; {res.where_the_time_went()}")
        assert res.success and res.summary == "Searched the web for “transformer in llm”", (res, res.history)
        end = time.monotonic() + 10
        while "transformer in llm" not in (title := native.windows()[0][2]):
            assert time.monotonic() < end, title
            time.sleep(0.1)


def test_a_small_box_does_not_hide_its_window(book):
    """Like Chrome's "Restore pages?": it has the keyboard, but the window it belongs to can still be used."""
    u, _ = native._win()
    _, y0, x1, _ = native._rect(book)                                # beside the window: what a box covers is rightly left out
    ps = f"""Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form; $f.Text = 'Small box'; $f.Width = 220; $f.Height = 90; $f.TopMost = $true
$f.StartPosition = 'Manual'; $f.Left = {int(x1) + 20}; $f.Top = {int(y0)}
$o = New-Object Windows.Forms.NativeWindow; $o.AssignHandle([IntPtr]{book}); $f.Show($o); [Windows.Forms.Application]::Run($f)"""
    p = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps])
    try:
        end = time.monotonic() + 30
        while (got := next((w for w in native.windows() if w[2] == "Small box"), None)) is None:
            assert time.monotonic() < end and p.poll() is None
            time.sleep(0.2)
        front(u, got[0])
        assert u.GetForegroundWindow() == got[0]
        dev = DesktopDevice(load(None).desktop)
        obs = dev.observe()
        assert "TestBook" in obs.window_title and [e for e in obs.elements if e.name.startswith("Name")], (obs.window_title, obs.elements)
    finally:
        p.kill()


def test_apps_open_at_once_and_the_right_one_comes_forward(book):
    """No typing in the Start menu: the app starts directly, and Jester goes on when its window is there."""
    from jester_desktop import launcher
    t = time.monotonic()
    names = [a.name for a in launcher.installed_apps()]
    print(f"\n{len(names)} apps listed in {(time.monotonic() - t) * 1000:.0f} ms")
    assert len(names) > 10 and not launcher._installed.find("no such app at all")
    name = next(n for n in ("Notepad", "Paint", "Character Map", "WordPad") if n in names)

    class NoKeys:                       # the Start menu would need the keyboard
        cancelled = staticmethod(lambda: False)

        def hotkey(self, keys):
            raise AssertionError(f"typed {keys}")
    before = {w.id for w in launcher._list()}
    t = time.monotonic()
    ok, msg = launcher.open_app(name, NoKeys())
    took = time.monotonic() - t
    print(f"{name}: {msg}, {took * 1000:.0f} ms")
    new = [w for w in launcher._list() if w.id not in before]
    try:
        assert ok and new and msg == f"started {name}", (msg, launcher._list())
        u, _ = native._win()
        assert u.GetForegroundWindow() == new[0].id
        assert launcher.open_app("TestBook", NoKeys()) == (True, "switched")
        time.sleep(0.3)
        assert launcher.open_app(name, NoKeys()) == (True, "switched")
        time.sleep(0.3)
        assert u.GetForegroundWindow() == new[0].id
    finally:
        for w in new:
            native._win()[0].PostMessageW(w.id, 0x0010, 0, 0)       # WM_CLOSE


def test_local_minimize(book):
    u, _ = native._win()
    assert u.GetForegroundWindow() == book
    res, _, _ = run("minimize this window", [])
    assert res.success and res.verified and u.IsIconic(book), res.summary


def test_read_windows_capacity():
    from jester_desktop import capacity
    assert capacity.processor()
    total, available = capacity.memory()
    assert 0 < available <= total


def test_repeated_minimize_list_on_three_real_windows(monkeypatch):
    """Use isolated test forms. Map their names only, leaving Win32 state checks and commands real."""
    script = """Add-Type -AssemblyName System.Windows.Forms
$forms = foreach ($name in 'notepad','chrome','chatgpt') {
    $f = New-Object Windows.Forms.Form
    $f.Text = 'Jester window test ' + $name
    $f.Show()
    $f
}
[Windows.Forms.Application]::Run()"""
    proc = subprocess.Popen(["powershell", "-NoProfile", "-Command", script])
    try:
        end = time.monotonic() + 30
        while True:
            forms = [(h, title.removeprefix("Jester window test "), title)
                     for h, _, title in native.windows() if title.startswith("Jester window test ") and native._pid(h) == proc.pid]
            if len(forms) == 3:
                break
            assert time.monotonic() < end and proc.poll() is None
            time.sleep(0.1)
        u, _ = native._win()
        time.sleep(0.4)
        assert not any(u.IsIconic(h) for h, _, _ in forms)
        monkeypatch.setattr(native, "windows", lambda: forms)
        for repeat in (False, True):
            result, _, _ = run("Minimize Notepad, minimize Chrome, minimize Chat GPT.", [])
            assert result.success and result.steps == 3, result.summary
            assert all(u.IsIconic(h) for h, _, _ in forms)
            assert result.summary.count("already minimized") == (3 if repeat else 0)
    finally:
        proc.kill()


def test_voice_desktop_is_free_during_each_browser_mode(book, monkeypatch):
    """A live Win32 form and the real session. Only the tabs and planner are offline fixtures."""
    import threading

    from jester_desktop.listen import HandsFree
    from jester_desktop.runner import Session
    from test_background import Hud, Kit, Tab, pc, reply, until

    pc(monkeypatch)
    u, _ = native._win()
    cfg = load(None, {"planner": {"chooser": False, "settle_s": 0}})
    cfg.roles = {"planner": ["fake:m"]}
    cfg.providers["fake"] = {"kind": "fake"}
    release = threading.Event()
    opened, closed = [], []

    class Tabs(Tab):
        def do(self, op, args):
            if op == "bg_open":
                assert args["tab"] is None
                name = args["url"].split("/")[2]
                tab = {"harbor.example": 1, "museum.example": 2, "metro.example": 3}[name]
                opened.append(tab)
                assert release.wait(20)
                return {"id": tab, "title": name, "url": args["url"]}
            if op == "bg_close":
                closed.append(args["tab"])
            return super().do(op, args)

    def model(req):
        text = req.messages[-1].text
        for tab_id, name in enumerate(("harbor.example", "museum.example", "metro.example"), 1):
            if name in text and tab_id not in opened:
                return reply({"action": "tool", "name": "browser.open", "args": {"url": "https://" + name + "/"},
                              "reason": "Read the requested page"})
        return reply(DONE)

    provider = FakeProvider("fake", responder=model)
    router = Router(cfg, providers={"fake": provider})
    cfg.browser["swarm"] = True
    s = Session(cfg, Hud(), router=router, resident=True, kit=Kit(Tabs()))
    hf = HandsFree(cfg, on_command=s.submit)
    def say(words):
        assert hf.hear("Jester, " + words, free=False) == "command"

    try:
        for count in (1, 3):
            release.clear()
            if count == 1:
                say("in the background, check harbor.example for the next ferry to Bay Island.")
            else:
                say("swarm")
                say("first task, find the closing time on museum.example.")
                say("second task. Check metro.example for the price of a day pass.")
            until(lambda: len(opened) == count, 10)
            assert u.GetForegroundWindow() == book and not u.IsIconic(book)
            calls = len(provider.requests)
            say("minimize this window")
            result = s.wait(10)
            assert result and result.success and u.IsIconic(book)
            assert s.background.running and len(provider.requests) == calls
            release.set()
            until(lambda: len(closed) == count and not s.background.running, 10)
            assert u.IsIconic(book)
            if count == 1:
                u.ShowWindow(book, 9)
                front(u, book)
        assert sorted(opened) == sorted(closed) == [1, 2, 3]
    finally:
        release.set()
        s.stop()
        router.close()
