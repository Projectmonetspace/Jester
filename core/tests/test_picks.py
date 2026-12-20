"""Model suggestions from OpenRouter's model list: shared fixture (Kotlin runs the same), key check, timing."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from jester_core import picks, spec

FIX = json.loads((Path(spec.spec_dir()) / "fixtures" / "picks.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", FIX["cases"], ids=[c["name"] for c in FIX["cases"]])
def test_fixture(case):
    models = [m for m in FIX["models"] if m["id"] not in case["drop"]]
    got = picks.suggest(models, latency=case["latency"], today=FIX["today"])
    assert [(g["id"], g["labels"], g["free"]) for g in got] == [(e["id"], e["labels"], e["free"]) for e in case["expect"]]
    for g, e in zip(got, case["expect"]):
        assert (g["cost_task"] is None) == (e["cost_task"] is None)
        if e["cost_task"] is not None:
            assert g["cost_task"] == pytest.approx(e["cost_task"], abs=1e-8)
    assert picks.candidates(got, models=models) == case["candidates"]
    choice = picks.default_choice(got, case["has_credits"])
    assert choice == case["choice"]
    assert picks.roles_for(choice, has_credits=case["has_credits"]) == case["roles"]


def test_never_suggests_variants_routers_or_unsuitable_models():
    got = {g["id"] for c in FIX["cases"] for g in c["expect"]}
    assert not got & {"z-ai/glm-5.3-flash:batch", "~z-ai/glm-flash-latest", "openrouter/free", "mistralai/mistral-5-nano",
                      "test/expired-vision", "test/short-context", "test/no-json", "test/text-only"}


def test_recommended_comes_from_the_default_profile():
    chain = spec.catalog()["profiles"]["fast-cheap"]["roles"]["planner"]
    assert f"openrouter:{picks.profile_chain()[0]}" == chain[0]


def test_describe():
    s = {"labels": ["recommended", "fastest"], "name": "M", "free": False, "cost_task": 0.0044, "latency_s": 0.62}
    assert picks.describe(s) == "Recommended · Fastest: M (from $0.0044 per 20-step task, 0.6 s reply)"
    assert "free" in picks.describe({**s, "free": True, "latency_s": None})


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_key_info():
    def ok(req):
        assert req.headers["authorization"] == "Bearer sk-or-v1-test"
        return httpx.Response(200, json={"data": {"label": "mine", "is_free_tier": False, "limit_remaining": None}})
    assert picks.key_info("sk-or-v1-test", _client(ok)) == {
        "ok": True, "error": "", "has_credits": True, "label": "mine", "limit_remaining": None}
    free = picks.key_info("k", _client(lambda r: httpx.Response(200, json={"data": {"is_free_tier": True}})))
    assert free["ok"] and not free["has_credits"]
    bad = picks.key_info("k", _client(lambda r: httpx.Response(401, json={"error": {"message": "No auth"}})))
    assert not bad["ok"] and "rejected" in bad["error"]

    def down(req):
        raise httpx.ConnectError("refused")
    assert "reach" in picks.key_info("k", _client(down))["error"]


def test_measure_times_each_model_and_sends_routing():
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append((body["model"], body.get("provider")))
        if body["model"] == "broken/model":
            return httpx.Response(500, json={})
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
    out = picks.measure("k", ["deepseek/deepseek-v4.1-flash-1214", "broken/model"], tries=1,
                        transport=httpx.MockTransport(handler))
    assert out["broken/model"] is None and out["deepseek/deepseek-v4.1-flash-1214"] > 0
    routing = dict(seen)["deepseek/deepseek-v4.1-flash-1214"]
    assert routing and routing["order"][0] == "sail-research"


def test_fetch_models():
    c = _client(lambda r: httpx.Response(200, json={"data": [{"id": "a/b"}]}))
    assert picks.fetch_models(c) == [{"id": "a/b"}]


def test_speed_is_measured_once_a_day(monkeypatch):
    calls = []

    def fake_measure(key, ids, **kw):
        calls.append(list(ids))
        return {m: (None if m == "bad/x" else 0.5) for m in ids}
    monkeypatch.setattr(picks, "measure", fake_measure)
    first = picks.measure_cached("k", ["a/x", "b/x", "bad/x"])
    assert first == {"a/x": 0.5, "b/x": 0.5, "bad/x": None} and calls == [["a/x", "b/x", "bad/x"]]
    again = picks.measure_cached("k", ["a/x", "b/x", "c/x", "bad/x"])     # setup opened again later
    assert calls[-1] == ["c/x", "bad/x"]                                    # only new or failed models
    assert again["a/x"] == 0.5 and again["c/x"] == 0.5
    picks.measure_cached("k", ["a/x"], force=True)                           # "Measure speed again"
    assert calls[-1] == ["a/x"]
    assert "k" not in picks._speed_file().read_text()                        # the key is never saved
    picks.measure_cached("k", ["a/x"], max_age_s=0)                          # a day later: measured again
    assert calls[-1] == ["a/x"]
