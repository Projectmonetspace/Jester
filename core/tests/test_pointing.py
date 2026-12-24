"""Any model that sees can be the pixel finder once a small test has shown how it writes a position."""
from __future__ import annotations

import json
import re

import httpx
import pytest
from jester_core import config, pointing, slots, spec
from jester_core.catalogue import Model
from jester_core.providers.openai_compat import OpenAICompatProvider
from jester_core.providers.router import Router

CASES = spec.load_json("fixtures/pointing.json")["cases"]
DEEP = "openrouter:deepseek/deepseek-v4.1-flash-1214"         # in the catalogue without a known way
SPOTS = [(p["w"], p["h"], p["x"], p["y"]) for p in pointing.rules()["pictures"]]


@pytest.mark.parametrize("c", CASES, ids=lambda c: c["name"])
def test_how_replies_are_read(c):
    assert pointing.learn(c["replies"]) == c["coords"]


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")


def ask(way, ref=DEEP):
    """A model that points its own way, whatever it is asked."""
    asked = []

    def api(req):
        b = json.loads(req.content)
        text = next(p["text"] for p in b["messages"][0]["content"] if p["type"] == "text")
        asked.append(text)
        w, h, x, y = SPOTS[(len(asked) - 1) % 3]
        if way == "down":
            return httpx.Response(400, json={"error": {"message": "no pictures please"}})
        return httpx.Response(200, json={"model": b["model"], "choices": [{"message": {"content": way(text, w, h, x, y)}}],
                                         "usage": {"prompt_tokens": 1000, "completion_tokens": 20, "cost": 0.0001}})

    cfg = config.load()
    r = Router(cfg, providers={"openrouter": OpenAICompatProvider("openrouter", "https://openrouter.ai/api/v1", "k",
                                                                  client=httpx.Client(transport=httpx.MockTransport(api)))})
    return pointing.run(cfg, ref, r), asked, cfg


def as_asked(text, w, h, x, y):
    return json.dumps({"x": round(x * 1000), "y": round(y * 1000)})


def in_pixels(text, w, h, x, y):
    return json.dumps({"x": round(x * w), "y": round(y * h)})


def test_a_model_that_passes_can_be_chosen_and_is_read_its_way(key):
    m = Model("openrouter", DEEP.split(":", 1)[1], "DeepSeek", vision=True)
    assert slots.accepts(config.load(), "grounder", m) == slots.POINT_FIRST
    got, asked, cfg = ask(as_asked)
    assert (got.coords, got.hits, len(asked)) == ("norm1000", 3, 3) and got.cost_usd == pytest.approx(0.0003)
    assert "red circle" in asked[0] and "0 to 1000" in asked[0]
    for c in (cfg, config.load()):                                   # at once, and after a restart
        assert c.model_info("openrouter", m.id).coords == "norm1000" and slots.accepts(c, "grounder", m) == ""
    slots.choose(config.load(), "grounder", DEEP)
    assert config.load().chain("grounder")[0] == ("openrouter", m.id)


def test_a_way_of_its_own_is_learnt_and_asked_for(key):
    got, asked, cfg = ask(in_pixels)
    assert (got.coords, got.hits, len(asked)) == ("pixels_sent", 3, 6)
    assert re.search(r"pixels of this 540x1200 image", asked[3])
    assert cfg.model_info("openrouter", DEEP.split(":", 1)[1]).coords == "pixels_sent"


def test_a_model_that_misses_stays_out(key):
    got, asked, cfg = ask(lambda *a: '{"x": 500, "y": 500}')
    assert got.coords == "" and "0 of 3" in got.why and len(asked) == 3
    assert cfg.model_info("openrouter", DEEP.split(":", 1)[1]).coords == "none"
    got, _, _ = ask("down")
    assert got.coords == "" and got.why.startswith("It didn't answer")


def test_the_catalogues_own_facts_are_not_overruled(key):
    cfg = config.load()
    pointing.remember(cfg, "openrouter:qwen/qwen4-35b-a3b", "norm1")
    assert config.load().model_info("openrouter", "qwen/qwen4-35b-a3b").coords == "norm1000"


def test_what_it_can_cost():
    m = Model("openrouter", "a/b", "B", vision=True, price_in=1e-7, price_out=5e-7)
    assert pointing.estimate(m) == pytest.approx(6 * (1600e-7 + 60 * 5e-7))
    assert pointing.estimate(Model("openrouter", "a/b", "B", free=True)) == 0
    assert pointing.estimate(Model("openrouter", "a/b", "B")) is None
