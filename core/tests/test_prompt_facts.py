"""What the planner is told each turn: the date, whether a password field is filled in, and to point when asked where."""

import datetime
import locale

import pytest

from jester_core import prompts, spec
from jester_core.datatypes import Element, Observation
from jester_core.grounding import som

FIX = spec.load_json("fixtures/prompt.json")
W, H = FIX["screen"]


def _ctx(**kw):
    return prompts.PromptContext("Add an event next Friday", "desktop", Observation("desktop", 100, 100), **kw)


@pytest.mark.parametrize("case", FIX["today"], ids=lambda c: c["date"])
def test_the_model_is_told_the_date(case):
    day = datetime.date.fromisoformat(case["date"])
    assert case["line"] in prompts.actor_prompt(_ctx(today=day)).splitlines()


def test_the_date_is_this_devices_own_and_stays_out_of_the_cached_part():
    line = prompts.today_line(datetime.date.today())
    assert line in prompts.actor_prompt(_ctx()) and "Today is" not in prompts.system_prompt(_ctx())


def test_the_date_is_in_english_whatever_the_computer_speaks():
    before = locale.setlocale(locale.LC_TIME)
    try:
        for name in ("de_DE.UTF-8", "fr_FR.UTF-8", "hi_IN.UTF-8", "German"):
            try:
                locale.setlocale(locale.LC_TIME, name)
                break
            except locale.Error:
                continue
        assert prompts.today_line(datetime.date(2026, 12, 24)) == "Today is Thursday 24 December 2026."
    finally:
        locale.setlocale(locale.LC_TIME, before)


@pytest.mark.parametrize("case", FIX["elements"], ids=lambda c: c["line"])
def test_a_password_field_says_only_whether_it_is_filled(case):
    e = Element.from_dict(case["element"])
    assert som.render(Observation("android", W, H, [e])) == case["line"]


def test_filled_travels_with_the_screen():
    e = Element(1, "text_field", (0, 0, 10, 10), "PIN", password=True, filled=True)
    assert Element.from_dict(e.to_dict()).filled and "filled" not in Element(1, "text_field", (0, 0, 1, 1)).to_dict()


def test_asked_where_something_is_it_points():
    text = prompts.system_prompt(_ctx(mode="point"))
    assert "11. POINT MODE" in text and "Words alone are not enough" in text
    assert "Words alone are not enough" not in prompts.system_prompt(_ctx())
