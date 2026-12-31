"""A computer for the Android tests (LinkTest.kt): the real link, driven over stdin, telling what happens on stdout."""
import json
import sys
import tempfile
import threading
from pathlib import Path

from jester_desktop.peer import Peers


lock = threading.Lock()


def say(**doc):
    with lock:              # the link's threads talk too; two messages on one line would both be lost
        print(json.dumps(doc), flush=True)


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    p = Peers(port=int(sys.argv[2]) if len(sys.argv) > 2 else 0, folder=folder, name="Test PC")
    files = {}

    def message(who, msg):
        if msg["t"] == "file":
            files[msg["id"]] = b""
        elif msg["t"] == "file_end":
            say(event="file", size=len(files[msg["id"]]), sum=sum(files.pop(msg["id"])) % 65521, ok=msg["ok"])
        elif msg["t"] == "echo":
            p.send(who, {"t": "echoed", "text": msg["text"]}, keep_s=60)
        say(event="message", msg=msg)

    def chunk(who, file_id, data):
        files[file_id] += data

    p.on_message, p.on_chunk = message, chunk
    p.on_change = lambda: say(event="change", connected=p.connected(), phones=list(p.phones.values()))
    assert p.start(), p.error
    say(event="ready", port=p.port)
    for line in sys.stdin:
        cmd, _, rest = line.strip().partition(" ")
        if cmd == "pair":
            say(event="code", code=p.open_pairing())
        elif cmd == "hold_task_ack":
            original = p._new

            def delayed(who, conn, msg):
                if msg.get("t") == "task":
                    msg.pop("m", None)
                return original(who, conn, msg)

            p._new = delayed
            say(event="holding")
        elif cmd == "send":
            p.send(p.pick(), json.loads(rest), keep_s=60)
        elif cmd == "file":
            p.send_file(p.pick(), Path(rest))
        elif cmd == "away":
            p.away, p.away_at = bool(rest), rest
            p.renew()
        elif cmd == "drop":
            for c in list(p._live.values()):
                c.close()
        elif cmd == "forget":
            p.forget(p.pick())
        elif cmd == "quit":
            break
    p.stop()


main()
