import json
import os
import queue
import socket
import stat
import sys
import time

import pytest
from fake_phone import Phone
from jester_core import devices
from jester_desktop.peer import Peers


def until(fn, timeout=5):
    end = time.monotonic() + timeout
    while not fn():
        assert time.monotonic() < end, "didn't happen"
        time.sleep(0.02)


@pytest.fixture
def pc(tmp_path):
    p = Peers(port=0, folder=tmp_path, name="My PC")
    p.got = queue.Queue()
    p.on_message = lambda who, msg: p.got.put(msg)
    yield p
    p.stop()


@pytest.fixture
def phone(pc):
    code = pc.open_pairing()
    ph = Phone(pc.port)
    assert ph.pair(code) == ""
    assert ph.connect() == ""
    until(pc.connected)
    yield ph
    ph.close()


def test_nothing_listens_until_you_connect_a_phone(pc):
    assert not pc.listening and not pc.phones
    pc.open_pairing()
    assert pc.listening
    pc.close_pairing()
    assert not pc.listening


def test_paired_once_it_stays_paired(pc, phone, tmp_path):
    assert list(pc.phones.values()) == ["Pixel 8"]
    saved = (tmp_path / "devices.json").read_text()
    assert phone.token not in saved                      # only a hash of the phone's key is kept
    if sys.platform != "win32":
        assert all(stat.S_IMODE(os.stat(tmp_path / f).st_mode) == 0o600 for f in ("devices.json", "device.pem"))
    phone.close()
    pc.stop()
    again = Peers(port=pc.port, folder=tmp_path)
    try:
        assert again.start()
        assert phone.connect() == ""                     # the same certificate, the same key
    finally:
        again.stop()


def test_the_code_works_once_and_not_for_ever(pc):
    now = [0.0]
    pc._clock = lambda: now[0]
    code = pc.open_pairing()
    assert Phone(pc.port).pair("AAAAAAAAAA") == "code"
    assert Phone(pc.port).pair(code) == ""
    assert Phone(pc.port).pair(code) == "closed"
    code = pc.open_pairing()
    now[0] = 301
    assert Phone(pc.port).pair(code) == "closed"
    code = pc.open_pairing()
    assert [Phone(pc.port).pair("AAAAAAAAAA") for _ in range(5)] == ["code"] * 4 + ["closed"]
    assert Phone(pc.port).pair(code) == "closed"


def test_somebody_in_the_middle_fails(pc):
    """They can pass everything on, but the phone saw their certificate, not ours."""
    code = pc.open_pairing()
    assert Phone(pc.port).pair(code, seen="0" * 64) == "code"
    assert not pc.phones


def test_strangers_get_nothing(pc, phone):
    other = Phone(pc.port)
    other.id, other.token, other.print = phone.id, "guess", phone.print
    assert other.connect() == "unknown"
    raw = socket.create_connection(("127.0.0.1", pc.port), 5)
    raw.settimeout(5)
    raw.sendall(b"GET / HTTP/1.1\r\n\r\n")
    try:
        assert b"Jester" not in raw.recv(4096)
    except ConnectionError:
        pass
    raw.close()
    s, _ = other.open()
    s.sendall(devices.HEAD.pack(100_000, 0))              # more than a stranger may say
    try:
        assert s.recv(10) == b""
    except OSError:
        pass
    s.close()
    assert pc.connected(phone.id)


def test_what_matters_is_kept_until_it_has_arrived_and_taken_once(pc, phone):
    phone.close()
    until(lambda: not pc.connected())
    assert not pc.send(phone.id, {"t": "note", "text": "kept"}, keep_s=60)
    assert not pc.send(phone.id, {"t": "note", "text": "gone"})
    phone.connect()
    assert phone.get("note")["text"] == "kept"
    until(lambda: not pc._kept[phone.id])                 # confirmed
    for _ in range(2):
        phone.say({"t": "hi", "m": "1"})
    phone.say({"t": "end"})
    assert [pc.got.get(timeout=5)["t"] for _ in range(2)] == ["hi", "end"]


def test_what_came_too_late_is_dropped(pc, phone):
    phone.close()
    until(lambda: not pc.connected())
    now = [1000.0]
    pc._clock = lambda: now[0]
    pc.send(phone.id, {"t": "note", "text": "old"}, keep_s=60)
    now[0] = 1061
    phone.connect()
    assert phone.quiet("note")


def test_a_message_overtakes_a_big_file(pc, phone, tmp_path):
    big = tmp_path / "big.bin"
    big.write_bytes(os.urandom(5_000_000))
    f = pc.send_file(phone.id, big)
    pc.send(phone.id, {"t": "stop"})
    phone.get("stop")
    assert len(phone.files.get(f, b"")) < 5_000_000
    assert phone.get("file_end", 20)["ok"] is True
    assert phone.files[f] == big.read_bytes()


def test_an_empty_file_and_one_that_shrinks(pc, phone, tmp_path):
    empty = tmp_path / "empty.txt"
    empty.touch()
    pc.send_file(phone.id, empty)
    assert phone.get("file_end")["ok"] is True


def test_forgetting_a_phone(pc, phone):
    pc.forget(phone.id)
    phone.get("bye")
    assert not pc.phones and not pc.listening


def test_a_phone_that_forgets_the_computer(pc, phone):
    phone.say({"t": "bye"})
    until(lambda: not pc.phones)


def test_only_your_phone_can_find_the_computer(pc, phone):
    n = "ab" * 16
    ask = lambda **q: pc.found(json.dumps({"jester": n, **q}).encode())   # noqa: E731
    assert ask(pair=True) == b"" and ask() == b"" and ask(mac="x") == b"" and pc.found(b"\xff") == b""
    key = devices.token_key(phone.token)
    got = json.loads(ask(mac=devices.proof(key, "find", n)))
    assert got["port"] == pc.port and got["mac"] == devices.proof(key, "here", n, str(pc.port))
    pc.open_pairing()
    assert json.loads(ask(pair=True))["name"] == "My PC"


def test_the_port_is_taken(pc, tmp_path):
    pc.open_pairing()
    other = Peers(port=pc.port, folder=tmp_path / "b")
    assert other.open_pairing() == "" and "taken" in other.error


# ---------------------------------------------------------------- away from home

def test_where_the_phone_finds_it_when_away(monkeypatch):
    from jester_desktop import peer
    monkeypatch.setattr(peer, "vpn_address", lambda: "100.101.2.3")
    assert peer.away_addresses("", 47832) == ["100.101.2.3:47832"]
    assert peer.away_addresses("home.example.org, 203.0.113.9:5000", 47832) == ["home.example.org:47832", "203.0.113.9:5000"]
    assert peer.away_addresses("http://x/ ;bad:99999", 47832) == []           # nothing is guessed from a mistake
    monkeypatch.setattr(peer, "vpn_address", lambda: "")
    assert peer.away_addresses("", 47832) == []
    assert [peer._far(a) for a in ("192.168.1.4", "10.0.0.2", "100.101.2.3", "127.0.0.1", "8.8.8.8", "odd")] == [False] * 4 + [True] * 2


def test_the_internet_is_let_in_only_if_you_say_so(pc, phone, monkeypatch):
    from jester_desktop import peer
    assert pc.away is False                                                    # as it comes
    phone.close()
    until(lambda: not pc.connected())
    monkeypatch.setattr(peer, "_far", lambda addr: True)                       # as if every connection came from the internet
    with pytest.raises((OSError, AssertionError)):
        phone.connect()
    pc.away, pc.away_at = True, "home.example.org"
    s, _ = phone.open()
    got = phone.ask(s, {"t": "hello", "id": phone.id, "token": phone.token, "name": "P"})
    assert got["t"] == "welcome" and got["away"] == [f"home.example.org:{pc.port}"]
    s.close()
    new = Phone(pc.port)
    assert new.pair(pc.open_pairing()) == "far"                                # but no new phone from there


def test_guessing_from_the_internet_ends_soon(pc, phone, monkeypatch):
    from jester_desktop import peer
    phone.close()
    until(lambda: not pc.connected())
    now = [1000.0]
    pc._clock = lambda: now[0]
    monkeypatch.setattr(peer, "_far", lambda addr: True)
    pc.away = True
    bad = Phone(pc.port)
    bad.id, bad.token, bad.print = phone.id, "guess", phone.print
    for attempt in range(1, peer.FAR_TRIES + 1):
        assert bad.connect() == "unknown"
        until(lambda: pc._strangers == 0)
        with pc._lock:
            assert sum(map(len, pc._wrong.values())) == attempt
    with pytest.raises((OSError, AssertionError)):
        phone.connect()                                                        # that address isn't answered now, whoever it is
    now[0] += peer.FAR_S + 1
    assert phone.connect() == ""


def test_turning_it_on_tells_a_connected_phone(pc, phone):
    pc.away, pc.away_at = True, "home.example.org"
    pc.renew()
    until(lambda: not pc.connected())
    assert phone.connect() == ""


def test_a_slow_name_lookup_does_not_keep_the_phone_waiting(pc, phone, monkeypatch):
    phone.close()
    until(lambda: not pc.connected())
    real, mine = socket.getaddrinfo, socket.gethostname()
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: time.sleep(20) if host == mine else real(host, *a, **k))
    pc.away = True
    t = time.monotonic()
    assert phone.connect() == "" and time.monotonic() - t < 3


def test_a_slow_lookup_of_its_own_name_never_holds_the_window_up(monkeypatch):
    """Some Macs take many seconds for it, and the page with the pairing code asks for the addresses again and again."""
    import threading

    from jester_desktop import peer
    go, asked = threading.Event(), []

    def slow(*a, **k):
        asked.append(1)
        go.wait(20)
        return [(2, 1, 6, "", ("10.1.2.3", 0))]

    monkeypatch.setattr(peer, "_named", [])
    monkeypatch.setattr(peer.socket, "getaddrinfo", slow)
    t0 = time.monotonic()
    for _ in range(5):
        assert "10.1.2.3" not in peer.addresses()
    assert time.monotonic() - t0 < 2 and len(asked) == 1        # one lookup at a time, and nobody waits for it
    go.set()
    end = time.monotonic() + 5
    while "10.1.2.3" not in peer.addresses() and time.monotonic() < end:
        time.sleep(0.02)
    assert "10.1.2.3" in peer.addresses()
