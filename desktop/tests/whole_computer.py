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
