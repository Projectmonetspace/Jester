"""What may begin while you are still speaking, and what is left of the sentence after it. Shared with the phone: fixtures/clauses.json."""
import pytest

from jester_core import clauses, spec

F = spec.load_json("fixtures/clauses.json")
HAVE = F["have"]


@pytest.mark.parametrize("c", F["early"], ids=lambda c: c["dictated"][-1])
def test_when_an_app_may_open_early(c):
    e = clauses.Early(HAVE)
    looks = zip(c.get("suggested") or c["dictated"], c["dictated"], strict=True)
    got = [i for n, (s, d) in enumerate(looks) if (i := e.feed(s, d, n * F["every_s"])) is not None]
    assert [HAVE[i] for i in got] == ([c["opens"]] if c["opens"] else [])
    if c.get("over", True) and not c["opens"]:              # it gives the words a moment to be corrected, then stops listening
        s, d = (c.get("suggested") or c["dictated"])[-1], c["dictated"][-1]
        assert [e.feed(s, d, len(c["dictated"]) * F["every_s"] + after) for after in (0.3, 0.6)] == [None, None]
    assert e.over is c.get("over", True)
    if "ends" in c:
        i = e.end()
        assert (i if i is None else HAVE[i]) == c["ends"]


@pytest.mark.parametrize("c", F["rest"], ids=lambda c: f"{c['opened']}: {c['text']}")
def test_what_is_left_of_the_sentence(c):
    r = clauses.rest(c["text"], c["opened"], HAVE)
    assert (r and (r.text, r.changed)) == (None if c["rest"] is None else (c["rest"], c.get("changed", False)))


def test_two_apps_of_that_name_open_nothing():
    e = clauses.Early(["Google Mail", "Microsoft Mail"])
    assert e.feed("open mail", "open mail", 1.0) is None and e.feed("open mail and", "open mail and", 2.0) is None
    assert e.feed("open mail and", "open mail and", 2.6) is None and e.over


def test_the_grammar_knows_each_app_by_its_short_and_its_whole_name():
    g = clauses.grammar(["Google Chrome"])
    assert {"open chrome", "open google chrome", "launch chrome", "switch to chrome", "and", "please"} <= set(g)


@pytest.mark.parametrize("a,b,same", F["alike"])
def test_names_that_sound_alike(a, b, same):
    assert clauses.alike(a.split(), b.split()) is clauses.alike(b.split(), a.split()) is same
