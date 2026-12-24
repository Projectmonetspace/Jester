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
