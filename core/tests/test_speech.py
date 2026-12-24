"""Spoken replies: the shared cases in spec/fixtures/speech.json."""

import pytest

from jester_core import spec, speech

CASES = spec.load_json("fixtures/speech.json")


@pytest.mark.parametrize("case", CASES["clean"], ids=[c["in"][:30] for c in CASES["clean"]])
def test_clean(case):
    assert speech.clean(case["in"]) == case["out"]


@pytest.mark.parametrize("case", CASES["language"], ids=[c["in"] for c in CASES["language"]])
def test_language(case):
    assert speech.language(case["in"]) == case["out"]


@pytest.mark.parametrize("case", CASES["echo"], ids=[c["heard"] or "empty" for c in CASES["echo"]])
def test_echo(case):
    assert speech.is_echo(case["heard"], case["spoken"]) is case["echo"]


@pytest.mark.parametrize("case", CASES["yours"], ids=[c["heard"] or "empty" for c in CASES["yours"]])
def test_your_part_of_what_was_heard(case):
    assert speech.yours(case["heard"], case["spoken"]) == case["out"]
