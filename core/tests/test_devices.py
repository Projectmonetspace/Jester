import json

import pytest
from jester_core import devices, spec

FIX = spec.load_json("fixtures/devices.json")


@pytest.mark.parametrize("case", FIX["say"], ids=lambda c: c["say"])
def test_what_you_say(case):
    got = devices.parse(case["say"], case["side"], FIX["names"])
    assert (None if got is None else {"intent": got.intent, "text": got.text, "where": got.where}) == case["want"]


def test_codes_and_proofs_match_the_shared_cases():
    assert [devices.clean_code(c["typed"]) for c in FIX["codes"]] == [c["clean"] for c in FIX["codes"]]
    k = FIX["code_key"]
    assert devices.code_key(k["code"], k["salt"]) == k["key"]
    p = FIX["proof"]
    assert devices.proof(p["key"], *p["parts"]) == p["mac"]
    assert devices.token_key(FIX["token"]["token"]) == FIX["token"]["key"]
    assert [devices.clean_name(c["raw"], "Phone") for c in FIX["device_names"]] == [c["clean"] for c in FIX["device_names"]]


def test_a_new_code_survives_being_shown_and_typed():
    code = devices.new_code()
    assert len(code) == 10 and devices.clean_code(devices.show_code(code).lower()) == code
    assert devices.new_code() != code


def test_frames_in_pieces():
    msg, blob = {"t": "note", "text": "नमस्ते"}, devices.chunk("0123456789abcdef", b"\x00\xffdata")
    raw = devices.frame(msg) + blob + devices.frame({"t": "pong"})
    f = devices.Frames()
    f.trusted = True
    got = [m for i in range(len(raw)) for m in f.feed(raw[i:i + 1])]
    assert got == [msg, ("0123456789abcdef", b"\x00\xffdata"), {"t": "pong"}]


@pytest.mark.parametrize("raw", [
    devices.HEAD.pack(5_000_000, 0), devices.HEAD.pack(3, 7), devices.HEAD.pack(3, 1) + b"abc",
    devices.HEAD.pack(2, 0) + b"[]", devices.HEAD.pack(3, 0) + b"{{{", b"GET / HTTP/1.1\r\n"])
def test_what_isnt_ours_ends_the_connection(raw):
    f = devices.Frames()
    f.trusted = True
    with pytest.raises(devices.BadFrame):
        f.feed(raw)


def test_a_stranger_can_only_say_little():
    with pytest.raises(devices.BadFrame):
        devices.Frames().feed(devices.frame({"t": "hello", "x": "y" * 5000}))
    with pytest.raises(devices.BadFrame):
        devices.Frames().feed(devices.chunk("0123456789abcdef", b"x"))


def test_the_rules_are_json_both_can_read():
    json.dumps(devices.rules())
