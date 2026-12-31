"""The local link to the browser extension, with a stand-in extension. The real one: desktop/tests/test_extension.py."""
import hashlib
import hmac
import json
import secrets
import socket
import sys
import threading
import time

import httpx
import pytest

from jester_core.tools import ToolError
from jester_core.tools import browser as br
from jester_core.tools.browser import Link

ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"


@pytest.fixture
def link(tmp_path):
    s = Link(0, store=tmp_path / "browser.json", poll_s=0.5)
    assert s.start()
    yield s
    s.stop()


class Ext:
    """Speaks the extension's side of the protocol."""

    def __init__(self, link, code=None, origin=ORIGIN):
        self.link, self.origin = link, origin
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{link.port}", trust_env=False, timeout=5)
        self.r = self.http.post("/pair", content=json.dumps({"code": code or link.new_code(), "name": "Test"}),
                                headers={"Origin": origin})
        self.id, self.key = (self.r.json().get("id", ""), self.r.json().get("key", "00")) if self.r.status_code == 200 else ("", "00")

    def mac(self, *parts):
        return hmac.new(bytes.fromhex(self.key), "\n".join(parts).encode(), hashlib.sha256).hexdigest()

    def raw(self, path, doc, *, ts=None, nonce=None, origin=None, host=None, body=None):
        text = json.dumps(doc)
        ts, nonce = str(ts or int(time.time())), nonce or secrets.token_hex(16)
        head = {"Origin": origin or self.origin, "X-Jester": f"{self.id}.{ts}.{nonce}.{self.mac('ask', path, ts, nonce, text)}"}
        if host:
            head["Host"] = host
        r = self.http.post(path, content=body or text, headers=head)
        if r.status_code == 200:
            assert r.json()["mac"] == self.mac("answer", nonce, r.json()["msg"])
        return r

    def next(self, **kw):
        return json.loads(self.raw("/next", {"version": "1", **kw}).json()["msg"])

    def serve(self, answers, n=1):
        def work():
            done = 0
            while done < n:
                cmd = self.next()
                if cmd.get("op"):
                    self.raw("/reply", {"id": cmd["id"], **answers[cmd["op"]]})
                    done += 1
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t


def test_pair_ask_answer(link):
    assert link.post("page") is None and not link.connected
    with pytest.raises(ToolError, match="isn't connected"):
        link.ask("tabs")
    e = Ext(link)
    assert e.next(hello=True) == {} and link.connected and link.paired == ["Test"]
    t = e.serve({"tabs": {"ok": True, "data": [1]}, "page": {"ok": False, "error": "another program is in front"}}, 2)
    assert link.ask("tabs") == [1]
    with pytest.raises(ToolError, match="another program"):
        link.ask("page")
    t.join(3)
    link.forget_all()
    assert e.raw("/next", {}).status_code == 401 and not link.connected


def test_only_the_paired_extension_gets_in(link):
    e = Ext(link)
    assert e.raw("/next", {"hello": True}).status_code == 200
    assert e.raw("/next", {}, origin="https://evil.example").status_code == 403           # a web page
    assert e.raw("/next", {}, origin="chrome-extension://" + "b" * 32).status_code == 401  # another extension
    assert e.raw("/next", {}, host=f"evil.example:{link.port}").status_code == 403         # DNS rebinding
    assert e.raw("/next", {}, host=f"localhost:{link.port}").status_code == 403
    assert e.raw("/next", {}, ts=int(time.time()) - 1000).status_code == 401               # an old message
    n = secrets.token_hex(16)
    assert e.raw("/next", {"hello": True}, nonce=n).status_code == 200
    assert e.raw("/next", {"hello": True}, nonce=n).status_code == 401                     # the same one twice
    assert e.raw("/next", {}, body='{"x": 1}').status_code == 401                          # changed on the way
    assert e.raw("/other", {}).status_code == 404
    e.key = secrets.token_hex(32)
    assert e.raw("/next", {}).status_code == 401
    assert e.http.get("/next", headers={"Origin": ORIGIN}).status_code == 501
    assert "access-control-allow-origin" not in e.raw("/next", {}).headers


def test_a_refusal_arrives_whole(link):
    # Closing with unread bytes resets the connection, and Windows then loses the answer.
    body = b"x" * 40_000
    with socket.create_connection(("127.0.0.1", link.port), timeout=5) as s:
        s.sendall(b"POST /next HTTP/1.1\r\nHost: evil.example\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        got = b""
        while part := s.recv(4096):
            got += part
        time.sleep(0.2)
        assert s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0  # no reset came
    assert got.startswith(b"HTTP/1.1 403 ") and got.endswith(b"}")


def test_the_code_cannot_be_guessed(link):
    e = Ext(link, code="nope")
    assert e.r.status_code == 403                                   # no code is out at all
    code = link.new_code()
    wrong = "111111" if code != "111111" else "222222"
    for _ in range(br.CODE_TRIES):
        assert Ext(link, code=wrong).r.status_code == 403
    assert Ext(link, code=code).r.status_code == 403                # five tries used it up
    code = link.new_code()
    assert Ext(link, code=code).r.status_code == 200
    assert Ext(link, code=code).r.status_code == 403                # works once
    now = [0.0]
    link._clock = lambda: now[0]
    code = link.new_code()
    now[0] = br.CODE_S + 1
    assert Ext(link, code=code).r.status_code == 403


def test_paired_browsers_are_kept_privately(link, tmp_path):
    e = Ext(link)
    f = tmp_path / "browser.json"
    if sys.platform != "win32":
        assert f.stat().st_mode & 0o077 == 0
    again = Link(0, store=f)
    assert again.paired == ["Test"]
    Ext(link)
    assert link.paired == ["Test"]                                  # the same browser again replaces itself
    assert e.raw("/next", {}).status_code == 401
    f.write_text('{"browsers": {"x": {"key": "zz"}}}')
    assert Link(0, store=f).paired == []


def test_an_order_nobody_waits_for_is_never_carried_out(link):
    e = Ext(link)
    e.next(hello=True)
    p = link.post("click", {"ref": "1:a:1"})
    with pytest.raises(TimeoutError):
        p.result(0.05)
    assert not p.sent and e.next() == {}
    p = link.post("click", {})
    e.next()
    with pytest.raises(TimeoutError):
        p.result(0.05)
    assert p.sent                                                   # it may have happened: callers must know


@pytest.mark.parametrize("stop,existing", [(True, None), (False, None), (True, 7)])
def test_late_browser_open_only_closes_an_abandoned_new_tab(link, stop, existing):
    e = Ext(link)
    e.next(hello=True)
    pending = link.post("bg_open", {"url": "https://www.python.org/", "tab": existing})
    cmd = e.next()
    cancel = threading.Event()
    if stop:
        cancel.set()
    with pytest.raises(ToolError if stop else TimeoutError):
        pending.result(0.01, cancel)
    reply = {"id": cmd["id"], "ok": True, "data": {"id": 7}}
    e.raw("/reply", reply)
    e.raw("/reply", reply)
    if existing is None:
        close = e.next(hello=True)
        assert close["op"] == "bg_close" and close["args"] == {"tab": 7}
    assert e.next(hello=True) == {}


def test_the_start_waits_for_no_name_lookup(tmp_path, monkeypatch):
    """HTTPServer asks the network for this computer's name. On a Mac without an answer that took 35 seconds, before Jester appeared."""
    def asked(*_):
        raise AssertionError("looked up a name")
    for name in ("getfqdn", "gethostbyaddr"):
        monkeypatch.setattr(socket, name, asked)
    s = Link(0, store=tmp_path / "browser.json", poll_s=0.5)
    assert s.start() and s.port
    try:
        Ext(s).next(hello=True)
        assert s.connected
    finally:
        s.stop()


def test_a_stopped_link_hangs_up(link, tmp_path):
    e = Ext(link)
    e.next(hello=True)
    link.stop()
    r = e.http.post("/next", content="{}", headers={"Origin": ORIGIN})
    assert r.status_code == 503 and r.headers["connection"] == "close"
    with pytest.raises(httpx.ConnectError):
        e.next()
    again = Link(link.port, store=tmp_path / "browser.json")
    assert again.start()
    e.next(hello=True)
    assert again.connected
    again.stop()


def test_an_older_extension_reloads_once(link):
    link.want_version = "2"
    e = Ext(link)
    assert e.next()["op"] == "reload" and e.next() == {}


def test_a_taken_port(link, tmp_path):
    other = Link(link.port, store=tmp_path / "x.json")
    assert not other.start() and "taken" in other.error
    with socket.create_connection(("127.0.0.1", link.port)):
        pass


@pytest.mark.parametrize("url,ok", [
    ("https://example.com/a?b=c", True), ("example.com", True), ("http://example.com", True),
    ("javascript:alert(1)", False), ("file:///etc/passwd", False), ("data:text/html,x", False),
    ("chrome://settings", False), ("https://user:pw@example.com", False), ("https://exa mple.com", False), ("", False)])
def test_addresses(url, ok):
    if ok:
        assert br.check_url(url).startswith("http")
    else:
        with pytest.raises(ToolError):
            br.check_url(url)


def test_browser_tools(link):
    assert br.tools(link) == []                                     # not offered without a browser
    e = Ext(link)
    e.next(hello=True)
    t = {x.name: x for x in br.tools(link, ["MyBank"])}
    ask = t["browser.open"].check
    assert ask({"url": "https://example.com/page"}) is None
    assert "a lot of data to evil.example" in ask({"url": "https://evil.example/?d=" + "x" * 300}).prompt
    assert "own network" in ask({"url": "http://192.168.1.1/reboot"}).prompt
    assert ask({"url": "http://localhost:8080"}) and ask({"url": "http://router/"}) and ask({"url": "http://[::1]/"})
    with pytest.raises(ToolError, match="blocked in the user's settings"):
        t["browser.open"].run({"url": "https://mybank.com"}, None)
    long = "word " * 2000
    page = {"ok": True, "data": {"title": "T", "url": "https://e.com", "text": long}}
    e.serve({"text": page}, 2)
    first = t["browser.read"].run({}, None)
    assert f"go on with start={br.READ_CHARS}" in first
    assert "go on" not in t["browser.read"].run({"start": 9000}, None)
    e.serve({"text": {"ok": True, "data": {"title": "Accounts", "url": "https://mybank.com/a", "text": "balance 5"}}})
    with pytest.raises(ToolError, match="mybank"):
        t["browser.read"].run({}, None)
    rows = [{"id": 7, "title": "Mail", "url": "https://mail.example/x?secret=1", "active": True},
            {"id": 8, "title": "My money", "url": "https://mybank.com/a"}]
    e.serve({"tabs": {"ok": True, "data": rows}})
    out = t["browser.tabs"].run({}, None)
    assert "7: Mail (mail.example) ← on screen" in out and "secret" not in out and "My money" not in out
    e.serve({"tabs": {"ok": True, "data": rows}})
    with pytest.raises(ToolError):
        t["browser.switch"].run({"tab": 8}, None)


def test_kit_offers_the_browser_and_hands_the_link_on(tmp_path):
    from jester_core.config import load
    from jester_core.tools.kit import Kit

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cfg = load(None)
    cfg.browser = {"enabled": True, "port": port}
    a = Kit(cfg)
    a.start()
    e = Ext(a.browser)
    e.next(hello=True)
    assert "browser.read" in a.box.all()
    b = Kit(cfg, link=a.browser)
    b.start()
    a.close(keep=b.browser)
    assert b.browser.connected and "browser.read" in b.box.all()
    b.close()
    cfg.browser["enabled"] = False
    assert Kit(cfg).browser is None


def test_cancel_before_browser_pickup_even_without_result_polling(link):
    e = Ext(link)
    e.next(hello=True)
    stop = threading.Event()
    p = link.post("bg_click", {"tab": 1}, cancel=stop)
    stop.set()
    assert e.next(hello=True) == {} and not p.sent


def test_small_browser_replies_do_not_wait_for_an_ack(link, monkeypatch):
    handler = link._server.RequestHandlerClass
    setup = handler.setup
    options = []

    def observe(connection):
        setup(connection)
        options.append(connection.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))

    monkeypatch.setattr(handler, "setup", observe)
    client = Ext(link)
    try:
        assert client.next(hello=True) == {}
        assert options and all(options)
    finally:
        client.http.close()
