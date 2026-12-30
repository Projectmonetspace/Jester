"""Time live, reviewed sends and replies on localhost. No models, real phones or saved profiles.

Run from the repository root with uv run --locked python bench/paired_conversation.py.
"""
import csv
import sys
import tempfile
import threading
import time
from pathlib import Path

from jester_desktop.conversation import Conversation
from jester_desktop.peer import Peers

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop" / "tests"))
from fake_phone import Phone  # noqa: E402


def measure(peers, phone, writer):
    for batch in range(6):
        changed = threading.Event()
        session = Conversation(phone.id, peers.send)

        def receive(who, msg):
            session.receive(who, msg)
            changed.set()

        peers.on_message = receive
        session.begin()
        hello = phone.get("conversation")
        assert hello["op"] == "hello"
        address = dict(t="conversation", key="a" * 32, to=hello["key"])
        phone.say(dict(address, op="ready"))
        assert changed.wait(5) and session.view()[1]
        for i in range(5):
            changed.clear()
            text = "a" * (64 if batch % 2 == 0 else 4000)
            start = time.perf_counter_ns()
            assert session.share(text)
            msg = phone.get("conversation")
            assert msg["text"] == text and msg["n"] == i + 1 and "m" not in msg
            phone.say(dict(address, op="entry", text=text, n=i+1))
            assert changed.wait(5)
            rows = session.view()[2]
            end = time.perf_counter_ns()
            assert len(rows) == 2 * (i+1) and rows[-1] == ("Phone", text)
            writer.writerow([batch+1, i+1, len(text), end-start])
        session.close()
        assert phone.get("conversation")["op"] == "close"


def main():
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["session", "exchange", "bytes_each_way", "loopback_ns"])
    with tempfile.TemporaryDirectory() as tmp:
        peers = Peers(port=0, folder=Path(tmp), name="Benchmark")
        code = peers.open_pairing()
        phone = Phone(peers.port)
        try:
            assert code and not phone.pair(code) and not phone.connect()
            measure(peers, phone, writer)
        finally:
            phone.close()
            peers.stop()


if __name__ == "__main__":
    main()
