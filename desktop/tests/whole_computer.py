"""A whole computer for the Android tests (TogetherTest.kt): the real session, agent loop, gate and link, with a scripted
model and a pretend screen. Driven over stdin; tells on stdout what the pill shows and what you are told."""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

os.environ["JESTER_HOME"] = tempfile.mkdtemp()

from jester_core.config import load  # noqa: E402
from jester_core.datatypes import ActionResult, Element, Observation  # noqa: E402
from jester_core.memory import Memory  # noqa: E402
from jester_core.providers.fake import FakeProvider  # noqa: E402
from jester_core.providers.router import Router  # noqa: E402
from jester_desktop import background, runner, scheduler  # noqa: E402
from jester_desktop.peer import Peers  # noqa: E402
from jester_desktop.together import Together  # noqa: E402
from PIL import Image  # noqa: E402
from test_background import DONE, SEND, Device, Hud, Kit, Tab, reply  # noqa: E402

lock = threading.Lock()


def say(**doc):
    with lock:
        print(json.dumps(doc), flush=True)


class Pill(Hud):
    def post(self, doc):
        super().post(doc)
        say(event="pill", state=self.shown[0], text=self.shown[1], reply=str(doc.get("reply") or ""))


def mobile_client(session):
    """One real stdio MCP client, local Qt dialogs with simulated decisions and a paired Android test app."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    from PySide6.QtWidgets import QMessageBox
    from jester_desktop.app import ensure_qapp
    from jester_desktop.agent_link import AgentLink
    from jester_desktop import agent_home
    from jester_core.tools.mcp import Server

    app = ensure_qapp()
    link = AgentLink(session)
    p = link.connect_program("x-lab", "Lab")
    link.choose(p, run="hybrid", share="demand", phone=session.together.peers.pick())
    link.give(p)
    command = agent_home.command("x-lab")
    client = Server("jester", {"command": command[0], "args": command[1:]})

    def run():
        client.connect()
        tools = {t["name"]: t for t in client.raw_tools}

        def call(name, **args):
            return json.loads(client.call(tools[name], args))

        req = call("jester_android_task", task="Check the screen")
        end = time.monotonic() + 25
        while req["state"] in ("queued", "pending", "running", "review") and time.monotonic() < end:
            time.sleep(0.04)
            req = call("jester_status", task_id=req["task_id"])
        if req["state"] == "done":                # and now the phone itself, without its model
            look = call("jester_phone_observe", detail="elements")
            end = time.monotonic() + 25
            while look["state"] in ("queued", "running") and time.monotonic() < end:
                time.sleep(0.04)
                look = call("jester_status", task_id=look["task_id"])
            req["looked"] = {k: look.get(k) for k in ("state", "reason", "app", "view", "screen")}
        say(event="mobile_result", looked=req.get("looked"), status=req["state"], summary=req.get("summary"), calls=req.get("calls"),
            device=req.get("device"), desktop_calls=session.router.usage.calls)

    try:
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(run)
            while not future.done():
                app.processEvents()
                if link.box:
                    yes = link.box.button(QMessageBox.StandardButton.Yes)
                    if yes.isEnabled():
                        yes.click()
                time.sleep(0.01)
            future.result()
    finally:
        client.close()
        link.remove_program("x-lab")
        app.processEvents()


def main():
    runner._pointer = lambda: (0, 0)
    background.SETTLED_S = 0.1
    scheduler.screen_locked = lambda: False
    cfg = load(None)
    cfg.roles = {"planner": ["fake:m"]}
    cfg.planner.update(chooser=False, settle_s=0)
    cfg.providers["fake"] = {"kind": "fake"}
    script = [reply(SEND), reply(DONE)]
    router = Router(cfg, providers={"fake": FakeProvider("fake", responder=lambda req: script.pop(0))})
    dev = Device()
    dev.begin_task = dev.end_task = lambda: None
    sent: list[Element] = []             # after a click the screen says so, as a real one would
    dev.observe = lambda: Observation("desktop", 640, 480, [Element(1, "button", (10, 10, 80, 20), "Send", clickable=True), *sent],
                                      0.0, "Mail", "Inbox", True, Image.new("RGB", (640, 480)))
    dev.perform = lambda a, p: say(event="did", action=a["action"]) or sent.append(
        Element(2 + len(sent), "text", (10, 40 + 20 * len(sent), 80, 20), "Sent")) or ActionResult(True)
    s = runner.Session(cfg, Pill(), router=router, device=dev, resident=True, kit=Kit(Tab()))
    s.notify = lambda title, text: say(event="told", title=title, text=text)
    peers = Peers(port=0, folder=Path(sys.argv[1]), name="Test PC")
    t = s.together = Together(s, peers)
    assert peers.start(), peers.error
    t.start()
    say(event="ready", port=peers.port)
    for line in sys.stdin:
        cmd, _, rest = line.strip().partition(" ")
        if cmd == "pair":
            say(event="code", code=peers.open_pairing())
        elif cmd == "review_open":
            view = t.open_conversation(peers.pick())
            say(event="opened", ok=view is not None)
        elif cmd == "review_send":
            say(event="review_sent", ok=bool(t.conversation and t.conversation.share(rest)))
        elif cmd == "review_rows":
            say(event="review_rows", rows=t.conversation.view()[2] if t.conversation else [])
        elif cmd == "review_clear":
            t.clear_conversation()
        elif cmd == "mobile_client":
            mobile_client(s)
        elif cmd == "say":
            s.submit(rest)
            t._wake.set()
        elif cmd == "facts":
            say(event="facts", facts=[f["text"] for f in Memory().facts])
        elif cmd == "quit":
            break
    s.stop()
    t.close()


main()
