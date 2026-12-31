"""Runs the shared /spec/fixtures cases. The Kotlin core runs the same files."""

import pytest

from jester_core import fastpath, spec
from jester_core.datatypes import Element, Observation
from jester_core.grounding.coords import smart_resize, to_fraction
from jester_core.grounding.grounder import parse_point
from jester_core.grounding.parse import ParseError, parse_action
from jester_core.safety.gate import RiskGate

COORDS = spec.load_json("fixtures/coords.json")
PARSE = spec.load_json("fixtures/parse.json")["cases"]
RISK = spec.load_json("fixtures/risk.json")["cases"]
SCOPE = spec.load_json("fixtures/scope.json")["cases"]
FAST = spec.load_json("fixtures/fastpath.json")["cases"]


def _approx(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_approx(a[k], b[k]) for k in a)
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) <= 1e-4
    return a == b


@pytest.mark.parametrize("case", COORDS["smart_resize"], ids=lambda c: str(c["in"]))
def test_smart_resize(case):
    assert list(smart_resize(*case["in"])) == case["out"]


@pytest.mark.parametrize("case", COORDS["to_fraction"], ids=lambda c: f"{c['convention']}{c['values']}")
def test_to_fraction(case):
    size = tuple(case["image_size"]) if "image_size" in case else None
    got = to_fraction(case["values"], case["convention"], size)
    assert all(abs(g - e) <= 1e-4 for g, e in zip(got, case["out"]))


@pytest.mark.parametrize("case", COORDS["point_replies"], ids=lambda c: c["text"])
def test_point_replies(case):
    """{"x": [658, 659], "y": [530, 531]} was read as x 658, y 659: the wrong file was renamed."""
    size = tuple(case.get("image_size", (1280, 800)))
    if "error" in case:
        with pytest.raises(ParseError, match=case["error"]):
            parse_point(case["text"], case["convention"], size)
    else:
        assert parse_point(case["text"], case["convention"], size) == pytest.approx(case["out"], abs=1e-4)


@pytest.mark.parametrize("case", PARSE, ids=lambda c: c["name"])
def test_parse(case):
    i = case["in"]
    kwargs = dict(platform=i["platform"], prompt_style=i["prompt_style"], convention=i["convention"],
                  image_size=tuple(i["image_size"]) if i["image_size"] else None)
    if "error" in case:
        with pytest.raises(ParseError) as e:
            parse_action(i["text"], **kwargs)
        assert case["error"].lower() in str(e.value).lower()
    else:
        got = parse_action(i["text"], **kwargs)
        assert _approx(got, case["out"]), got
        spec.validate("action", got)


@pytest.mark.parametrize("case", RISK, ids=lambda c: c["name"])
def test_risk(case):
    o = case["obs"]
    spec.validate("observation", {"platform": o["platform"], "timestamp": 0,
                                  "screen": {"width": o["width"], "height": o["height"]},
                                  "elements": o["elements"]})
    obs = Observation(o["platform"], o["width"], o["height"], [Element.from_dict(e) for e in o["elements"]], app=o["app"],
                      window_title=o.get("window_title", ""))
    gate = RiskGate()
    gate.set_task(case.get("task"))
    extra = {"breaks": case["breaks"]} if "breaks" in case else {}
    if "typed_in" in case:
        extra["typed_in"] = obs.element(case["typed_in"])
    d = gate.evaluate(case["action"], obs, case.get("last"), **extra)
    assert d.decision == case["decision"], d.reason
    if "category" in case:
        assert d.category == case["category"]
    if d.decision == "approve":
        assert d.prompt.endswith("?")
    if "prompt" in case:
        assert d.prompt == case["prompt"]


@pytest.mark.parametrize("case", SCOPE, ids=lambda c: c["task"])
def test_what_your_words_ask_for(case):
    gate = RiskGate()
    gate.set_task(case["task"])
    assert [c for c in case.get("not_in", ()) if gate.in_scope(c)] == []
    assert [c for c in case.get("in", ()) if not gate.in_scope(c)] == []


@pytest.mark.parametrize("case", FAST, ids=lambda c: f"{c['platform']}:{c['command']}")
def test_fastpath(case):
    got = fastpath.match(case["command"], case["platform"])
    if case["first"] is None:
        assert got is None
        return
    first = {k: v for k, v in got[0].items() if k != "reason"}
    assert first == case["first"]
    assert got[-1]["action"] == "done"


@pytest.mark.parametrize("case", spec.load_json("fixtures/fastpath.json")["page"], ids=lambda c: f"{c['platform']}:{c['command']}")
def test_page_keys(case):
    got = fastpath.page_keys(case["command"], case["platform"])
    assert (got and got[0]["keys"]) == case["keys"]
    assert got is None or got[-1]["action"] == "done"


@pytest.mark.parametrize("case", spec.load_json("fixtures/orders.json")["cases"], ids=lambda c: c["task"] or "nothing")
def test_what_you_told_it_to_do(case):
    gate = RiskGate()
    gate.set_task(case["task"])
    assert sorted(gate.told_to()) == sorted(case["is"])
