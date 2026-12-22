"""A phone for the tests: speaks the link's language over a real TLS connection."""
import queue
import socket
import ssl
import threading
import time

from jester_core import devices


class Phone:
    def __init__(self, port, name="Pixel 8"):
        self.port, self.name = port, name
        self.id = self.token = self.print = ""
        self.sock = None
        self.inbox = queue.Queue()
        self.files = {}

    def open(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        raw = socket.create_connection(("127.0.0.1", self.port), 5)
        s = ctx.wrap_socket(raw)
        s.settimeout(10)
        self.frames = devices.Frames()
        self.frames.trusted = True
        self.early = []
        return s, devices.fingerprint(s.getpeercert(True))

    def ask(self, s, msg=None):
        if msg is not None:
            s.sendall(devices.frame(msg))
        while not self.early:
            data = s.recv(65536)
            if not data:
                raise ConnectionError("closed")
            self.early += self.frames.feed(data)
        return self.early.pop(0)

    def pair(self, code, seen=None):
        """seen: the certificate this phone was shown, if somebody in the middle showed another one."""
        s, print_ = self.open()
        with s:
            nonce = "ab" * 16
            a = self.ask(s, {"t": "pair", "name": self.name, "nonce": nonce})
            if a["t"] != "pair":
                return a["why"]
            key = devices.code_key(code, a["salt"])
            b = self.ask(s, {"t": "prove", "proof": devices.proof(key, "phone", seen or print_, nonce, a["nonce"]), "was": self.id})
            if b["t"] != "paired":
                return b["why"]
            assert b["proof"] == devices.proof(key, "computer", print_, nonce, a["nonce"], b["id"], b["token"])
            self.id, self.token, self.print = b["id"], b["token"], print_
            return ""

    def connect(self):
        s, print_ = self.open()
        assert print_ == self.print
        got = self.ask(s, {"t": "hello", "id": self.id, "token": self.token, "name": self.name})
        if got["t"] != "welcome":
            s.close()
            return got.get("why")
        self.sock = s
        threading.Thread(target=self._read, args=(s, self.early), daemon=True).start()
        return ""

    def _read(self, s, early):
        s.settimeout(0.2)
        try:
            while True:
                for m in early:
                    if isinstance(m, tuple):
                        self.files[m[0]] = self.files.get(m[0], b"") + m[1]
                        continue
                    if "m" in m:
                        self.say({"t": "ack", "m": m["m"]})
                    if m["t"] not in ("pong", "ack"):
                        self.inbox.put(m)
                try:
                    data = s.recv(65536)
                except TimeoutError:
                    early = []
                    continue
                if not data:
                    break
                early = self.frames.feed(data)
        except (OSError, ValueError):
            pass
        self.inbox.put({"t": "closed"})

    def say(self, msg):
        self.sock.sendall(devices.frame(msg))

    def get(self, kind, timeout=8, where=lambda m: True):
        """The next message of this kind (others are skipped)."""
        end = time.monotonic() + timeout
        while True:
            try:
                m = self.inbox.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                raise AssertionError(f"no {kind}") from None
            if m["t"] == kind and where(m):
                return m

    def quiet(self, kind, for_s=0.5):
        time.sleep(for_s)
        return not any(m["t"] == kind for m in list(self.inbox.queue))

    def close(self):
        if self.sock is not None:
            self.sock.close()
