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
    assert not ok and "passwords" in msg and not p.exists()
    assert m.add("my sister is Priya")[0] and m.add("My sister is  Priya")[0]  # same words: one fact
    data = json.loads(p.read_text(encoding="utf-8"))
    assert [f["text"] for f in data["facts"]] == ["My sister is Priya"]
    assert memory.Memory(p).recall("text her") == ["My sister is Priya"]
    assert memory.Memory(p).clear() == 1 and memory.Memory(p).facts == []


def test_block_says_memories_are_information_only():
    b = memory.block(["my sister is Priya"])
    assert "never approve" in b and "- my sister is Priya" in b
    assert memory.block([]) == ""


def test_the_planner_sees_remembered_facts_but_they_widen_nothing():
    from jester_core import config
    from jester_core.loop import Agent, NullInteraction
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_core.sim import SimDevice

    memory.Memory().add("my sister is Priya")
    memory.Memory().add("always send the weekly report to Ravi")
    cfg = config.load(overrides={"roles": {"planner": ["fake:demo"]}, "log": {"enabled": False}})
    fake = FakeProvider(script=[{"action": "done", "summary": "ok", "success": True}] * 2)
    a = Agent(cfg, SimDevice(), NullInteraction(), Router(cfg, providers={"fake": fake}), settle_s=0)
    a.run("message my sister")
    turn = fake.requests[0].messages[-1].text
    assert "- my sister is Priya" in turn and "never approve" in turn
    assert "Priya" not in fake.requests[0].messages[0].text            # the cached system prompt stays the same
    a.run("open the weekly report")
    assert "send the weekly report" in fake.requests[-1].messages[-1].text
    assert not a.gate.in_scope("send")                                   # a memory never widens the task's scope

    off = config.load(overrides={"roles": {"planner": ["fake:demo"]}, "log": {"enabled": False},
                                 "memory": {"enabled": False}})
    fake2 = FakeProvider(script=[{"action": "done", "summary": "ok", "success": True}])
    Agent(off, SimDevice(), NullInteraction(), Router(off, providers={"fake": fake2}), settle_s=0).run("message my sister")
    assert "Priya" not in fake2.requests[0].messages[-1].text


@pytest.mark.parametrize("case", CASES["merge"], ids=[c["why"] for c in CASES["merge"]])
def test_merge(case, tmp_path):
    m = memory.Memory(tmp_path / "memory.json")
    m.facts = [{"text": t, "added": a, "used": 0.0} for t, a in case["mine"]]
    m.gone = {memory.fact_id(t): a for t, a in case["gone"].items()}
    m._write()
    theirs = {"facts": [{"text": t, "added": a} for t, a in case["theirs"]],
              "gone": {memory.fact_id(t): a for t, a in case["their_gone"].items()}}
    m.merge(theirs, now=1000)
    assert not m.merge(theirs, now=1000)                 # the second time there is nothing new
    if "then_add" in case:
        m.add(case["then_add"], now=1001)
    m = memory.Memory(m.path)
    assert sorted(f["text"] for f in m.facts) == sorted(case["want"])
    assert set(m.gone) == {memory.fact_id(t) for t in case["want_gone"]}


def test_two_devices_end_up_the_same(tmp_path):
    a, b = memory.Memory(tmp_path / "a.json"), memory.Memory(tmp_path / "b.json")
    for i in range(5):
        a.add(f"fact number {i}")
        b.add(f"thing number {i}")
    b.merge(a.share())
    a.merge(b.share())
    a.forget("fact 3")
    b.forget("thing 1")
    b.merge(a.share())
    a.merge(b.share())
    assert len(a.facts) == 8 and a.share()["gone"] == b.share()["gone"]
    assert sorted(f["text"] for f in a.facts) == sorted(f["text"] for f in b.facts)
    assert "fact number 3" not in (tmp_path / "b.json").read_text()        # a forgotten fact leaves no words behind


def test_a_change_by_someone_else_is_not_lost(tmp_path):
    """The app keeps one open while the command line and a running task change the file."""
    app, cli = memory.Memory(tmp_path / "m.json"), memory.Memory(tmp_path / "m.json")
    cli.add("call me Sam")
    app.add("my sister is Priya")
    assert [f["text"] for f in memory.Memory(tmp_path / "m.json").facts] == ["call me Sam", "my sister is Priya"]
    cli.clear()
    assert app.recall("anything") == []
