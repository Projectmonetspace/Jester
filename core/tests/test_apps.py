"""Which installed app a name means (shared with Kotlin)."""

import pytest

from jester_core import apps, spec

CASES = spec.load_json("fixtures/apps.json")["cases"]


@pytest.mark.parametrize("c", CASES, ids=[f"{c['say']} in {len(c['have'])}: {c['is']}" for c in CASES])
def test_the_shared_cases(c):
    got = apps.choose(c["say"], c["have"])
    assert ([c["have"][got[0]], got[1]] if got else None) == c["is"]
