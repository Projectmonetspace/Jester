"""Connecting when one of the server's addresses doesn't answer: nobody waits for it to time out."""
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpcore
import httpx
import pytest

from jester_core.providers import base


class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, *a):
        pass


@pytest.fixture
def net(monkeypatch):
    """A server on this computer that has a dead address first. Which addresses are tried, and how each behaves, is up to the test."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(k, raising=False)
    real, tried, hosts = httpcore.SyncBackend.connect_tcp, [], ["fd00::dead", "10.255.255.1", "127.0.0.1"]

    def connect(self, host, port, timeout=None, local_address=None, socket_options=None):
        tried.append((host, timeout))
        if host.startswith("10.0.0."):
            raise httpcore.ConnectError("refused")
        if host != "127.0.0.1":
            time.sleep(min(timeout or 5, 5))
            raise httpcore.ConnectTimeout("timed out")
        return real(self, host, port, timeout, local_address, socket_options)
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, *a, **k: [
        (socket.AF_INET6 if ":" in h else socket.AF_INET, socket.SOCK_STREAM, 6, "", (h, port))
        for h in (hosts if host == "two.test" else [host])])          # an address is itself: the real connect asks again
    base.drop_connections()
    yield type("Net", (), {"url": f"http://two.test:{server.server_port}/", "tried": tried, "hosts": hosts})
    base.drop_connections()
    server.shutdown()


def test_a_dead_address_costs_a_moment_not_seconds(net):
    t = time.monotonic()
    assert base.http_client(30).get(net.url).text == "OK"
    assert time.monotonic() - t < 2
    assert [h for h, _ in net.tried] == ["fd00::dead", "10.255.255.1", "127.0.0.1"]
    assert 450 < (base.network_ms() or 0) < 2000 and not base.network_slow()      # the two dead addresses count


def test_the_address_that_answered_comes_first_next_time(net):
    c = base.http_client(30)
    c.get(net.url)
    net.tried.clear()
    c.get(net.url, headers={"Connection": "close"})
    c.get(net.url)
    assert [h for h, _ in net.tried][:1] in ([], ["127.0.0.1"]) and "fd00::dead" not in [h for h, _ in net.tried]


def test_a_refused_address_moves_on_at_once(net, monkeypatch):
    monkeypatch.setattr(base, "NEXT_ADDRESS_S", 3.0)
    net.hosts[:] = ["10.0.0.9", "127.0.0.1"]
    t = time.monotonic()
    assert base.http_client(30).get(net.url).text == "OK" and time.monotonic() - t < 1


def test_no_address_works(net, monkeypatch):
    monkeypatch.setattr(base, "CONNECT_S", 0.6)
    net.hosts[:] = ["fd00::dead", "10.255.255.1"]
    t = time.monotonic()
    with pytest.raises(httpx.ConnectTimeout):
        base.http_client(30).get(net.url)
    assert time.monotonic() - t < 2 and all(limit <= 0.6 for _, limit in net.tried)
    net.hosts[:] = ["10.0.0.9", "10.0.0.8"]
    with pytest.raises(httpx.ConnectError):
        base.http_client(30).get(net.url)


def test_ipv6_and_ipv4_take_turns():
    info = lambda *hs: [(socket.AF_INET6 if ":" in h else socket.AF_INET, 1, 6, "", (h, 443)) for h in hs]    # noqa: E731
    assert base._in_turn(info("a::1", "a::2", "1.1.1.1", "1.1.1.2")) == ["a::1", "1.1.1.1", "a::2", "1.1.1.2"]
    assert base._in_turn(info("1.1.1.1", "1.1.1.1")) == ["1.1.1.1"]


def test_model_requests_to_loopback_do_not_go_to_a_proxy(net, monkeypatch):
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://10.0.0.1:8080")
    local = net.url.replace("two.test", "127.0.0.1")
    assert base.http_client(2).get(local).text == "OK"
    assert [h for h, _ in net.tried] == ["127.0.0.1"]
    with pytest.raises(httpx.ConnectError):
        base.http_client(2).get(net.url)
    assert net.tried[-1][0] == "10.0.0.1"


def test_the_networks_own_time_is_known_without_a_model(net, monkeypatch):
    from jester_core.providers import base
    now = [100.0]
    monkeypatch.setattr(base, "_connects", base.collections.deque(maxlen=8))
    assert base.network_ms() is None and not base.network_slow()
    for ms, slow in ((2000, False), (1600, True), (40, False), (1700, False), (1800, True)):
        base._connects.append((now[0], ms))
        monkeypatch.setattr(base.time, "monotonic", lambda: now[0])
        assert base.network_ms() == ms and base.network_slow() is slow
        now[0] += 5
    now[0] += 60
    assert not base.network_slow() and base.network_ms() == 1800        # a minute ago says nothing about now
    now[0] += 300
    assert base.network_ms() is None
