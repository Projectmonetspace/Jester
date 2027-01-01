"""The computer's end of the link to your phones (rules and phrases: jester_core/devices.py, spec/devices.json).

The phone connects to the computer, straight over your own network or VPN; no server is involved, and nothing listens
until you connect a phone. TLS 1.3 with this computer's own certificate, which the phone remembers from pairing.

Messages are small JSON objects with a type "t". One that must arrive carries an id "m": it is kept until the other
side has confirmed it and sent again after a reconnect, and the receiver takes each id once. Files travel in chunks
between the messages, so a big one never holds up a Stop.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import secrets
import select
import socket
import ssl
import sys
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO

from jester_core import devices
from jester_core.devices import BadFrame, Frames, clean_name, proof, rules, same
from jester_core.paths import config_dir

log = logging.getLogger(__name__)
HELLO_S = 12.0            # a connection that hasn't said who it is by then is closed
MAX_STRANGERS = 8         # such connections at once
FAR_TRIES, FAR_S = 5, 900.0   # so many wrong tries from one address on the internet, and it isn't answered for so long
SEEN = 400                # message ids remembered, to take each only once


# ------------------------------------------------------------------------------ this computer's certificate

def certificate(path: Path) -> str:
    """Make it once; returns its fingerprint. The file holds the private key: only you can read it."""
    if not path.exists():
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Jester")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=2))
                .not_valid_after(now + timedelta(days=365 * 30)).sign(key, hashes.SHA256()))
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM)
        _private(path, pem)
    text = path.read_text(encoding="ascii")
    return devices.fingerprint(ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERTIFICATE"):]))


def _private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    tmp.replace(path)


_named: list[str] = []                             # what the lookup of this computer's own name last found
_naming = threading.Lock()


def _look_up_own_name() -> None:
    global _named
    try:
        _named = [str(i[4][0]) for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        _named = []
    finally:
        _naming.release()


def addresses() -> list[str]:
    """This computer's addresses on your network, the likeliest first. A window asks for them again and again, and some Macs take many
    seconds to look up their own name, so that part gets a moment and then goes on beside you: the next call has it."""
    out: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))        # nothing is sent: it only asks which way out it would take
            out.append(s.getsockname()[0])
    except OSError:
        pass
    if _naming.acquire(blocking=False):
        asking = threading.Thread(target=_look_up_own_name, name="jester-own-name", daemon=True)
        asking.start()
        asking.join(0.3)
    out += _named
    return [a for a in dict.fromkeys(out) if not a.startswith("127.")]


_VPN = ipaddress.ip_network("100.64.0.0/10")       # Tailscale and similar private networks give addresses from here


def vpn_address() -> str:
    """This computer's Tailscale address, "" without one. It is asked for while a phone waits, so nothing here may take long: a
    lookup of the computer's own name takes some Macs many seconds."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("100.100.100.100", 9))      # nothing is sent: it only asks which way out it would take
            here = str(s.getsockname()[0])
    except OSError:
        return ""
    return here if ipaddress.ip_address(here) in _VPN else ""


def away_addresses(typed: str, port: int) -> list[str]:
    """Where your phone finds this computer when it isn't at home: ["host:port"]. What you typed, else the VPN's address."""
    out = []
    for word in re.split(r"[\s,;]+", typed.strip()):
        m = re.fullmatch(r"([A-Za-z0-9](?:[A-Za-z0-9.\-]{0,250}[A-Za-z0-9])?)(?::(\d{1,5}))?", word)
        if m and 0 < int(m[2] or port) < 65536:
            out.append(f"{m[1]}:{m[2] or port}")
    if not out and not typed.strip() and (vpn := vpn_address()):
        out = [f"{vpn}:{port}"]
    return out[:4]


def _far(addr: str) -> bool:
    """From the internet itself, not from your own network or VPN."""
    try:
        return ipaddress.ip_address(addr).is_global
    except ValueError:
        return True


def computer_name() -> str:
    return clean_name(socket.gethostname().split(".")[0], "Computer")


# ------------------------------------------------------------------------------ one open connection

class Outgoing:
    """A file on its way out, read piece by piece."""

    def __init__(self, file_id: str, path: Path, size: int) -> None:
        self.id, self.path, self.size = file_id, path, size
        self.sent = 0
        self.f: BinaryIO | None = None

    def read(self) -> bytes:
        if self.f is None:
            self.f = self.path.open("rb")
        data = self.f.read(min(rules()["chunk"], self.size - self.sent))
        self.sent += len(data)
        return data

    def close(self) -> None:
        if self.f is not None:
            self.f.close()


class Conn:
    """One thread does all reading and writing: a TLS connection must not be used by two at once."""

    def __init__(self, sock: ssl.SSLSocket) -> None:
        self.sock = sock
        self.frames = Frames()
        self.out: deque[bytes] = deque()
        self.files: deque[Outgoing] = deque()
        self.closing = False
        self.heard = time.monotonic()
        self._now = b""
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._wake_w.setblocking(False)

    def put(self, msg: dict[str, Any]) -> None:
        self.out.append(devices.frame(msg))
        self.wake()

    def wake(self) -> None:
        try:
            self._wake_w.send(b"x")
        except OSError:
            pass                                  # it is awake already, or gone

    def close(self) -> None:
        """Send what is waiting (briefly), then hang up."""
        self.closing = True
        self.wake()

    def _next(self) -> bytes:
        if not self._now:
            if self.out:
                self._now = self.out.popleft()
            elif self.files and not self.closing:
                f = self.files[0]
                try:
                    data = f.read()
                except OSError as e:
                    data = b""
                    log.info("couldn't read %s: %s", f.path.name, e.strerror)
                if data:
                    self._now = devices.chunk(f.id, data)
                if not data or f.sent >= f.size:
                    f.close()
                    self.files.popleft()
                    self._now += devices.frame({"t": "file_end", "id": f.id, "ok": f.sent == f.size})
        return self._now

    def turn(self, wait: float) -> list[Any]:
        """Send what can be sent and return what came in. OSError or BadFrame: the connection is over."""
        sending = bool(self._next())
        if self.sock.pending():
            wait = 0.0
        r, w, _ = select.select([self.sock, self._wake_r], [self.sock] if sending else [], [], wait)
        if self._wake_r in r:
            try:
                self._wake_r.recv(4096)
            except OSError:
                pass
        for _ in range(16):
            if not w or not self._next():
                break
            try:
                self._now = self._now[self.sock.send(self._now):]
            except (ssl.SSLWantWriteError, ssl.SSLWantReadError):
                break
        got: list[Any] = []
        if self.sock in r or self.sock.pending():
            try:
                data = self.sock.recv(65536)
                if not data:
                    raise ConnectionError("closed")
                self.heard = time.monotonic()
                got = self.frames.feed(data)
            except (ssl.SSLWantReadError, ssl.SSLWantWriteError):
                pass
        return got

    def idle(self) -> bool:
        return not self._now and not self.out

    def end(self) -> None:
        for f in self.files:
            f.close()
        for s in (self.sock, self._wake_r, self._wake_w):
            try:
                s.close()
            except OSError:
                pass


# ------------------------------------------------------------------------------ all your phones

class Peers:
    """The link. on_message(phone, message) and on_chunk are called from the connection's thread; keep them short."""

    def __init__(self, port: int | None = None, folder: Path | None = None, name: str = "",
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.port = rules()["port"] if port is None else port
        self.name = name or computer_name()
        self.error = ""
        self.on_message: Callable[[str, dict[str, Any]], None] = lambda who, msg: None
        self.on_chunk: Callable[[str, str, bytes], None] = lambda who, file_id, data: None
        self.on_connect: Callable[[str], None] = lambda who: None
        self.on_change: Callable[[], None] = lambda: None
        self._dir = folder or config_dir()
        self._clock = clock
        self._lock = threading.RLock()
        self._phones: dict[str, dict[str, Any]] = self._read()
        self._live: dict[str, Conn] = {}
        self._times: dict[str, int] = {}
        self._kept: dict[str, OrderedDict[str, tuple[float, dict[str, Any]]]] = {}
        self._seen: dict[str, OrderedDict[str, None]] = {}
        self._listener: socket.socket | None = None
        self._finder: socket.socket | None = None
        self._ctx: ssl.SSLContext | None = None
        self._print = ""
        self._strangers = 0
        self._code = self._salt = self._key = ""
        self._until = 0.0
        self._tries = 0
        self.reached = False                                 # has anything come in since the code is shown?
        self.away = False                                    # your phone may connect from outside your network (devices.away)
        self.away_at = ""                                    # where it finds this computer then; "" = the VPN's address
        self._wrong: dict[str, list[float]] = {}             # failed tries from the internet, by address

    # ---------------------------------------------------------------- the paired phones

    @property
    def _store(self) -> Path:
        return self._dir / "devices.json"

    def _read(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._store.read_text(encoding="utf-8"))
            return {str(k): dict(v) for k, v in data["phones"].items() if len(bytes.fromhex(v["key"])) == 32}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def _write(self) -> None:
        _private(self._store, json.dumps({"phones": self._phones}, ensure_ascii=False, indent=1).encode())

    @property
    def phones(self) -> dict[str, str]:
        """id -> name, the ones used last first."""
        with self._lock:
            return {k: str(v.get("name") or "Phone")
                    for k, v in sorted(self._phones.items(), key=lambda kv: -float(kv[1].get("seen") or 0))}

    def times(self, who: str) -> int:
        """Which connection of this phone it is. What it agreed to counts for that one only."""
        with self._lock:
            return self._times.get(who, 0) if who in self._live else -1

    def connected(self, who: str = "") -> bool:
        with self._lock:
            return who in self._live if who else bool(self._live)

    def pick(self, name: str = "") -> str:
        """The phone you mean: by name, else a connected one, else the one used last. "" = none."""
        phones = self.phones
        if name:
            return next((k for k, n in phones.items() if n.lower() == name.lower()), "")
        return next((k for k in phones if self.connected(k)), next(iter(phones), ""))

    def forget(self, who: str) -> None:
        with self._lock:
            conn = self._live.pop(who, None)
            if self._phones.pop(who, None) is not None:
                self._write()
            self._kept.pop(who, None)
        if conn is not None:
            conn.put({"t": "bye"})
            conn.close()
        self.on_change()
        if not self._phones and not self.pairing:
            self.stop()

    # ---------------------------------------------------------------- pairing

    def open_pairing(self) -> str:
        """Start listening if need be, and return the code to show. "" (and .error) if it can't."""
        if not self.start():
            return ""
        with self._lock:
            self._code, self._salt = devices.new_code(), secrets.token_hex(16)
            self._key = devices.code_key(self._code, self._salt)
            self._until, self._tries = self._clock() + rules()["code_valid_s"], rules()["code_tries"]
            self.reached = False
            return self._code

    def close_pairing(self) -> None:
        with self._lock:
            self._code = self._key = ""
        if not self._phones:
            self.stop()

    @property
    def pairing(self) -> float:
        """Seconds the code is still good for (0 = no code)."""
        with self._lock:
            return max(0.0, self._until - self._clock()) if self._code and self._tries > 0 else 0.0

    def _pair(self, conn: Conn, msg: dict[str, Any], ask: Callable[[], dict[str, Any]]) -> str:
        """The phone wants to pair. Returns its new id, or "" if it couldn't prove that it knows the code."""
        nonce, ns = str(msg.get("nonce") or "")[:128], secrets.token_hex(16)
        with self._lock:
            if self.pairing <= 0 or len(nonce) < 32:
                conn.put({"t": "no", "why": "closed"})
                return ""
            salt, key = self._salt, self._key
        name = clean_name(msg.get("name"), "Phone")
        conn.put({"t": "pair", "salt": salt, "nonce": ns, "name": self.name})
        got = ask()
        with self._lock:
            if self.pairing <= 0 or key != self._key:
                conn.put({"t": "no", "why": "closed"})
                return ""
            self._tries -= 1
            if not same(got.get("proof"), proof(key, "phone", self._print, nonce, ns)):
                conn.put({"t": "no", "why": "code" if self._tries else "closed"})
                return ""
            self._code = self._key = ""        # used
            who, token = secrets.token_hex(8), secrets.token_urlsafe(32)
            was = str(got.get("was") or "")
            if self._phones.pop(was, None) is not None:      # the same phone again
                self._kept.pop(was, None)
                if (old := self._live.pop(was, None)) is not None:
                    old.close()
            self._phones[who] = {"name": name, "key": devices.token_key(token), "seen": time.time()}
            self._write()
        conn.put({"t": "paired", "id": who, "token": token,
                  "proof": proof(key, "computer", self._print, nonce, ns, who, token)})
        return who

    # ---------------------------------------------------------------- sending

    def send(self, who: str, msg: dict[str, Any], keep_s: float = 0.0) -> bool:
        """Send now, and if it matters keep it for up to keep_s until it has arrived. True if it is on its way now."""
        with self._lock:
            if who not in self._phones:
                return False
            if keep_s > 0:
                msg = {**msg, "m": secrets.token_hex(8)}
                self._kept.setdefault(who, OrderedDict())[msg["m"]] = (self._clock() + keep_s, msg)
            conn = self._live.get(who)
            if conn is not None:
                conn.put(msg)
            return conn is not None

    def drop_kept(self, who: str, wanted: Callable[[dict[str, Any]], bool]) -> int:
        """Prevent replay. Pending acknowledgements do not prove non-delivery."""
        with self._lock:
            kept = self._kept.get(who) or {}
            gone = [m for m, (_, msg) in kept.items() if wanted(msg)]
            for m in gone:
                del kept[m]
            return len(gone)

    def send_file(self, who: str, path: Path) -> str:
        """Its id, or "" if the phone isn't connected."""
        size = path.stat().st_size
        with self._lock:
            conn = self._live.get(who)
            if conn is None:
                return ""
            f = Outgoing(secrets.token_hex(8), path, size)
            conn.put({"t": "file", "id": f.id, "name": path.name, "size": size})
            conn.files.append(f)
            conn.wake()
            return f.id

    # ---------------------------------------------------------------- the server

    @property
    def listening(self) -> bool:
        return self._listener is not None

    def start(self) -> bool:
        with self._lock:
            if self._listener is not None:
                return True
            try:
                pem = self._dir / "device.pem"
                self._print = certificate(pem)
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_3
                ctx.num_tickets = 0
                ctx.load_cert_chain(pem)
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    if sys.platform == "win32":
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    else:
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    s.bind(("0.0.0.0", self.port))
                    s.listen(16)
                except OSError:
                    s.close()
                    raise
            except (OSError, ssl.SSLError, ValueError, ImportError) as e:
                self.error = (f"port {self.port} is taken; another Jester may be running" if isinstance(e, OSError) and e.errno in (48, 98, 10048, 10013)
                              else f"{e}")
                log.warning("devices: %s", self.error)
                return False
            self.error, self._ctx, self._listener = "", ctx, s
            self.port = s.getsockname()[1]
            threading.Thread(target=self._accept, args=(s, ctx), name="jester-devices", daemon=True).start()
            try:                                  # so that a phone finds this computer without typing its address
                u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                u.bind(("0.0.0.0", self.port))
                self._finder = u
                threading.Thread(target=self._answer_finders, args=(u,), name="jester-find", daemon=True).start()
            except OSError as e:
                log.info("can't be found automatically: %s", e)
            return True

    def stop(self) -> None:
        with self._lock:
            s, self._listener = self._listener, None
            u, self._finder = self._finder, None
            live, self._live = list(self._live.values()), {}
        for sock in (s, u):
            if sock is not None:
                try:
                    if sock is s:
                        sock.shutdown(socket.SHUT_RDWR)   # wakes accept() on Linux
                except OSError:
                    pass
                sock.close()
        for c in live:
            c.close()

    def _accept(self, listener: socket.socket, ctx: ssl.SSLContext) -> None:
        while self._listener is listener:
            try:
                sock, addr = listener.accept()
            except OSError:
                if self._listener is listener:
                    time.sleep(0.2)
                continue
            self.reached = True
            if not self._welcome_from(addr[0]):
                sock.close()
                continue
            with self._lock:
                if self._strangers >= MAX_STRANGERS:
                    sock.close()
                    continue
                self._strangers += 1
            threading.Thread(target=self._talk, args=(sock, ctx, addr[0]), name="jester-device", daemon=True).start()

    def _welcome_from(self, addr: str) -> bool:
        if not _far(addr):
            return True
        with self._lock:
            now = self._clock()
            self._wrong = {a: recent for a, ts in self._wrong.items() if (recent := [t for t in ts if now - t < FAR_S])}
            return self.away and len(self._wrong.get(addr, ())) < FAR_TRIES

    def renew(self) -> None:
        """What a phone is told when it connects has changed: let it connect again."""
        with self._lock:
            live = list(self._live.values())
        for c in live:
            c.close()

    def _record_rejection(self, addr: str) -> None:
        """Called under the peer lock, once per rejected remote connection."""
        if addr and _far(addr) and (addr in self._wrong or len(self._wrong) < 5000):
            self._wrong.setdefault(addr, []).append(self._clock())

    def _talk(self, raw: socket.socket, ctx: ssl.SSLContext, addr: str = "") -> None:
        conn, who, counted = None, "", True
        try:
            raw.settimeout(HELLO_S)
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            tls = ctx.wrap_socket(raw, server_side=True)
            tls.setblocking(False)
            conn = Conn(tls)
            who, early = self._hello(conn, _far(addr) if addr else False)
            with self._lock:
                if not who:
                    # Account for the rejection before another connection can take this slot.
                    self._record_rejection(addr)
                self._strangers -= 1
                counted = False
            if who:
                self._serve(who, conn, early)
            else:
                self._flush(conn)
        except (OSError, BadFrame, ValueError) as e:
            log.info("a device's connection ended: %s", e)
        finally:
            with self._lock:
                if counted and not who:
                    self._record_rejection(addr)
                self._strangers -= counted
                mine = bool(who) and self._live.get(who) is conn
                if mine:
                    del self._live[who]
            if conn is not None:
                conn.end()
            raw.close()
            if mine:
                self.on_change()

    @staticmethod
    def _flush(conn: Conn, limit: float = 2.0) -> None:
        end = time.monotonic() + limit
        while not conn.idle() and time.monotonic() < end:
            conn.turn(0.2)

    def _hello(self, conn: Conn, far: bool = False) -> tuple[str, list[Any]]:
        """Who is it? Its id ("" = a stranger) and anything it said after that."""
        end, box = time.monotonic() + HELLO_S, deque[Any]()

        def ask() -> dict[str, Any]:
            while not box:
                if time.monotonic() > end:
                    raise ConnectionError("said nothing")
                box.extend(conn.turn(0.5))
            return box.popleft()

        first = ask()
        if first["t"] == "pair" and far:            # a new phone is connected at home or in your VPN, never from the internet
            conn.put({"t": "no", "why": "far"})
            return "", []
        if first["t"] == "pair":
            who = self._pair(conn, first, ask)
        else:
            who = str(first.get("id") or "")
            with self._lock:
                known = self._phones.get(who)
                ok = known is not None and first["t"] == "hello" and same(
                    devices.token_key(str(first.get("token") or "")), str(known["key"]))
                if ok and known is not None:
                    known["seen"] = time.time()
                    known["name"] = clean_name(first.get("name"), str(known.get("name") or "Phone"))
                    self._write()
            if not ok:
                conn.put({"t": "no", "why": "unknown"})
                return "", []
        if who:
            conn.put({"t": "welcome", "v": rules()["version"], "name": self.name,
                      "away": away_addresses(self.away_at, self.port) if self.away else []})
            conn.frames.trusted = True
        return who, list(box)

    def _serve(self, who: str, conn: Conn, early: list[Any]) -> None:
        with self._lock:
            old = self._live.get(who)
            self._live[who] = conn
            self._times[who] = self._times.get(who, 0) + 1
            now = self._clock()
            for m, (until, msg) in list((self._kept.get(who) or {}).items()):
                if until < now:
                    del self._kept[who][m]
                else:
                    conn.put(msg)
        if old is not None:
            old.close()
        self.on_change()
        self.on_connect(who)
        quiet = float(rules()["ping_s"])
        got: list[Any] = early
        while True:
            for item in got:
                if isinstance(item, tuple):
                    self.on_chunk(who, *item)
                    continue
                t = item["t"]
                if t == "ping":
                    quiet = min(3600.0, max(5.0, float(item.get("next") or quiet)))   # when it will be heard from again
                    conn.put({"t": "pong"})
                elif t == "ack":
                    with self._lock:
                        (self._kept.get(who) or {}).pop(str(item.get("m")), None)
                elif t == "bye":
                    self.forget(who)
                    return
                elif self._new(who, conn, item):
                    try:
                        self.on_message(who, item)
                    except Exception:
                        log.exception("a message from a phone: %s", t)
            if conn.closing and conn.idle():
                return
            if time.monotonic() - conn.heard > quiet * 2 + 15:
                raise ConnectionError("nothing heard")
            got = conn.turn(0.5 if conn.closing else 5.0)

    def _new(self, who: str, conn: Conn, msg: dict[str, Any]) -> bool:
        m = msg.pop("m", None)
        if m is None:
            return True
        conn.put({"t": "ack", "m": m})
        with self._lock:
            seen = self._seen.setdefault(who, OrderedDict())
            if str(m) in seen:
                return False
            seen[str(m)] = None
            while len(seen) > SEEN:
                seen.popitem(last=False)
            return True

    # ---------------------------------------------------------------- being found

    def _answer_finders(self, u: socket.socket) -> None:
        """A phone asks the whole network "where is my computer?". Only a phone of yours, or one while you are pairing,
        gets an answer; nobody else learns that Jester is here."""
        while self._finder is u:
            try:
                data, addr = u.recvfrom(1024)
            except OSError:
                if self._finder is u:
                    time.sleep(0.05)              # Windows reports an unreachable earlier answer here
                continue
            answer = self.found(data)
            if answer:
                self.reached = True
                try:
                    u.sendto(answer, addr)
                except OSError:
                    pass

    def found(self, data: bytes) -> bytes:
        try:
            q = json.loads(data)
            nonce = q["jester"]
            if not isinstance(nonce, str) or not 16 <= len(nonce) <= 64 or "\n" in nonce:
                return b""
        except (ValueError, KeyError, TypeError):
            return b""
        if q.get("pair"):
            return json.dumps({"jester": nonce, "name": self.name, "port": self.port}).encode() if self.pairing else b""
        with self._lock:
            keys = [str(v["key"]) for v in self._phones.values()]
        for key in keys:
            if same(q.get("mac"), proof(key, "find", nonce)):
                return json.dumps({"jester": nonce, "port": self.port,
                                   "mac": proof(key, "here", nonce, str(self.port))}).encode()
        return b""

