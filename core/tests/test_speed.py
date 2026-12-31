"""Model-setup update: batches, streaming, grounding, prices, profiles, routing, caching, timing."""

import datetime
import json
import threading
import time

import httpx
import pytest

from jester_core import config, spec, stats
from jester_core.grounding.batch import BatchStreamParser, parse_batch
from jester_core.grounding.grounder import grounder_prompt, parse_point
from jester_core.loop import Agent, NullInteraction
from jester_core.providers.base import Message, ProviderError, RateLimited, Request, Response, Usage
from jester_core.providers.fake import FakeProvider
from jester_core.providers.openai_compat import OpenAICompatProvider
from jester_core.providers.router import AllProvidersFailed, Cancelled, Router
from jester_core.sim import SimDevice


# ----------------------------------------------------------------------------- batch parsing

REPLY = json.dumps({"thought": "fill and send", "plan": "type, send",
                    "actions": [{"action": "click", "target": {"element": 1}, "reason": "To"},
                                {"action": "type", "text": "a {tricky} \"quoted\" ] text", "reason": "x"},
                                {"action": "hotkey", "keys": ["enter"]}]})


def test_parse_batch_and_single_action():
    b = parse_batch(REPLY)
    assert [a["action"] for a in b.actions] == ["click", "type", "hotkey"] and b.plan == "type, send"
    assert [a["action"] for a in parse_batch('{"action": "done", "summary": "x"}').actions] == ["done"]


def test_stream_parser_emits_each_action_as_soon_as_it_closes():
    p = BatchStreamParser()
    got = []
    first_close = REPLY.index('"reason": "To"}') + len('"reason": "To"}')
    for i, ch in enumerate(REPLY):
        out = p.feed(ch)
        if out:
            got.append((i, out[0]["action"]))
    assert got[0] == (first_close - 1, "click")   # emitted on its closing brace, before the rest arrives
    assert [a for _, a in got] == ["click", "type", "hotkey"]
    assert p.finish().actions == []                # nothing left over


def test_stream_parser_falls_back_for_single_object():
    p = BatchStreamParser()
    assert p.feed('{"action": "scroll", "direction": "down"}') == []
    assert p.finish().actions[0]["action"] == "scroll"


# ----------------------------------------------------------------------------- loop with batches

def agent(script, device=None, **over):
    cfg = config.load(overrides={"roles": {"planner": ["fake:demo"], "grounder": ["fake:grounder"]},
                                 "log": {"enabled": True}, **over})
    fake = FakeProvider(script=script)
    a = Agent(cfg, device or SimDevice(), NullInteraction(), Router(cfg, providers={"fake": fake}), settle_s=0)
    return a, fake


def test_batch_runs_several_actions_on_one_model_call():
    dev = SimDevice()
    script = [{"actions": [{"action": "click", "target": {"element": 1}}]},          # open Mail
              {"actions": [{"action": "click", "target": {"element": 1}}]},          # Compose
              {"actions": [{"action": "type", "target": {"element": 1}, "text": "sam@example.com"},
                           {"action": "type", "target": {"element": 2}, "text": "Lunch"},
                           {"action": "done", "summary": "drafted", "success": True}]}]
    a, fake = agent(script, dev)
    res = a.run("draft an email to sam")
    assert res.success and len(fake.requests) == 3
    assert [p[0]["action"] for p in dev.performed] == ["click", "click", "type", "type"]
    assert len(res.timings) == 5 and all("model_ms" in t for t in res.timings)


def test_batch_stops_when_a_planned_element_disappears():
    dev = SimDevice()
    # Clicking Mail opens the inbox; the batch's second click points at the home screen's "Settings" icon,
    # which is gone. It must not be clicked on the new screen.
    script = [{"actions": [{"action": "click", "target": {"element": 1}},
                           {"action": "click", "target": {"element": 2}}]},
              {"actions": [{"action": "done", "summary": "", "success": True}]}]
    a, fake = agent(script, dev)
    res = a.run("check my mail")
    assert len(dev.performed) == 1 and len(fake.requests) == 2
    assert "plan was skipped" in fake.requests[1].messages[1].text


def test_risky_action_ends_the_batch():
    dev = SimDevice()
    dev.current = "compose"
    script = [{"actions": [{"action": "click", "target": {"element": 4}, "risk": "send"},
                           {"action": "type", "text": "should not run"}]},
              {"actions": [{"action": "done", "summary": "", "success": True}]}]
    cfg = config.load(overrides={"roles": {"planner": ["fake:demo"]}, "log": {"enabled": False}})
    fake = FakeProvider(script=script)

    class Yes(NullInteraction):
        def approve(self, *a):
            return True

    a = Agent(cfg, dev, Yes(), Router(cfg, providers={"fake": fake}), settle_s=0)
    a.run("send it")
    assert [p[0]["action"] for p in dev.performed] == ["click"] and len(fake.requests) == 2


def test_describe_target_goes_to_grounder_then_gate():
    dev = SimDevice()
    # The grounder answers in 0..1000 (catalogue entry below); [1] "Mail" is at x=100..260, y=100..140.
    script = [{"actions": [{"action": "click", "target": {"describe": "the Mail icon"}}]},
              '{"x": 94, "y": 111}',
              {"actions": [{"action": "done", "summary": "", "success": True}]}]
    a, fake = agent(script, dev, providers={"fake": {"models": [{"id": "grounder", "vision": True,
                                                                 "coords": "norm1000"}]}})
    res = a.run("find my mail")
    assert res.success and dev.current == "inbox"
    assert dev.performed[0][0]["target"] == {"x": 0.094, "y": 0.111}
    grounder_req = fake.requests[1]
    assert grounder_req.messages[0].images and "the Mail icon" in grounder_req.messages[0].text
    assert any(t["ground_ms"] >= 0 for t in res.timings)


def test_grounder_not_found_fails_the_step():
    script = [{"actions": [{"action": "click", "target": {"describe": "a purple unicorn"}}]},
              '{"found": false}',
              {"actions": [{"action": "done", "summary": "", "success": True}]}]
    a, fake = agent(script, providers={"fake": {"models": [{"id": "grounder", "vision": True, "coords": "norm1000"}]}})
    a.run("x")
    assert "could not find" in fake.requests[2].messages[1].text


def test_system_prompt_is_static_and_marked_for_caching():
    script = [{"actions": [{"action": "scroll", "direction": "down"}]},
              {"actions": [{"action": "done", "summary": "", "success": True}]}]
    a, fake = agent(script)
    a.run("scroll a bit then stop")
    s1, s2 = (r.messages[0] for r in fake.requests)
    assert s1.cache and s1.text == s2.text and "scroll a bit" not in s1.text
    assert "never give pixel coordinates" in s1.text.lower()


def test_cost_warning_and_default_limit():
    cfg = config.load()
    assert cfg.limits["max_cost_usd"] == 0.05 and cfg.limits["cost_warn_usd"] == 0.03

    class Pricey(FakeProvider):
        def _complete(self, req):
            r = super()._complete(req)
            r.usage = Usage(1000, 10, 0.02)
            return r

    cfg = config.load(overrides={"roles": {"planner": ["fake:demo"]}, "log": {"enabled": False}})
    ui = NullInteraction()
    script = [{"actions": [{"action": "scroll", "direction": "down"}]}] * 5
    a = Agent(cfg, SimDevice(), ui, Router(cfg, providers={"fake": Pricey(script=script)}), settle_s=0)
    res = a.run("x")
    assert res.status == "limit" and "cost limit" in res.summary
    warned = [s for s in ui.states if s.get("warning")]
    assert warned and warned[0]["warning"].startswith("Cost $0.04")
    for s in ui.states:
        spec.validate("hud-state", s)


def test_stats_table_names_the_slowest_part():
    t = [{"step": 1, "capture_ms": 20, "model_ms": 900, "ttft_ms": 300, "ground_ms": 0, "action_ms": 30,
          "verify_ms": 400},
         {"step": 2, "capture_ms": 20, "model_ms": 0, "ttft_ms": 0, "ground_ms": 0, "action_ms": 30, "verify_ms": 400}]
    s = stats.summarise(t)
    assert s["slowest"] == "model_ms" and s["worst_step"]["step"] == 1 and s["total_ms"] == 1800
    assert "Slowest part: model wait" in stats.table(t)


def test_timing_lands_in_the_log_and_reads_back():
    a, _ = agent([{"actions": [{"action": "scroll", "direction": "down"}]},
                  {"actions": [{"action": "done", "summary": "", "success": True}]}])
    res = a.run("x")
    lines = [json.loads(x) for x in open(res.log_dir + "/steps.jsonl")]
    for rec in lines:
        spec.validate("step-log", rec)
    back = stats.from_log(res.log_dir + "/steps.jsonl")
    assert [t["step"] for t in back] == [t["step"] for t in res.timings]


# ----------------------------------------------------------------------------- router streaming

class Streamy(FakeProvider):
    """Streams its reply in small chunks with a delay, like a real SSE endpoint."""

    def __init__(self, *a, chunk=8, delay=0.0, fail_first=None, **k):
        super().__init__(*a, **k)
        self.chunk, self.delay, self.fail_first = chunk, delay, fail_first

    def stream(self, req):
        if self.fail_first is not None:
            e, self.fail_first = self.fail_first, None
            raise e
        resp = self.complete(req)
        for i in range(0, len(resp.text), self.chunk):
            time.sleep(self.delay)
            yield resp.text[i:i + self.chunk]
        resp.served_by = "Morph"
        return resp


def _cfg(chain):
    return config.load(overrides={"roles": {"planner": chain}, "log": {"enabled": False}})


def test_stream_falls_back_before_first_token():
    cfg = _cfg(["a:m1", "b:m2"])
    cfg.safety["other_company"] = "always"
    cfg.providers["a"] = cfg.providers["b"] = {"kind": "fake", "base_url": "", "key_env": None, "models": []}
    a = Streamy("a", script=["x"], fail_first=RateLimited("a: 429", "a", 5))
    b = Streamy("b", script=[REPLY])
    r = Router(cfg, providers={"a": a, "b": b})
    st = r.stream("planner", [Message("user", "hi")])
    text = "".join(st)
    assert text == REPLY and st.info.provider == "b" and st.response.served_by == "Morph"
    assert [x.outcome.split(";")[0] for x in st.attempts] == ["rate limited", "ok"]


def test_stream_can_be_cancelled_mid_reply():
    cfg = _cfg(["a:m"])
    cfg.providers["a"] = {"kind": "fake", "base_url": "", "key_env": None, "models": []}
    stop = threading.Event()
    r = Router(cfg, providers={"a": Streamy("a", script=["x" * 400], chunk=4, delay=0.01)})
    st = r.stream("planner", [Message("user", "hi")], cancel=stop)
    with pytest.raises(Cancelled):
        for i, _ in enumerate(st):
            if i == 3:
                stop.set()


def test_stream_with_no_working_model():
    cfg = _cfg(["groq:x"])
    with pytest.raises(AllProvidersFailed):
        Router(cfg).stream("planner", [Message("user", "hi")])


# ----------------------------------------------------------------------------- OpenRouter wire format

def test_openrouter_body_has_routing_cache_control_and_reads_host():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.read()))
        return httpx.Response(200, json={"provider": "Sail Research", "model": "deepseek/deepseek-v4.1-flash-1214",
                                         "choices": [{"message": {"content": "ok"}}],
                                         "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})

    cfg = config.load(overrides={"roles": {"planner": ["openrouter:deepseek/deepseek-v4.1-flash-1214",
                                                       "openrouter:qwen/qwen4-35b-a3b"]}})
    prov = OpenAICompatProvider("openrouter", base_url="https://openrouter.ai/api/v1", api_key="k" * 20,
                                client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = Router(cfg, providers={"openrouter": prov})
    msgs = [Message("system", "static rules", cache=True), Message("user", "turn")]
    res = r.complete("planner", msgs)
    body = bodies[0]
    assert body["provider"] == {"order": ["sail-research", "morph", "perplexity", "river", "cohere"],
                                "allow_fallbacks": True}
    assert body["messages"][0]["content"] == "static rules"  # DeepSeek caches automatically
    assert res.response.served_by == "Sail Research"
    assert res.cost_usd == pytest.approx((1000 * 0.09 + 100 * 0.30) / 1e6)
    # Qwen on Alibaba needs explicit breakpoints.
    r.complete("planner", msgs, chain=[("openrouter", "qwen/qwen4-35b-a3b")])
    sys_msg = bodies[1]["messages"][0]["content"]
    assert sys_msg[-1]["cache_control"] == {"type": "ephemeral"} and "provider" not in bodies[1]


def test_openrouter_stream_reports_usage_and_host():
    sse = "".join(f"data: {json.dumps(c)}\n\n" for c in [
        {"provider": "Morph", "choices": [{"delta": {"content": '{"actions": ['}}]},
        {"choices": [{"delta": {"content": '{"action": "back"}]}'}}]},
        {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.000123}}]) + "data: [DONE]\n\n"
    prov = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="k" * 20, client=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=sse))))
    gen = prov.stream(Request([Message("user", "hi")], "m"))
    chunks = []
    try:
        while True:
            chunks.append(next(gen))
    except StopIteration as stop:
        resp = stop.value
    assert "".join(chunks) == '{"actions": [{"action": "back"}]}'
    assert resp.served_by == "Morph" and resp.usage.cost_usd == 0.000123 and resp.ttft_ms is not None


# ----------------------------------------------------------------------------- prices and profiles

def test_dated_prices_apply_automatically():
    info = config.load().model_info("gemini", "gemini-3.8-flash")
    assert info.price_for(today=datetime.date(2026, 12, 31)) == (0.75, 3.75)
    assert info.price_for(today=datetime.date(2027, 1, 1)) == (1.50, 7.50)


def test_host_prices_and_unknown_price_label():
    cfg = config.load()
    ds = cfg.model_info("openrouter", "deepseek/deepseek-v4.1-flash-1214")
    assert ds.price_for("Perplexity") == (0.105, 0.42) and ds.price_for("morph/fp8") == (0.10, 0.40)
    assert ds.price_for(None) == (0.09, 0.30)  # first host in the routing order
    assert cfg.model_info("openrouter", "deepseek/deepseek-v4.1-flash-1017").price_label() == "$0.098 / $0.294 per 1M"
    assert cfg.model_info("openrouter", "nobody/unlisted-model").price_label() == "price unknown"
    assert cfg.model_info("ollama", "qwen4:35b-a3b").price_label() == "free"


def test_refresh_overwrites_seed_prices(tmp_path):
    config.cache_path().parent.mkdir(parents=True, exist_ok=True)
    config.cache_path().write_text(json.dumps({"openrouter:qwen/qwen4-35b-a3b": {"price_in": 0.05, "price_out": 0.3}}))
    info = config.load().model_info("openrouter", "qwen/qwen4-35b-a3b")
    assert info.price_for() == (0.05, 0.3) and info.coords == "norm1000"  # hand-written metadata kept


def test_profiles():
    assert config.load().profile == "instant"
    ins = config.load()
    assert not ins.chain("chooser") and not ins.chain("chooser_vision")      # one model does every step: the fewest waits
    old = config.load(profile="jester-0.5")
    assert old.chain("chooser")[0] == ("openrouter", "liquid/d1.3")
    assert old.chain("chooser_vision")[0] == ("openrouter", "liquid/d1.3-ultra")
    assert ins.chain("planner")[:2] == [("openrouter", "deepseek/deepseek-v4.1-flash-1214"),
                                        ("openrouter", "qwen/qwen4-35b-a3b")]
    assert ins.model_info("openrouter", "liquid/d1.3").decisions
    assert ins.model_info("openrouter", "liquid/d1.3").price_for() == (0.02, 0.0)
    assert ins.model_info("openrouter", "qwen/qwen4-35b-a3b").price_for() == (0.02, 0.15)
    free = config.load(profile="instant-free")
    assert all(m.endswith(":free") for _p, m in free.chain("chooser"))
    fc = config.load(profile="fast-cheap")
    assert fc.profile == "fast-cheap" and not fc.chain("chooser")
    assert fc.chain("planner")[0] == ("openrouter", "deepseek/deepseek-v4.1-flash-1214")
    assert fc.chain("planner")[-1] == ("gemini", "gemini-3.8-flash")  # @free-flash resolved
    assert fc.chain("actor") == fc.chain("planner")                    # old name still works
    lf = config.load(profile="local-free")
    assert {p for p, _ in lf.chain("planner") + lf.chain("grounder")} == {"ollama"}
    mq = config.load(profile="max-quality")
    assert mq.chain("planner")[0] == ("gemini", "gemini-3.8-flash")
    assert mq.chain("grounder") == fc.chain("grounder")
    user = config.load(overrides={"roles": {"actor": ["groq:x"]}}, profile="max-quality")
    assert user.chain("planner") == [("groq", "x")] and user.chain("grounder") == fc.chain("grounder")
    with pytest.raises(ValueError):
        config.load(profile="nope")


def test_free_flash_follows_refresh():
    config.cache_path().parent.mkdir(parents=True, exist_ok=True)
    config.cache_path().write_text(json.dumps({"gemini:gemini-3.9-flash": {"vision": True},
                                               "gemini:gemini-3.9-flash-lite": {"vision": True}}))
    assert config.load().resolve_model("gemini", "@free-flash") == "gemini-3.9-flash"


def test_free_billing_counts_zero():
    cfg = config.load(overrides={"providers": {"gemini": {"billing": "free"}}})
    assert cfg.model_info("gemini", "gemini-3.8-flash").price_for() == (0.0, 0.0)


def test_watchlist_is_unavailable_and_detected_after_refresh():
    from jester_core import models
    w = spec.catalog()["watchlist"][0]
    assert w["name"] == "Qwen-UI-Agent" and w["status"] == "unavailable" and w["price"] == "unknown"
    cfg = config.load()
    assert models.watchlist_hits(cfg) == []
    cfg.model_cache["openrouter:tongyi/qwen-ui-agent-35b-a3b"] = {"vision": True}
    assert models.watchlist_hits(cfg)[0]["refs"] == ["openrouter:tongyi/qwen-ui-agent-35b-a3b"]


# ----------------------------------------------------------------------------- grounder parsing

@pytest.mark.parametrize("text,conv,expected", [
    ('{"x": 500, "y": 250}', "norm1000", (0.5, 0.25)),
    ('{"box_2d": [200, 400, 300, 600]}', "norm1000_yx", (0.5, 0.25)),
    ('{"x": 640, "y": 200}', "pixels_sent", (0.5, 0.25)),
    ("click(start_box='(500,250)')", "norm1000", (0.5, 0.25)),
    ('{"found": false}', "norm1000", None),
])
def test_parse_point(text, conv, expected):
    pt = parse_point(text, conv, (1280, 800))
    assert pt == expected if expected is None else pt == pytest.approx(expected)


def test_a_target_may_be_a_range():
    from jester_core.grounding.parse import parse_action
    a = parse_action('{"action": "click", "target": {"x": [658, 660], "y": [530, 532]}}', platform="desktop",
                     prompt_style="json", convention="norm1000", image_size=(1280, 800))
    assert a["target"] == {"x": 0.659, "y": 0.531}


def test_grounder_prompt_matches_convention():
    info = config.load().model_info("openrouter", "qwen/qwen4-35b-a3b")
    assert "0 to 1000" in grounder_prompt("the red button", info, "desktop", (1280, 800))
    info.coords = "pixels_sent"
    assert "1280x800" in grounder_prompt("x", info, "desktop", (1280, 800))


def test_gemini_stream():
    from jester_core.providers.gemini import GeminiProvider
    sse = "".join(f"data: {json.dumps(c)}\n\n" for c in [
        {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}]},
        {"candidates": [{"content": {"parts": [{"text": '{"actions": [{"action": '}]}}]},
        {"candidates": [{"content": {"parts": [{"text": '"back"}]}'}]}}],
         "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 9}}])
    seen = []

    def handler(r):
        seen.append(r)
        return httpx.Response(200, text=sse)

    prov = GeminiProvider("gemini", base_url="https://g/v1beta", api_key="k" * 20,
                          client=httpx.Client(transport=httpx.MockTransport(handler)))
    gen = prov.stream(Request([Message("user", "hi")], "gemini-3.8-flash"))
    out = []
    try:
        while True:
            out.append(next(gen))
    except StopIteration as stop:
        resp = stop.value
    assert "".join(out) == '{"actions": [{"action": "back"}]}' and resp.usage.tokens_in == 50
    assert seen[0].url.path.endswith(":streamGenerateContent") and seen[0].url.params["alt"] == "sse"
    assert "key=" not in str(seen[0].url)


def test_tokens_of_a_batch_cut_short_are_still_counted():
    dev = SimDevice()
    dev.current = "compose"
    script = [{"actions": [{"action": "click", "target": {"element": 4}, "risk": "send"},
                           {"action": "type", "text": "never"}]}]
    cfg = config.load(overrides={"roles": {"planner": ["fake:demo"]}, "log": {"enabled": False}})
    r = Router(cfg, providers={"fake": FakeProvider(script=script)})
    res = Agent(cfg, dev, NullInteraction(), r, settle_s=0).run("send it")  # approval denied → cancelled
    assert res.status == "cancelled" and res.usage.calls == 1 and res.usage.tokens_out > 0


def test_the_moments_of_a_task():
    """From your last word to the first action: in the result, in the log, and never twice."""
    m = stats.Moments(spoken=10.0, heard=10.7)
    m.mark("text", 11.2)
    m.mark("text", 99.0)
    m.mark("act", 9.5)              # an app that opened while you still spoke
    assert m.ms() == {"spoken": 0.0, "heard": 700.0, "text": 1200.0, "act": -500.0}
    assert "the first action began: -0.50 s" in m.line()
    said = stats.Said("open  chrome", 7, m)
    again = stats.same(said, " ".join(said.split()))
    assert again == "open chrome" and again.id == 7 and again.moments is m and type(stats.same("a", "b")) is str

    a, _ = agent([{"actions": [{"action": "scroll", "direction": "down"}]},
                  {"actions": [{"action": "done", "summary": "", "success": True}]}])
    res = a.run("x")
    assert list(res.moments.ms()) == ["text", "act"] and res.moments.ms()["text"] == 0.0
    end = [json.loads(x) for x in open(res.log_dir + "/steps.jsonl")][-1]
    assert end["kind"] == "task_end" and end["action"]["moments"] == res.moments.ms()
