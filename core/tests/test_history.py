import json

import pytest

from jester_core import spec, vault
from jester_core.history import History, rules

CASES = json.loads((spec.spec_dir() / "fixtures" / "history.json").read_text(encoding="utf-8"))["cases"]
DAY = 86400.0
T0 = 1_760_000_000.0


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_two_devices(case, tmp_path):
    now = T0

    def dev(n):
        return History(case["keep"][n], tmp_path / f"{n}.json", lambda: now)
    for s in case["steps"]:
        now = T0 + s["t"] * DAY
        if s["do"] == "add":
            dev(s["on"]).add(s.get("you", "open my email"), s.get("reply", "Done."), now=now, id=s["id"])
        elif s["do"] == "delete":
            dev(s["on"]).delete({s["id"]}, now)
        elif s["do"] == "clear":
            dev(s["on"]).clear(now)
        elif s["do"] == "sync":
            dev(s["to"]).merge(json.loads(json.dumps(dev(s["from"]).share(s.get("gone_only", False)))), now)
        else:
            dev("a").prune(now)
            dev("b").prune(now)
            for _ in range(3):
                more = dev("b").merge(dev("a").share(), now) | dev("a").merge(dev("b").share(), now)
                if not more:
                    break
            assert not more                                  # they agree and stop talking
    assert {n: [e["id"] for e in dev(n).find()] for n in "ab"} == case["want"]


def test_it_is_off_and_leaves_no_file_until_you_choose(tmp_path):
    h = History(0, tmp_path / "h.json")
    assert not h.add("open my email", "Done.") and not h.path.exists()
    h.prune()
    assert not h.path.exists() and "history.json" in vault.FILES


def test_turning_it_off_forgets_what_there_was(tmp_path):
    p = tmp_path / "h.json"
    History(30, p).add("find a dentist", "Dr. Rao.")
    History(0, p).prune()
    assert "dentist" not in p.read_text() and History(30, p).entries == []


def test_keys_are_hidden_and_long_texts_cut(tmp_path):
    h = History(30, tmp_path / "h.json")
    assert h.add("why does sk-ant-REDACTED fail", "x" * 9000)
    [e] = h.entries
    assert "sk-ant" not in e["you"] and len(e["reply"]) == rules()["max_chars"]


def test_what_the_other_device_sends_is_checked(tmp_path):
    now = T0
    h = History(30, tmp_path / "h.json", lambda: now)
    bad = [None, 5, {"id": "../x", "at": now, "you": "a"}, {"id": "b", "at": "soon", "you": "a"}, {"id": "c", "at": now, "you": "my password is x"},
           {"id": "d", "at": now}, {"id": "e", "at": now + 9 * DAY, "you": "from the future", "reply": 7, "where": "x" * 99, "ok": 1}]
    h.merge({"entries": bad, "gone": {"../y": 1, "z": "x"}, "cleared": "x"}, now)
    assert [(e["id"], e["at"], e["reply"], len(e["where"])) for e in h.entries] == [("e", now, "7", 40)] and h.gone == {}
    assert not h.merge({"entries": "x", "gone": [], "cleared": None}, now)


def test_one_message_never_gets_too_large(tmp_path):
    h = History(30, tmp_path / "h.json", lambda: T0 + 1000)
    h._all = [{"id": f"i{n}", "at": T0 + n, "you": "a", "reply": "ज" * 2000, "ok": True, "where": ""} for n in range(400)]
    got = h.share()
    assert 50 < len(got["entries"]) < 100 and got["entries"][0]["id"] == "i399"
    assert len(json.dumps(got, ensure_ascii=False).encode()) < 500_000


def test_find_and_export(tmp_path):
    h = History(30, tmp_path / "h.json")
    h.add("Find a dentist", "Dr. Rao, 9 am.", where="My PC")
    h.add("open Spotify", "It didn't start.", ok=False)
    assert [e["you"] for e in h.find("RAO dentist")] == ["Find a dentist"] and len(h.find()) == 2
    text = h.text()
    assert text.index("dentist") < text.index("Spotify") and "My PC" in text and "didn't finish" in text


def test_what_gets_too_old_is_given_out_by_nobody_who_still_holds_it(tmp_path):
    """The clock passes the day while the same object is held and no new task comes (H3 of the 0.12.1 audit)."""
    now = T0
    p = tmp_path / "h.json"
    h = History(1, p, lambda: now)
    h.add("find a dentist", "Dr. Rao.", id="a1")
    now += DAY / 2
    h.add("open Spotify", "Done.", id="a2")
    other = History(1, tmp_path / "o.json", lambda: now)
    assert h.due() == T0 + DAY and len(h.entries) == len(h.find()) == len(h.share()["entries"]) == 2
    before = p.read_text()
    now = T0 + DAY + 1
    for held in (h, History(1, p, lambda: now)):
        assert [e["id"] for e in held.entries] == [e["id"] for e in held.find()] == [e["id"] for e in held.share()["entries"]] == ["a2"]
        assert held.find("dentist") == [] and "dentist" not in held.text()
    assert other.merge({"entries": json.loads(before)["entries"]}, now) and [e["id"] for e in other.entries] == ["a2"]
    assert p.read_text() == before                          # looking writes nothing
    h.prune()
    assert "dentist" not in p.read_text() and h.due() == T0 + 1.5 * DAY
    after = History.stamp(p)
    h.prune()
    assert History.stamp(p) == after                        # nothing was too old: nothing is written
    now += DAY
    h.prune()
    assert h.due() is None and "Spotify" not in p.read_text()
