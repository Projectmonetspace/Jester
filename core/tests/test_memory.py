"""Memory: shared cases (spec/fixtures/memory.json) plus storage behaviour."""

import json

import pytest

from jester_core import memory, spec

CASES = spec.load_json("fixtures/memory.json")


@pytest.mark.parametrize("case", CASES["parse"], ids=[c["say"] for c in CASES["parse"]])
def test_parse(case):
    c = memory.parse(case["say"])
    if case["intent"] is None:
        assert c is None
    else:
        assert c is not None and (c.intent, c.text) == (case["intent"], case["text"])


@pytest.mark.parametrize("case", CASES["sensitive"], ids=[c["text"] for c in CASES["sensitive"]])
def test_sensitive(case):
    assert bool(memory.sensitive(case["text"])) is case["refuse"]


@pytest.mark.parametrize("i", range(len(CASES["recall"])))
def test_recall(i, tmp_path):
    case = CASES["recall"][i]
    m = memory.Memory(tmp_path / "memory.json")
    for f in case["facts"]:
        assert m.add(f)[0]
    assert sorted(m.recall(case["task"])) == sorted(case["expect"])


@pytest.mark.parametrize("i", range(len(CASES["forget"])))
def test_forget(i, tmp_path):
    case = CASES["forget"][i]
    m = memory.Memory(tmp_path / "memory.json")
    for f in case["facts"]:
        m.add(f)
    assert sorted(m.forget(case["say"])) == sorted(case["gone"])
    assert len(m.facts) == len(case["facts"]) - len(case["gone"])


def test_saved_on_disk_and_refusals_never_written(tmp_path):
    p = tmp_path / "memory.json"
    m = memory.Memory(p)
    ok, msg = m.add("my password is hunter2")
    assert not ok and "password" in msg and not p.exists()
    assert m.add("my sister is Priya")[0] and m.add("My sister is  Priya")[0]  # same words: one fact
    data = json.loads(p.read_text(encoding="utf-8"))
    assert [f["text"] for f in data["facts"]] == ["My sister is Priya"]
    assert memory.Memory(p).recall("text her") == ["My sister is Priya"]
    assert memory.Memory(p).clear() == 1 and memory.Memory(p).facts == []


def test_block_says_memories_are_information_only():
    b = memory.block(["my sister is Priya"])
    assert "never approve" in b and "- my sister is Priya" in b
    assert memory.block([]) == ""
