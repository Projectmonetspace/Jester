"""Which installed app a name means (shared with Kotlin)."""

import pytest

from jester_core import apps, spec

CASES = spec.load_json("fixtures/apps.json")["cases"]


@pytest.mark.parametrize("c", CASES, ids=[f"{c['say']} in {len(c['have'])}: {c['is']}" for c in CASES])
def test_the_shared_cases(c):
    got = apps.choose(c["say"], c["have"])
    assert ([c["have"][got[0]], got[1]] if got else None) == c["is"]


def test_cached_names_change_on_reorder_replacement_and_ambiguity():
    names = ["One", "Microsoft Word", "Word Help"]
    assert apps.choose("Word", names) == (1, True)
    names.reverse()
    assert apps.choose("One", names) == (2, True)
    names[2] = "Word Browser"
    assert apps.choose("Word", names) is None
    names.append("Word")
    assert apps.choose("Word", names) == (3, True)
    assert apps.choose("Word Help", names) == (0, True)
    assert apps._catalogue.cache_info().currsize == 1


def test_full_names_and_matching_word_boundaries_keep_precedence():
    names = ["App", "New Editor", "New-Editor", "New Tool", "Newspaper"]
    assert apps.choose("editor", names) == (1, False)
    assert apps.choose("new", names) is None
    assert apps.choose("NewEditor", names) == (1, True)
    assert apps.choose("paper", names) is None
    assert apps.choose("tool", names) == (3, False)
    assert apps.choose("editor", ["Other", "Editor Setup", "Help Editor", "Editor Release Notes"]) is None


def test_each_speech_prefix_uses_one_catalogue_without_caching_queries():
    from jester_core.clauses import Early
    apps._catalogue.cache_clear()
    have = ["Mail", "Google Chrome"]
    early = Early(have)
    phrase = "open chrome and search about transformers"
    results = [early.feed("open chrome", phrase, t) for t in (0, .12, .25, .5)]
    assert results == [None, 1, None, None]
    for query in ("Word", "Firefox", "Unknown"):
        apps.choose(query, have)
    assert apps._catalogue.cache_info().misses == 1
