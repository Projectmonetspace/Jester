"""Workers: the protocol with a pretend worker everywhere, and a real virtual screen where Xvfb is installed."""
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from jester_core.config import load
from jester_core.datatypes import ActionResult, DeviceLost, Element, Observation
from jester_desktop import workers
from jester_desktop.workers import WorkerDevice
from PIL import Image

HERE = Path(__file__).resolve().parent
real = pytest.mark.skipif(not sys.platform.startswith("linux") or not all(map(shutil.which, ("Xvfb", "openbox", "dbus-daemon"))),
                          reason="needs Xvfb, openbox and dbus-daemon")


class Screen:
    def __init__(self):
        self.did, self.colour, self.ended = [], (200, 10, 10), False

    def begin_task(self):
        pass

    def end_task(self):
        self.ended = True

    def observe(self):
        return Observation("desktop", 64, 48, [Element(1, "button", (1.0, 2.0, 30.0, 10.0), "भेजें", clickable=True)], 1.0,
                           "Shop", "Orders", True, Image.new("RGB", (64, 48), self.colour))

    def perform(self, action, points):
        self.did.append((action, points))
        if action["action"] == "drag":
            raise RuntimeError("no drag here")
        return ActionResult(True)


def test_the_worker_answers_one_line_each():
    ask = [{"id": 1, "do": "observe"}, {"id": 2, "do": "observe"}, "junk",
           {"id": 3, "do": "perform", "action": {"action": "click"}, "points": {"target": [5, 6]}},
           {"id": 4, "do": "perform", "action": {"action": "drag"}, "points": {}}, {"id": 5, "do": "format the disk"}]
    out, screen = io.BytesIO(), Screen()
    lines = b"".join((x if isinstance(x, str) else json.dumps(x)).encode() + b"\n" for x in ask)
    assert workers.serve(device=screen, stdin=io.BytesIO(lines), stdout=out) == 0
    got = [json.loads(ln) for ln in out.getvalue().splitlines()]
    assert got[0]["jester"] == "worker" and [g["id"] for g in got[1:]] == [1, 2, 3, 4, 5]
    assert "image" in got[1]["data"] and got[2]["data"]["same"] and "image" not in got[2]["data"]
    assert got[3]["data"]["ok"] and "no drag here" in got[4]["error"] and not got[5]["ok"]
    assert screen.did[0] == ({"action": "click"}, {"target": (5, 6)}) and screen.ended


def pretend(tmp_path, body):
    f = tmp_path / "w.py"
    f.write_text("import json, sys, time\ndef say(d): print(json.dumps(d), flush=True)\n" + body, encoding="utf-8")
    return [sys.executable, str(f)]


def test_what_can_go_wrong(tmp_path):
    with pytest.raises(DeviceLost, match="couldn't start"):
        WorkerDevice("box", ["/no/such/program"])
    with pytest.raises(DeviceLost, match="is gone: Permission denied"):
        WorkerDevice("box", pretend(tmp_path, "print('Permission denied', file=sys.stderr); sys.exit(255)"))
    with pytest.raises(DeviceLost, match="another version"):
        WorkerDevice("box", pretend(tmp_path, "say({'jester': 'worker', 'protocol': 99}); sys.stdin.read()"))
    with pytest.raises(DeviceLost, match="needs Xvfb"):
        WorkerDevice("box", pretend(tmp_path, "say({'jester': 'worker', 'protocol': 2, 'error': 'needs Xvfb'})"))


def test_a_login_message_a_lost_line_and_esc_at_the_other_end(tmp_path):
    stopped = threading.Event()
    dev = WorkerDevice("box", pretend(tmp_path, "print('Welcome to box!', flush=True)\n"
                       "say({'jester': 'worker', 'protocol': 2})\nsay({'event': 'stop'})\nsys.stdin.readline(); sys.exit(3)"),
                       stopped.set)
    assert stopped.wait(3)
    with pytest.raises(DeviceLost, match="box is gone"):
        dev.observe()
    assert not dev.perform({"action": "click"}, {}).ok
    dev.close()


def test_which_words_choose_a_worker():
    cfg = load(None)
    cfg.workers = {"Box": {"command": "ssh me@box jester worker --virtual"}}
    assert workers.available(cfg)["box"].startswith("ssh")
    assert workers.wanted("On box, download the report", cfg) == ("box", "download the report")
    assert workers.wanted("use my box computer to open the news", cfg) == ("box", "open the news")
    for other in ("on boxing day open the sale", "put it on box", "open box", "on monday open box"):
        assert workers.wanted(other, cfg) is None, other
    if workers.VIRTUAL in workers.available(cfg):
        assert workers.wanted("on the virtual screen, open orders", cfg) == ("virtual", "open orders")


@pytest.fixture
def orders(tmp_path, monkeypatch):
    """An app called Orders in the start menu."""
    apps = tmp_path / "share" / "applications"
    apps.mkdir(parents=True)
    saved = tmp_path / "saved.txt"
    (apps / "orders.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName=Orders\nExec={sys.executable} {HERE / 'worker_app.py'} {saved}\n", encoding="utf-8")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    return saved


def jester_screens():
    return subprocess.run(["pgrep", "-f", "Xvfb -displayfd"], capture_output=True, text=True).stdout.split()


@real
def test_a_whole_task_on_a_virtual_screen(orders, monkeypatch):
    """The background runner, the real loop, a real screen, app, mouse and keyboard; only the model is scripted."""
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_desktop import runner
    from test_background import Device, Hud, Kit, Tab, reply, until

    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    before, seen = jester_screens(), []

    def model(req):
        text = req.messages[-1].text
        seen.append(text)

        def n(label):
            return int(next(ln for ln in text.splitlines() if f'"{label}"' in ln and ln.startswith("[")).split("]")[0][1:])
        turn = len(seen)
        if turn == 1:
            return reply({"action": "open_app", "name": "Orders", "reason": "Opening Orders"})
        if '"Customer"' not in text and turn < 8:
            return reply({"action": "wait", "ms": 400})
        if '"Saved for' not in text:
            return reply({"action": "type", "target": {"element": n("Customer")}, "text": "Asha Rao", "reason": "Name"},
                         {"action": "click", "target": {"element": n("Save order")}, "reason": "Saving"})
        return reply({"action": "done", "summary": "Saved the order", "success": True, "evidence": "Saved for Asha Rao"})

    cfg = load(None)
    cfg.providers["fake"] = {"kind": "fake"}
    cfg.roles = {"planner": ["fake:m"]}
    cfg.planner["chooser"] = False
    s = runner.Session(cfg, Hud(), router=Router(cfg, providers={"fake": FakeProvider("fake", responder=model)}),
                       device=Device(), resident=True, kit=Kit(Tab()))
    s.kit.worker_box = lambda files: None
    told = []
    s.notify = lambda t, x: told.append((t, x))
    assert s.submit("on the virtual screen, save an order for Asha Rao") == "answer"
    until(lambda: told, 40)
    assert told == [("Done in the background", "Saved the order")], (told, seen[-1][-900:])
    assert orders.read_text(encoding="utf-8") == "Asha Rao"
    until(lambda: jester_screens() == before)          # the screen is gone again


@real
@pytest.mark.parametrize("names, risk, moves", [(("Open report", "Archive everything"), "none", "while the model thinks"),
                                                (("Delete draft", "Delete account"), "delete", "while the card is up")])
def test_real_buttons_change_places(tmp_path, monkeypatch, names, risk, moves):
    """A real app, the real mouse: the click lands on what was chosen, wherever it is by then."""
    from jester_core.loop import Agent, NullInteraction
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router

    apps = tmp_path / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "moving.desktop").write_text("[Desktop Entry]\nType=Application\nName=Moving\nExec="
                                         f'{sys.executable} {HERE / "moving_app.py"} {tmp_path} "{names[0]}" "{names[1]}"\n', encoding="utf-8")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    def swap():
        (tmp_path / "swap").touch()
        end = time.monotonic() + 5
        while not (tmp_path / "swapped").exists():
            assert time.monotonic() < end, "the buttons didn't change places"
            time.sleep(0.02)

    class You(NullInteraction):
        def approve(self, prompt, category, timeout_s, control):
            swap()
            return True

    def model(req):
        text = req.messages[-1].text
        if (tmp_path / "pressed").exists():
            return json.dumps({"actions": [{"action": "done", "summary": "ok", "success": True}]})
        line = next((ln for ln in text.splitlines() if f'"{names[0]}"' in ln and ln.startswith("[")), "")
        if not line:
            return json.dumps({"actions": [{"action": "wait", "ms": 300} if '"Moving"' in text else {"action": "open_app", "name": "Moving"}]})
        if risk == "none":
            swap()
        return json.dumps({"actions": [{"action": "click", "target": {"element": int(line[1:line.index("]")])}, "risk": risk}]})

    cfg = load(None, {"roles": {"planner": ["fake:m"]}, "planner": {"stream": False, "chooser": False}, "limits": {"max_steps": 12}})
    dev = WorkerDevice("box", [*workers._self_command(), "--virtual", "--size", "900x700"])
    try:
        Agent(cfg, dev, You(), Router(cfg, providers={"fake": FakeProvider("fake", responder=model)}), settle_s=0.3).run(
            "delete the draft" if risk == "delete" else "open the report")
    finally:
        dev.close()
    assert (tmp_path / "swapped").exists() and (tmp_path / "pressed").read_text(encoding="utf-8") == names[0]


@real
def test_hanging_up_takes_the_screen_away(orders):
    before = jester_screens()
    env = {k: v for k, v in os.environ.items() if k != "DISPLAY"}
    p = subprocess.Popen([*workers._self_command(), "--virtual", "--size", "900x700"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, env=env)
    assert json.loads(p.stdout.readline())["virtual"]
    assert len(jester_screens()) == len(before) + 1
    p.terminate()                                       # even when it is told to end the hard way
    p.wait(10)
    time.sleep(0.3)
    assert jester_screens() == before
