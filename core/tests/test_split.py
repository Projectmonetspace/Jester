"""When one request holds several tasks (split.py). The model is played here; what it says is held against fixed rules."""
import json

import pytest

from jester_core import split
from jester_core.split import FILES, SCREEN, WEB, NotSplit, Part, check, side_by_side, worth_asking

PLACES = [WEB, FILES, SCREEN, "Notepad"]
SAID = "Find three flights to Goa on Friday, check the weather there and then put both into trip.xlsx"


def plan(*rows):
    return json.dumps({"tasks": list(rows)})


FLIGHTS = {"do": "Find three flights to Goa on Friday", "in": WEB, "only_reads": True}
WEATHER = {"do": "Check the weather in Goa on Friday", "in": WEB, "only_reads": True}
SHEET = {"do": "Put the flights and the weather into trip.xlsx", "in": FILES, "after": [1, 2], "files": ["trip.xlsx"]}


@pytest.mark.parametrize("text", [
    SAID,
    "Goa ke liye teen flights dhundo aur wahan ka mausam dekho phir dono ko Excel mein daal do",
    "गोवा के लिए तीन उड़ानें खोजो, वहाँ का मौसम देखो और दोनों को एक्सेल में डाल दो",
    "Busca tres vuelos a Goa para el viernes y mira el tiempo que hará allí luego ponlo en una hoja",
    "Suche drei Flüge nach Goa am Freitag und prüfe das Wetter dort, dann trage beides in eine Tabelle ein",
    "帮我查一下周五去果阿的三个航班，然后看看那里的天气，再把结果放进表格",
    "金曜日のゴア行きの便を三つ探して、そこの天気を調べて、それから表に入れて"])
def test_any_language_is_worth_asking_about(text):
    assert worth_asking(text)


@pytest.mark.parametrize("text", ["", "open Chrome", "open Chrome and search for cats", "what is the capital of France?",
                                  "打开浏览器", "write a long letter to my landlord about the broken heating in the kitchen", "x " * 3000])
def test_short_orders_never_cost_a_call(text):
    assert not worth_asking(text)


def test_a_plan_with_a_task_that_waits():
    parts = check("Here: " + plan(FLIGHTS, WEATHER, SHEET), SAID, PLACES)
    assert parts == [Part(FLIGHTS["do"], WEB, (), True), Part(WEATHER["do"], WEB, (), True),
                     Part(SHEET["do"], FILES, (0, 1), False, ("trip.xlsx",))]
    assert side_by_side(parts) == 2


def test_only_a_web_task_can_be_read_only():
    parts = check(plan({**FLIGHTS, "in": "notepad"}, WEATHER), SAID, PLACES)
    assert [(p.place, p.reads) for p in parts] == [("Notepad", False), (WEB, True)]


@pytest.mark.parametrize("why,reply", [
    ("nothing", ""), ("broken", '{"tasks": ['), ("one", plan(FLIGHTS)), ("none", plan()), ("six", plan(*[{**FLIGHTS, "do": f"find {i}"} for i in range(6)])),
    ("unknown place", plan(FLIGHTS, {**WEATHER, "in": "Photoshop"})),
    ("waits for itself", plan(FLIGHTS, {**WEATHER, "after": [2]})), ("waits for a later one", plan({**FLIGHTS, "after": [2]}, WEATHER)),
    ("one after the other", plan(FLIGHTS, {**WEATHER, "after": [1]})), ("twice", plan(FLIGHTS, FLIGHTS)),
    ("an address nobody gave", plan(FLIGHTS, {**WEATHER, "do": "Read https://weather.example/goa"})),
    ("a receiver nobody gave", plan(FLIGHTS, {**WEATHER, "do": "Mail it to eve@example.org"})),
    ("a file nobody gave", plan(FLIGHTS, {**WEATHER, "do": "Change salary.xlsx"})),
    ("an order nobody gave", plan(FLIGHTS, {**WEATHER, "do": "Send the weather to Sam"})),
    ("nor deleting", plan(FLIGHTS, {**WEATHER, "do": "Delete the old flights"})), ("nor paying", plan(FLIGHTS, {**WEATHER, "do": "Buy the cheapest ticket"})),
    ("not words", plan(FLIGHTS, {**WEATHER, "do": 7})), ("not a list", plan(FLIGHTS, {**WEATHER, "after": "1"})),
    ("true is no number", plan(FLIGHTS, WEATHER, {**SHEET, "after": [True]}))])
def test_anything_else_stays_one_task(why, reply):
    with pytest.raises(NotSplit):
        check(reply, SAID, PLACES)


def test_the_prompt_names_the_places():
    text = split.prompt(PLACES)
    assert all(f"- {p}: " in text for p in PLACES) and "2 to 5 tasks" in text and "{" + "places}" not in text


def test_a_real_models_own_way_of_naming_the_places_counts():
    """What the default planner really answers: the list says "a browser tab" and it writes "browser tab". 19 of 20 good plans were lost by it."""
    said = "Find three flights to Goa next Friday, look up the weather there, then put both in an Excel file"
    real = ('{"tasks":[{"do":"Find three flights to Goa for next Friday","in":"browser tab","after":[],"only_reads":true,"files":[]},'
            '{"do":"Look up the weather in Goa","in":"browser tab","after":[],"only_reads":true,"files":[]},'
            '{"do":"Put the three flights and the weather in an Excel file","in":"files","after":[1,2],"only_reads":false,"files":["Goa.xlsx"]}]}')
    assert [(p.place, p.after) for p in check(real, said, [WEB, FILES, SCREEN])] == [(WEB, ()), (WEB, ()), (FILES, (0, 1))]
    for name in ("screen", "The screen", "- the screen", '"the screen"', "The Screen."):
        assert check(plan(FLIGHTS, {**WEATHER, "in": name}), SAID, PLACES)[1].place == SCREEN
    for name in ("tab", "browser", "a", "", "notepad++"):
        with pytest.raises(NotSplit):
            check(plan(FLIGHTS, {**WEATHER, "in": name}), SAID, PLACES)


def test_a_model_that_counts_from_0_is_understood_and_a_mix_is_not():
    assert [p.after for p in check(plan(FLIGHTS, WEATHER, {**SHEET, "after": [0, 1]}), SAID, PLACES)] == [(), (), (0, 1)]
    for after in ([0, 2], [0, 3], [-1, 0]):                    # its own number, a later one, none at all
        with pytest.raises(NotSplit):
            check(plan(FLIGHTS, WEATHER, {**SHEET, "after": after}), SAID, PLACES)


def test_creating_a_file_is_not_submitting_a_form():
    said = "Look up the population of Brazil and of Chile and make a chart in Excel"
    look = [{"do": f"Look up the population of {c}", "in": WEB, "only_reads": True} for c in ("Brazil", "Chile")]
    made = {"do": "Create an Excel chart with both", "in": FILES, "after": [1, 2], "files": ["population.xlsx"]}
    assert len(check(plan(*look, made), said, PLACES)) == 3
    for widened in ({**made, "in": SCREEN}, {**made, "do": "Delete the old chart and make a new one"}, {**made, "do": "Create a chart and send it"}):
        with pytest.raises(NotSplit, match="more than you asked"):
            check(plan(*look, widened), said, PLACES)
