import json

import httpx
import pytest
from jester_core import config, picks, reasoning
from jester_core.providers.base import BadRequest, Message, Request
from jester_core.providers.fake import FakeProvider
from jester_core.providers.openai_compat import OpenAICompatProvider
from jester_core.providers.router import Router

DEEPSEEK = {"mandatory": False, "default_enabled": True, "supported_efforts": ["max", "high", "low", "none"],
            "default_effort": "high"}
GEMINI = {"mandatory": True, "default_enabled": True, "supported_efforts": ["high", "medium", "low"]}
GEMMA = {"mandatory": False, "default_enabled": False}


@pytest.mark.parametrize("meta,setting,want", [
    (DEEPSEEK, "off", {"effort": "none", "exclude": True}),
    (DEEPSEEK, "low", {"effort": "low", "exclude": True}),
    (DEEPSEEK, "high", {"effort": "high", "exclude": True}),
    (DEEPSEEK, "default", None),
    (GEMINI, "off", {"effort": "low", "exclude": True}),     # can't be turned off: lowest effort
    (GEMMA, "off", None),                                     # doesn't think unless asked
    (None, "off", {"effort": "none", "exclude": True}),      # unknown: ask for none, retry without if refused
    ({"supported_efforts": ["minimal", "high"], "default_enabled": True}, "low",
     {"effort": "high", "exclude": True}),                   # nearest offered effort at or above
])
def test_param(meta, setting, want):
    assert reasoning.param(meta, setting) == want


def test_model_list_is_cached_and_reused(monkeypatch):
    calls = []

    def fetch():
        calls.append(1)
        return [{"id": "deepseek/x", "reasoning": DEEPSEEK}]
    monkeypatch.setattr(reasoning, "fetcher", fetch)
    assert reasoning.model_meta("deepseek/x") == DEEPSEEK
    assert reasoning.model_meta("other/y") is None
    reasoning.reset()  # a new process reads the file instead of fetching again
    assert reasoning.model_meta("deepseek/x") == DEEPSEEK
    assert len(calls) == 1


def test_offline_does_not_retry_every_step(monkeypatch):
    calls = []

    def fetch():
        calls.append(1)
        raise OSError("offline")
    monkeypatch.setattr(reasoning, "fetcher", fetch)
    assert reasoning.model_meta("a") is None
    assert reasoning.model_meta("a") is None
    assert len(calls) == 1


def _router(planner=None):
    cfg = config.load(overrides={"roles": {"actor": ["openrouter:deepseek/x", "a:m"]},
                                 "planner": planner or {},
                                 "providers": {"a": {"kind": "fake", "models": [{"id": "m", "vision": True}]}}})
    seen = []

    class Spy(FakeProvider):
        def complete(self, req):
            seen.append(req)
            return super().complete(req)
    providers = {"openrouter": Spy("openrouter", script=["ok"]), "a": Spy("a", script=["ok"])}
    return Router(cfg, providers=providers), seen


def test_router_turns_reasoning_off_for_openrouter_only(monkeypatch):
    monkeypatch.setattr(reasoning, "fetcher", lambda: [{"id": "deepseek/x", "reasoning": DEEPSEEK}])
    r, seen = _router()
    r.complete("actor", [Message("user", "u")])
    assert seen[0].extra_body == {"reasoning": {"effort": "none", "exclude": True}}
    assert r._extra(r.cfg.model_info("a", "m")) is None


def test_router_leaves_reasoning_alone_when_asked(monkeypatch):
    monkeypatch.setattr(reasoning, "fetcher", lambda: [{"id": "deepseek/x", "reasoning": DEEPSEEK}])
    r, seen = _router({"reasoning_effort": "default"})
    r.complete("actor", [Message("user", "u")])
    assert not (seen[0].extra_body or {}).get("reasoning")


def _client(statuses):
    seen = []

    def handle(request):
        seen.append(json.loads(request.content))
        status = statuses.pop(0)
        if status != 200:
            return httpx.Response(status, text='{"error":"reasoning effort none is not supported"}')
        if json.loads(request.content).get("stream"):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    return httpx.Client(transport=httpx.MockTransport(handle)), seen


REQ = Request([Message("user", "hi")], "deepseek/x", extra_body={"reasoning": {"effort": "none"}})


def test_retries_once_without_reasoning_when_refused():
    c, seen = _client([400, 200])
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k", client=c)
    assert p.complete(REQ).text == "ok"
    assert "reasoning" in seen[0] and "reasoning" not in seen[1]


def test_stream_retries_once_without_reasoning_when_refused():
    c, seen = _client([400, 200])
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k", client=c)
    gen = p.stream(REQ)
    out = []
    try:
        while True:
            out.append(next(gen))
    except StopIteration as stop:
        assert stop.value.text == "ok"
    assert out == ["ok"] and "reasoning" not in seen[1]


def test_other_bad_requests_are_not_retried():
    c, seen = _client([400])
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k", client=c)
    with pytest.raises(BadRequest):
        p.complete(Request([Message("user", "hi")], "m"))
    assert len(seen) == 1


def test_speed_check_times_models_with_reasoning_off(monkeypatch):
    monkeypatch.setattr(reasoning, "fetcher", lambda: [{"id": "deepseek/x", "reasoning": DEEPSEEK}])
    bodies = []

    def handle(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
    picks.measure("k", ["deepseek/x"], tries=1, transport=httpx.MockTransport(handle))
    assert bodies[0]["reasoning"] == {"effort": "none", "exclude": True}


def test_stale_list_answers_now_and_refreshes_in_the_background(monkeypatch):
    import threading
    import time as _time
    monkeypatch.setattr(reasoning, "fetcher", lambda: [{"id": "deepseek/x", "reasoning": DEEPSEEK}])
    assert reasoning.model_meta("deepseek/x") == DEEPSEEK           # first ever: fetched (nothing to go on)
    reasoning._fetched_at = _time.time() - reasoning.CACHE_S - 1     # days later: the list is stale
    gate = threading.Event()

    def slow():
        gate.wait(2)
        return [{"id": "deepseek/x", "reasoning": GEMINI}]
    monkeypatch.setattr(reasoning, "fetcher", slow)
    t = _time.monotonic()
    assert reasoning.model_meta("deepseek/x") == DEEPSEEK           # no waiting on the network
    assert _time.monotonic() - t < 0.5
    gate.set()
    for _ in range(100):
        if reasoning.model_meta("deepseek/x") == GEMINI:
            break
        _time.sleep(0.01)
    assert reasoning.model_meta("deepseek/x") == GEMINI
