"""Background work in a Windows program: found by its name, worked without the mouse, the keyboard or the front window."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from jester_desktop import native

OPEN = [(1, "notepad", "Untitled - Notepad"), (2, "EXCEL", "Budget.xlsx - Excel"), (3, "ApplicationFrameHost", "Calculator"),
        (4, "chrome", "Mail - Google Chrome"), (5, "explorer", "Documents")]


@pytest.mark.parametrize("text,got", [
    ("in Notepad, write milk and eggs", (1, "Notepad", "write milk and eggs")),
    ("in notepad write milk and eggs", (1, "notepad", "write milk and eggs")),
    ("in the Calculator app, add 5 and 7", (3, "Calculator", "add 5 and 7")),
    ("with Excel: sum column B", (2, "Excel", "sum column B")),
    ("in Google Chrome, find a flight", None),                  # a browser has tabs of its own
    ("in Notepad", None), ("in Notepads, write", None), ("find a flight in Notepad", None), ("in Word, write a letter", None)])
def test_the_program_you_name(text, got):
    assert native.pick(text, OPEN) == got


def test_the_model_is_told_what_works_there():
    from jester_core import prompts, spec
    from jester_core.datatypes import Observation
    ctx = prompts.PromptContext("write milk", "window", Observation("window", 100, 100, app="notepad"), [], "", [], "act", True, 50)
    text = prompts.system_prompt(ctx)
    assert "in one program's window" in text and "- hotkey" not in text and "- drag" not in text
    assert {k for k, v in spec.actions().items() if "window" in v["platforms"]} == {"click", "scroll", "type", "wait", "tool", "look", "ask_user", "done"}


# ------------------------------------------------------------------ a real program, on Windows

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="a real Windows program")


@pytest.fixture(scope="module")
def book():
    p = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path(__file__).with_name("form.ps1"))])
    try:
        end = time.monotonic() + 60
        while (got := native.pick("in TestBook, x", native.windows())) is None:
            assert time.monotonic() < end and p.poll() is None, "the test program didn't open"
            time.sleep(0.3)
        time.sleep(0.5)
        yield got[0]
    finally:
        p.kill()


@pytest.fixture
def opened(book):
    """Devices that are closed in this thread, as a background task does."""
    made = []

    def make():
        made.append(native.WindowDevice(book, "TestBook"))
        return made[-1]
    yield make
    for d in made:
        d.close()


def find(dev, name, role=None):
    o = dev.observe()
    return next(e for e in o.elements if e.name == name and (role is None or e.role == role))


def do(dev, action, name=None, role=None, **kw):
    target = {"target": {"element": find(dev, name, role).id}} if name else {}
    return dev.perform({"action": action, **target, **kw}, {})


@windows_only
def test_it_works_behind_other_windows_and_leaves_yours_in_front(book, opened):
    from pynput.mouse import Controller
    cover = subprocess.Popen(["powershell", "-NoProfile", "-Command",
                              "Add-Type -AssemblyName System.Windows.Forms; $f=New-Object Windows.Forms.Form -Property "
                              "@{Text='Yours';Width=700;Height=700;StartPosition='Manual';Location='0,0';TopMost=$true};"
                              "$f.Add_Shown({$f.Activate()}); [Windows.Forms.Application]::Run($f)"])
    try:
        end = time.monotonic() + 60
        while not any(t == "Yours" for _, _, t in native.windows()):
            assert time.monotonic() < end
            time.sleep(0.3)
        time.sleep(1)
        u, _ = native._win()
        front, mouse = u.GetForegroundWindow(), Controller().position
        dev = opened()
        assert do(dev, "type", "Name", text="Asha Rao").ok and find(dev, "Name").value == "Asha Rao"
        assert do(dev, "click", "Add").ok
        time.sleep(0.4)
        assert find(dev, "Asha Rao").role == "list_item" and find(dev, "Name").value == ""
        assert do(dev, "click", "Favourite").ok and find(dev, "Favourite").checked is True
        assert do(dev, "type", "Note", text="\nSecond line").ok
        assert find(dev, "Note").value.replace("\r", "") == "First line\nSecond line"          # added, not replaced
        assert do(dev, "type", "Note", text="Only this", clear=True).ok and find(dev, "Note").value == "Only this"
        assert do(dev, "type", "Name", text="Ravi", submit=True).ok                               # Enter: the form's own button
        time.sleep(0.4)
        assert find(dev, "Ravi").role == "list_item"
        assert u.GetForegroundWindow() == front and Controller().position == mouse
        o = dev.observe()                                                                        # its own picture, not the cover's
        assert o.image.width == native._rect(book)[2] - native._rect(book)[0] and len(o.image.convert("L").getcolors(256) or range(300)) > 10
    finally:
        cover.kill()


@windows_only
def test_scrolling_dialogs_and_what_does_not_work(book, opened):
    dev = opened()
    first = next(e.name for e in dev.observe().elements if e.role == "list_item")
    assert dev.perform({"action": "scroll", "direction": "down", "amount": 5}, {}).ok
    assert next(e.name for e in dev.observe().elements if e.role == "list_item") != first
    t = time.monotonic()
    assert do(dev, "click", "About").ok                                             # opens a dialog that waits for you
    clicked = time.monotonic() - t
    time.sleep(0.8)
    t = time.monotonic()
    assert find(dev, "TestBook 1.0")
    looked = time.monotonic() - t
    print(f"click {clicked:.1f} s, look {looked:.1f} s")
    assert clicked < 2 and looked < 3, (clicked, looked)                            # the window behind it doesn't answer now
    assert do(dev, "click", "OK", "button").ok
    time.sleep(0.4)
    assert not any(e.name == "TestBook 1.0" for e in dev.observe().elements)
    assert "doesn't work in the background" in dev.perform({"action": "drag"}, {}).error or not dev.perform({"action": "drag"}, {}).ok
    assert "only plain clicks" in do(dev, "click", "Add", button="right").error


@windows_only
def test_a_minimised_program_opens_behind_the_others(book, opened):
    u, _ = native._win()
    u.ShowWindow(book, 7)
    time.sleep(0.4)
    front = u.GetForegroundWindow()
    dev = opened()
    assert find(dev, "Add") and u.GetForegroundWindow() == front


@windows_only
def test_a_whole_background_task(book, opened, monkeypatch):
    import json

    from jester_core.config import load
    from jester_core.loop import Agent
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    cfg = load(None, {"roles": {"planner": ["fake:m"]}})
    dev = opened()
    name, add = find(dev, "Name").id, find(dev, "Add").id
    script = [json.dumps({"actions": [{"action": "type", "target": {"element": name}, "text": "Meera", "clear": True, "reason": "Name"},
                                      {"action": "click", "target": {"element": add}, "reason": "Adding"}]}),
              json.dumps({"actions": [{"action": "done", "summary": "Added Meera", "success": True, "evidence": "Meera"}]})]
    a = Agent(cfg, dev, router=Router(cfg, providers={"fake": FakeProvider(script=script)}), settle_s=0.5)
    res = a.run("add Meera to my friends")
    assert res.success and res.verified is True, res


@windows_only
def test_in_a_thread_of_its_own_beside_the_windows_of_jester(book):
    """As in the app: the task has its thread, Qt runs in another, and Python tidies up in either."""
    import gc
    import threading

    from jester_desktop.app import ensure_qapp
    qapp, seen, wrong = ensure_qapp(), [], []

    def task():
        try:
            for i in range(4):
                dev = native.WindowDevice(book, "TestBook")
                for _ in range(4):
                    seen.append(len(dev.observe().elements))
                do(dev, "type", "Name", text=f"Person {i}", clear=True)
                dev.close()
        except Exception as e:  # noqa: BLE001
            wrong.append(e)
    t = threading.Thread(target=task)
    t.start()
    while t.is_alive():
        qapp.processEvents()
        gc.collect()
        time.sleep(0.01)
    for _ in range(20):
        qapp.processEvents()
        gc.collect()
    assert not wrong and len(seen) == 16 and min(seen) > 5
