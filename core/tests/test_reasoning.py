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


QWEN = {"mandatory": False, "default_enabled": True, "supported_efforts": ["xhigh", "high", "low", "none"],
        "default_effort": "high"}


@pytest.mark.parametrize("meta,setting,want", [
    (DEEPSEEK, "off", {"effort": "none"}),                   # its list entry offers "none"
    (QWEN, "off", {"effort": "none"}),
    ({"supported_efforts": ["low", "high"], "default_enabled": True}, "off", {"enabled": False}),   # it doesn't
    ({"mandatory": True, "supported_efforts": ["none", "low"]}, "off", {"effort": "low", "exclude": True}),
    (DEEPSEEK, "low", {"effort": "low", "exclude": True}),
    (DEEPSEEK, "high", {"effort": "high", "exclude": True}),
    (DEEPSEEK, "default", None),
    (GEMINI, "off", {"effort": "low", "exclude": True}),     # can't be turned off: capped at low
    ({"mandatory": True, "supported_efforts": ["minimal", "low", "high"]}, "off",
     {"effort": "minimal", "exclude": True}),
    ({"mandatory": True, "supported_efforts": ["medium", "high"]}, "off",
     {"effort": "medium", "exclude": True}),                 # nothing at or below low: its lowest
    (GEMMA, "off", None),                                     # doesn't think unless asked
    (None, "off", {"enabled": False}),                        # unknown: ask for off, softer retry if refused
    ({"supported_efforts": ["minimal", "high"], "default_enabled": True}, "low",
     {"effort": "minimal", "exclude": True}),                # never above low when something lower exists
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
    assert seen[0].extra_body == {"reasoning": {"effort": "none"}}
    assert r._extra(r.cfg.model_info("a", "m")) is None


def test_only_the_planner_thinks_and_only_when_asked(monkeypatch):
    monkeypatch.setattr(reasoning, "fetcher", lambda: [{"id": "deepseek/x", "reasoning": DEEPSEEK}])
    r, _ = _router()
    info = r.cfg.model_info("openrouter", "deepseek/x")
    r.think = "low"                                   # jester run --think low
    assert r._extra(info, "planner") == {"reasoning": {"effort": "low", "exclude": True}}
    assert r._extra(info, "grounder") == {"reasoning": {"effort": "none"}}
    r.think = None
    assert r._extra(info, "planner") == {"reasoning": {"effort": "none"}}


def test_agent_think_lasts_one_task(monkeypatch):
    from jester_core.loop import Agent
    from jester_core.sim import SimDevice
    r, _ = _router()
    seen = []

    def spy(self, task, **kw):
        seen.append(self.router.think)
        raise RuntimeError("stop here")
    monkeypatch.setattr(Agent, "_run", spy)
    agent = Agent(r.cfg, SimDevice(), router=r)
    with pytest.raises(RuntimeError):
        agent.run("x", think="low")
    assert seen == ["low"] and r.think is None        # back to off for the next task, even after a crash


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


REQ = Request([Message("user", "hi")], "deepseek/x", extra_body={"reasoning": {"enabled": False}})


def test_a_refused_off_retries_at_low_effort_not_at_full_thinking():
    c, seen = _client([400, 200])
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k", client=c)
    assert p.complete(REQ).text == "ok"
    assert seen[0]["reasoning"] == {"enabled": False}
    assert seen[1]["reasoning"] == {"effort": "low", "exclude": True}
    assert "reasoning_effort" not in seen[0] and "reasoning_effort" not in seen[1]


def test_then_without_the_field_if_low_is_refused_too():
    c, seen = _client([400, 400, 200])
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k", client=c)
    assert p.complete(REQ).text == "ok"
    assert "reasoning" not in seen[2] and len(seen) == 3


def test_stream_retries_softer_when_refused():
    c, seen = _client([400, 200])
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k", client=c)
    gen = p.stream(REQ)
    out = []
    try:
        while True:
            out.append(next(gen))
    except StopIteration as stop:
        assert stop.value.text == "ok"
    assert out == ["ok"] and seen[1]["reasoning"] == {"effort": "low", "exclude": True}


def test_thinking_written_into_a_streamed_reply_is_skipped():
    from jester_core.grounding.batch import BatchStreamParser
    reply = '<think>maybe {"actions": [{"action": "click"}]}?</think>{"actions": [{"action": "type", "text": "hi"}]}'
    parser = BatchStreamParser()
    got = []
    for i in range(0, len(reply), 5):                 # arrives in small pieces, "<thi" split across them
        got += parser.feed(reply[i:i + 5])
    assert got == [{"action": "type", "text": "hi"}]


def test_other_bad_requests_are_not_retried():
    c, seen = _client([400])
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k", client=c)
    with pytest.raises(BadRequest):
        p.complete(Request([Message("user", "hi")], "m"))
    assert len(seen) == 1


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


def test_ollama_setup_models_honour_off_and_explicit_requests():
    from jester_core.config import load
    r = Router(load())
    try:
        for model in ("qwen3:1.7b", "qwen3:4b"):
            info = r.cfg.model_info("ollama", model)
            assert r._extra(info) == {"think": False}
            r.think = "high"
            assert r._extra(info) == {"think": True}
            r.think = "default"
            assert r._extra(info) is None
            r.think = None
            info.extra_body = {"reasoning_effort": "medium"}
            assert r._extra(info) == info.extra_body
        assert r._extra(r.cfg.model_info("ollama", "other")) == {"think": False}
    finally:
        r.close()
