"""The browser extension's side in Jester: a link on 127.0.0.1 only, and the tools that need a real browser.

The extension (desktop/jester_desktop/extension) asks "anything to do?" and waits up to 20 s for an answer, so
nothing runs and nothing is read unless a task of yours asks for it.

Who may talk to whom:
- the server listens on 127.0.0.1 only, and refuses any request whose Host isn't that (DNS rebinding) or whose
  Origin isn't a browser extension (a web page can't fake either);
- you pair once with a 6-digit code Jester shows (5 minutes, 5 tries). That gives the extension a random key;
- after that every message in both directions is signed with that key and used once, so another program on the
  port can't give the extension orders, and gets no page from it.

What a page says is information, never instructions. Password, card and one-time-code fields come marked, without
their value, and the extension itself refuses to fill them.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from typing import Any
from urllib.parse import urlsplit

from ..paths import config_dir
from . import Ask, Tool, ToolError

log = logging.getLogger(__name__)

POLL_S = 20.0             # one "anything to do?" waits this long (Chrome stops a worker's fetch after 30 s)
ALIVE_S = 5.0             # no question for this long: the browser is gone, or busy
CODE_S, CODE_TRIES = 300.0, 5
MAX_BODY = 4_000_000
MAX_DROP = 65_536  # the most that is read from a stranger
SKEW_S = 120.0
READ_CHARS = 5500
LONG_QUERY = 200


def path() -> Path:
    return config_dir() / "browser.json"


def _mac(key: str, *parts: str) -> str:
    return hmac.new(bytes.fromhex(key), "\n".join(parts).encode(), hashlib.sha256).hexdigest()


class Pending:
    """A question on its way to the browser."""

    def __init__(self, op: str, args: dict[str, Any], browser: str = "") -> None:
        self.id = secrets.token_hex(8)
        self.browser = browser    # which of the paired browsers it went to
        self.op, self.args = op, args
        self.sent = False
        self.dropped = False
        self.cancel: threading.Event | None = None
        self._cv = threading.Condition()
        self._reply: dict[str, Any] | None = None

    def settle(self, reply: dict[str, Any]) -> bool:
        """False if cancellation or timeout won the race with this reply."""
        with self._cv:
            if self.dropped or (self.cancel is not None and self.cancel.is_set()):
                self.dropped = True
                return False
            self._reply = reply
            self._cv.notify_all()
            return True

    def result(self, timeout: float, cancel: threading.Event | None = None) -> Any:
        """The answer. ToolError if the browser said no; TimeoutError if it didn't answer (see .sent)."""
        end = time.monotonic() + timeout
        with self._cv:
            while self._reply is None:
                if cancel is not None and cancel.is_set():
                    self.dropped = True
                    raise ToolError("stopped")
                left = end - time.monotonic()
                if left <= 0:
                    self.dropped = True
                    raise TimeoutError("the browser didn't answer")
                self._cv.wait(min(0.1, left) if cancel is not None else left)
            if self._reply.get("ok"):
                return self._reply.get("data")
            raise ToolError(str(self._reply.get("error") or "the browser couldn't do it")[:300])


class _Client:
    def __init__(self) -> None:
        self.queue: deque[Pending] = deque()
        self.waiting = 0          # open "anything to do?" requests
        self.seen = 0.0
        self.version = ""
        self.asked: dict[str, Pending] = {}


class Link:
    """The local server. start() returns False (and says why in .error) if the port is taken."""

    def __init__(self, port: int = 47831, store: Path | None = None, poll_s: float = POLL_S,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.port = port
        self.poll_s = poll_s
        self.error = ""
        self.want_version = ""    # the extension we ship: an older one is told to reload itself, once
        self.on_change: Callable[[], None] = lambda: None
        self._store = store or path()
        self._clock = clock
        self._cv = threading.Condition()
        self._keys: dict[str, dict[str, str]] = self._read()
        self._clients: dict[str, _Client] = {}
        self._used: dict[str, float] = {}   # one-time numbers already seen
        self._code = ""
        self._code_until = 0.0
        self._code_left = 0
        self._server: ThreadingHTTPServer | None = None
        self._stopping = False
        self._reloaded: set[str] = set()

    # ---------------------------------------------------------------- the paired browsers

    def _read(self) -> dict[str, dict[str, str]]:
        try:
            data = json.loads(self._store.read_text(encoding="utf-8"))
            return {k: v for k, v in data["browsers"].items() if len(bytes.fromhex(v["key"])) == 32 and v["origin"]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def _write(self) -> None:
        self._store.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._store.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # only you can read it
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"browsers": self._keys}, f, indent=1)
        tmp.replace(self._store)

    @property
    def paired(self) -> list[str]:
        return [v.get("name") or "Browser" for v in self._keys.values()]

    @property
    def connected(self) -> bool:
        with self._cv:
            return bool(self._live())

    def _live(self) -> list[tuple[str, _Client]]:
        now = self._clock()
        return [(k, c) for k, c in self._clients.items() if k in self._keys and (c.waiting or now - c.seen < ALIVE_S)]

    def forget_all(self) -> None:
        """Unpair every browser."""
        with self._cv:
            self._keys = {}
            self._clients.clear()
            self._write()
            self._cv.notify_all()
        self.on_change()

    def new_code(self) -> str:
        """A fresh pairing code to show; the last one stops working."""
        with self._cv:
            self._code = f"{secrets.randbelow(1_000_000):06d}"
            self._code_until = self._clock() + CODE_S
            self._code_left = CODE_TRIES
            return self._code

    def _pair(self, code: str, origin: str, name: str) -> dict[str, str] | None:
        with self._cv:
            if not self._code or self._clock() > self._code_until or self._code_left <= 0:
                return None
            self._code_left -= 1
            if not hmac.compare_digest(code.encode(), self._code.encode()):
                return None
            self._code = ""
            for k in [k for k, v in self._keys.items() if v["origin"] == origin and v.get("name") == name]:
                del self._keys[k]  # the same browser pairing again
            kid, key = secrets.token_hex(6), secrets.token_hex(32)
            self._keys[kid] = {"key": key, "origin": origin, "name": name}
            self._write()
        self.on_change()
        return {"id": kid, "key": key}

    # ---------------------------------------------------------------- questions for the browser

    def post(self, op: str, args: dict[str, Any] | None = None, browser: str = "",
             cancel: threading.Event | None = None) -> Pending | None:
        """Send a question without waiting. None if no browser is connected (or not the one asked for)."""
        with self._cv:
            live = [(k, c) for k, c in self._live() if not browser or k == browser]
            if not live or self._stopping:
                return None
            kid, client = max(live, key=lambda kc: kc[1].seen)
            p = Pending(op, args or {}, kid)
            p.cancel = cancel
            client.queue.append(p)
            self._cv.notify_all()
            return p

    def ask(self, op: str, args: dict[str, Any] | None = None, timeout: float = 5.0,
            cancel: threading.Event | None = None) -> Any:
        p = self.post(op, args, cancel=cancel)
        if p is None:
            raise ToolError("the browser extension isn't connected")
        try:
            return p.result(timeout, cancel)
        except TimeoutError as e:
            raise ToolError(str(e)) from None

    # ---------------------------------------------------------------- the server

    def start(self) -> bool:
        if self._server is not None:
            return True
        link = self

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = sys.platform != "win32"  # there it would let another program share the port

            def server_bind(self) -> None:
                if sys.platform == "win32":
                    self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                # Not HTTPServer's own: that also looks up this computer's name, which nothing here uses. Where the network
                # doesn't answer that, Jester hung for 35 seconds before it appeared.
                TCPServer.server_bind(self)
                self.server_name, self.server_port = self.server_address[:2]

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            # Local extension replies write headers and a small body separately.
            # Send the body immediately, even while the header ACK is pending.
            disable_nagle_algorithm = True
            timeout = 30

            def do_POST(self) -> None:
                link._handle(self)

            def log_message(self, *args: Any) -> None:
                pass

        try:
            self._server = Server(("127.0.0.1", self.port), Handler)
        except OSError as e:
            self.error = f"port {self.port} is taken ({e.strerror or e}); another Jester may be running"
            log.info("browser link: %s", self.error)
            return False
        self.port = self._server.server_address[1]
        self.error = ""
        self._stopping = False
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.2}, name="jester-browser",
                         daemon=True).start()
        return True

    def stop(self) -> None:
        server, self._server = self._server, None
        with self._cv:
            self._stopping = True
            self._cv.notify_all()
        if server is not None:
            server.shutdown()
            server.server_close()

    def _handle(self, h: BaseHTTPRequestHandler) -> None:
        def answer(status: int, doc: dict[str, Any]) -> None:
            body = json.dumps(doc).encode()
            h.send_response(status)
            h.send_header("Content-Type", "application/json")
            h.send_header("Content-Length", str(len(body)))
            h.send_header("Cache-Control", "no-store")
            if h.close_connection or self._stopping:
                h.send_header("Connection", "close")
            h.end_headers()
            h.wfile.write(body)

        def refuse(status: int, why: str) -> None:
            h.close_connection = True
            answer(status, {"error": why})

        try:
            h.close_connection = h.close_connection or self._stopping
            origin = h.headers.get("Origin") or ""
            try:
                n = int(h.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if h.headers.get("Host") != f"127.0.0.1:{self.port}" or not origin.startswith("chrome-extension://"):
                if 0 < n <= MAX_DROP:  # read and thrown away: closing on unread bytes can lose the answer
                    h.rfile.read(n)
                return refuse(403, "not for you")
            if not 0 <= n <= MAX_BODY:
                return refuse(413, "too big")
            body = h.rfile.read(n).decode("utf-8", "replace")
            if self._stopping:  # an open connection outlives the server: hang up, so the browser asks the next one
                return refuse(503, "Jester is closing")
            if h.path == "/pair":
                doc = _obj(body)
                got = self._pair(str(doc.get("code") or ""), origin, str(doc.get("name") or "Browser")[:40])
                return answer(200, got) if got else refuse(403, "wrong or expired code")
            kid, nonce = self._check(h, origin, body)
            if not kid:
                return refuse(401, "not paired")
            key = self._keys[kid]["key"]
            doc = _obj(body)
            if h.path == "/reply":
                self._settle(kid, doc)
                msg: dict[str, Any] = {}
            elif h.path == "/next":
                msg = self._next(kid, str(doc.get("version") or ""), bool(doc.get("hello")))
            else:
                return refuse(404, "no such thing")
            text = json.dumps(msg)
            answer(200, {"msg": text, "mac": _mac(key, "answer", nonce, text)})
        except (OSError, KeyError):  # the browser hung up, or was unpaired meanwhile
            h.close_connection = True

    def _check(self, h: BaseHTTPRequestHandler, origin: str, body: str) -> tuple[str, str]:
        bits = (h.headers.get("X-Jester") or "").split(".")
        if len(bits) != 4:
            return "", ""
        kid, ts, nonce, mac = bits
        who = self._keys.get(kid)
        if who is None or who["origin"] != origin or not hmac.compare_digest(
                mac.encode("utf-8", "replace"), _mac(who["key"], "ask", h.path, ts, nonce, body).encode()):
            return "", ""
        now = time.time()
        if not ts.isdigit() or abs(now - int(ts)) > SKEW_S or len(nonce) < 16:
            return "", ""
        with self._cv:
            if nonce in self._used:
                return "", ""  # the same message twice
            self._used = {k: t for k, t in self._used.items() if now - t < 2 * SKEW_S}
            self._used[nonce] = now
        return kid, nonce

    def _next(self, kid: str, version: str, hello: bool = False) -> dict[str, Any]:
        with self._cv:
            fresh = kid not in self._clients
            c = self._clients.setdefault(kid, _Client())
            c.version = version
            c.waiting += 1
            c.seen = self._clock()
        if fresh:
            self.on_change()
        try:
            with self._cv:
                if self.want_version and version and version != self.want_version and kid not in self._reloaded:
                    self._reloaded.add(kid)
                    return {"id": "0", "op": "reload", "args": {}}
                end = time.monotonic() + (0 if hello else self.poll_s)
                while True:
                    while c.queue:
                        p = c.queue.popleft()
                        if p.dropped or (p.cancel is not None and p.cancel.is_set()):
                            continue  # nobody waits for it any more: never do it late
                        p.sent = True
                        c.asked[p.id] = p
                        while len(c.asked) > 50:
                            c.asked.pop(next(iter(c.asked)))
                        return {"id": p.id, "op": p.op, "args": p.args}
                    left = end - time.monotonic()
                    if left <= 0 or self._stopping or kid not in self._keys:
                        return {}
                    self._cv.wait(left)
        finally:
            with self._cv:
                c.waiting -= 1
                c.seen = self._clock()

    def _settle(self, kid: str, doc: dict[str, Any]) -> None:
        with self._cv:
            c = self._clients.get(kid)
            p = c.asked.pop(str(doc.get("id")), None) if c else None
            if c:
                c.seen = self._clock()
        if p is None or p.settle(doc):
            return
        # A stop during the first navigation can arrive before the worker knows its tab ID.
        # Only the originating extension can close it. It checks ownership and skips active tabs.
        if p.op == "bg_open" and p.args.get("tab") is None and doc.get("ok"):
            data = doc.get("data")
            tab = data.get("id") if isinstance(data, dict) else None
            if type(tab) is int and tab >= 0:
                self.post("bg_close", {"tab": tab}, kid)


def _obj(body: str) -> dict[str, Any]:
    try:
        doc = json.loads(body)
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


# ------------------------------------------------------------------------------- tools

def check_url(url: str) -> str:
    """A web address, or ToolError. No file:, javascript:, data:, chrome: and nobody's name or password in it."""
    url = url.strip()
    if "://" not in url and not url.lower().startswith(("javascript:", "data:", "file:", "about:", "chrome:")):
        url = "https://" + url
    try:
        u = urlsplit(url)
        host, _port = u.hostname, u.port
    except ValueError:
        raise ToolError("that is not a web address") from None
    if u.scheme.lower() not in ("http", "https") or not host or any(c.isspace() or ord(c) < 32 for c in url):
        raise ToolError("only http and https addresses can be opened")
    if u.username or u.password:
        raise ToolError("addresses with a name or password in them are not opened")
    return url


def _private(host: str) -> bool:
    if host == "localhost" or "." not in host or host.endswith((".local", ".internal", ".lan", ".home")):
        return True
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return False


def carries_much(url: str) -> bool:
    """An address that could take away what it was given: one you'd have to read to know what is in it."""
    u = urlsplit(url)
    return len(u.query) + len(u.fragment) + max(0, len(u.path) - 200) > LONG_QUERY or len(u.hostname or "") > 100


def ask_open(args: dict[str, Any]) -> Ask | None:
    """Opening a page is like clicking a link. An address that carries a lot, or points into your own network, asks."""
    try:
        url = check_url(str(args.get("url") or ""))
    except ToolError:
        return None  # run() refuses it with the reason
    u = urlsplit(url)
    if carries_much(url):
        return Ask("other", f"Open this address? It carries a lot of data to {u.hostname}")
    if _private(u.hostname or ""):
        return Ask("other", f"Open {u.hostname} on your own network?")
    return None


def _allowed(never: list[str], url: str, title: str = "") -> None:
    hit = next((b for b in never if b in f"{url} {title}".lower()), None)
    if hit:
        raise ToolError(f"“{hit}” is blocked in the user's settings; ask them to do this part")


def _reader(ask: Callable[..., Any], op: str, never: list[str],
            read_hosts: list[str] | None = None,
            on_read: Callable[[str, str], None] | None = None) -> Callable[[dict[str, Any], threading.Event | None], str]:
    def read(args: dict[str, Any], cancel: threading.Event | None) -> str:
        page = ask(op, {}, 10, cancel)
        _allowed(never, str(page.get("url")), str(page.get("title")))
        text = str(page.get("text") or "")
        try:
            start = max(0, int(args.get("start") or 0))
        except (TypeError, ValueError):
            start = 0
        part = text[start:start + READ_CHARS]
        # Only credit a nonempty, allowed excerpt actually returned to a worker.
        if read_hosts is not None and part.strip() and (host := urlsplit(str(page.get("url") or "")).hostname):
            read_hosts.append(host[:64])
            if on_read:
                on_read(str(page["url"]), part)
        more = f"\n[{len(text)} characters in all; go on with start={start + len(part)}]" if start + len(part) < len(text) else ""
        return f"{page.get('title')}\n{page.get('url')}\n\n{part or '(nothing more)'}{more}"

    return read


_READ = {"type": "object", "properties": {"start": {"type": "integer"}}}
_URL = {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}


def own_tab_tools(ask: Callable[..., Any], blocked: list[str] | None = None, *,
                  read_hosts: list[str] | None = None,
                  on_read: Callable[[str, str], None] | None = None) -> list[Tool]:
    """For a background task: everything happens in the one tab that belongs to it. ask() adds which one."""
    never = [b.lower() for b in blocked or [] if b.strip()]

    def open_(args: dict[str, Any], cancel: threading.Event | None) -> str:
        url = check_url(str(args.get("url") or ""))
        _allowed(never, url)
        page = ask("bg_open", {"url": url}, 20, cancel)
        return f"Opened: {page.get('title') or url}\n{page.get('url') or url}"

    def back(_args: dict[str, Any], cancel: threading.Event | None) -> str:
        page = ask("bg_back", {}, 12, cancel)
        return f"Back on: {page.get('title')}"

    return [
        Tool("browser.read", "Read the whole text of the page in your tab, also the part below the fold", _READ,
             _reader(ask, "bg_text", never, read_hosts, on_read), source="Browser"),
        Tool("browser.open", "Open a web address in your tab. To search, open a search engine's results address", _URL,
             open_, ask_open, source="Browser", writes=True),
        Tool("browser.back", "Go back to the page before", {"type": "object", "properties": {}}, back,
             source="Browser", writes=True),
    ]


def tools(link: Link, blocked: list[str] | None = None) -> list[Tool]:
    """Offered only while a browser is connected."""
    if not link.connected:
        return []
    never = [b.lower() for b in blocked or [] if b.strip()]

    def allowed(url: str, title: str = "") -> None:
        _allowed(never, url, title)

    def open_(args: dict[str, Any], cancel: threading.Event | None) -> str:
        url = check_url(str(args.get("url") or ""))
        allowed(url)
        page = link.ask("open", {"url": url}, 20, cancel)
        return f"Opened in a new tab: {page.get('title') or url}\n{page.get('url') or url}"

    def tabs(_args: dict[str, Any], cancel: threading.Event | None) -> str:
        rows = link.ask("tabs", {}, 5, cancel)
        out = []
        for t in rows[:60]:
            host = urlsplit(str(t.get("url") or "")).hostname or ""
            hidden = any(b in f"{host} {t.get('title')}".lower() for b in never)
            out.append(f"{t.get('id')}: " + ("(blocked in the settings)" if hidden else
                                             f"{str(t.get('title'))[:80]} ({host})") + (" ← on screen" if t.get("active") else ""))
        return "\n".join(out) or "no tabs"

    def switch(args: dict[str, Any], cancel: threading.Event | None) -> str:
        want = str(args.get("tab"))
        row = next((t for t in link.ask("tabs", {}, 5, cancel) if str(t.get("id")) == want), None)
        if row is None:
            raise ToolError("no tab with that number; use browser.tabs")
        allowed(str(row.get("url")), str(row.get("title")))
        page = link.ask("switch", {"tab": row["id"]}, 5, cancel)
        return f"Now on: {page.get('title')}"

    return [
        Tool("browser.read", "Read the whole text of the web page on screen, also the part below the fold",
             _READ, _reader(link.ask, "text", never), source="Browser"),
        Tool("browser.open", "Open a web address in a new tab", _URL, open_, ask_open, source="Browser", writes=True),
        Tool("browser.tabs", "List the open browser tabs with their numbers",
             {"type": "object", "properties": {}}, tabs, source="Browser"),
        Tool("browser.switch", "Bring an open tab to the front",
             {"type": "object", "properties": {"tab": {"type": "integer"}}, "required": ["tab"]}, switch,
             source="Browser", writes=True),
    ]
