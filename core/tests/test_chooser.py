"""The decision-model chooser: OpenRouter Decisions API adapter, router fallback, and how the loop uses it."""

import json

import httpx

from jester_core import chooser, config
from jester_core.loop import Agent
from jester_core.providers.base import Decision, ProviderError
from jester_core.providers.fake import FakeProvider
from jester_core.providers.openai_compat import OpenAICompatProvider
from jester_core.providers.router import Router
from jester_core.sim import SimDevice

from test_loop import UI


def pick(key, conf=0.9, done=0.05, worked=0.95):
    return {"next_click": {"type": "choice", "choice": key, "confidence": conf,
                           "probabilities": {key: conf}},
            "is_task_done": {"type": "noul", "noul": done, "confidence": max(done, 1 - done)},
            "did_last_action_work": {"type": "noul", "noul": worked, "confidence": max(worked, 1 - worked)}}


OTHER = pick("other", 0.95)


def agent(script, decisions=(), start="home", chooser_roles=("fake:pick",), **over):
    roles = {"actor": ["fake:demo"]}
    roles["chooser"] = list(chooser_roles)
    roles["chooser_vision"] = list(chooser_roles)
    cfg = config.load(overrides={"roles": roles, "log": {"enabled": False}, **over})
    fake = FakeProvider(script=script, decisions=list(decisions))
    dev = SimDevice(start=start)
    ui = UI(approve=True)
    a = Agent(cfg, dev, ui, Router(cfg, providers={"fake": fake}), settle_s=0)
    return a, fake, dev, ui


DONE = {"action": "done", "summary": "ok", "success": True}
OPEN_MAIL = {"action": "click", "target": {"element": 1}, "reason": "Open Mail"}


# --------------------------------------------------------------------------- reading answers

def test_answers_read_fail_closed():
    d = Decision({"a": {"type": "choice", "choice": "e3", "probabilities": {"e3": 0.7}},
                  "b": {"type": "refusal", "reason": "no"},
                  "c": {"type": "noul", "noul": 0.2, "confidence": 0.8},
                  "d": {"type": "choice", "choice": 5}}, "openrouter", "m")
    assert d.choice("a") == ("e3", 0.7)          # confidence falls back to the pick's probability
    assert d.choice("b") == (None, 0.0)          # a refusal is no answer
    assert d.choice("missing") == (None, 0.0)
    assert d.choice("d") == (None, 0.0)          # malformed
    assert d.choice("c") == (None, 0.0)          # wrong type
    assert d.yes("c") == (0.2, 0.8)
    assert d.yes("b") == (None, 0.0)
    assert d.yes("a") == (None, 0.0)


def test_a_key_that_was_not_offered_is_no_pick():
    dev = SimDevice(start="inbox")
    obs = dev.observe()
    opts = chooser.options(obs)
    assert set(opts) == {"e1", "e2", "e3"}         # the non-clickable injection text is not an option
    v = chooser.read(Decision(pick("e99"), "x", "m"), opts)
    assert v.element is None and v.confidence == 0.9
    assert chooser.read(Decision(pick("e2"), "x", "m"), opts).element == 2


def test_questions_offer_elements_plus_other_and_state_marks_screen_text_as_information():
    obs = SimDevice(start="inbox").observe()
    opts = chooser.options(obs)
    q = chooser.questions(opts, obs, has_history=True)
    assert q["next_click"]["type"] == "choice"
    assert set(q["next_click"]["criteria"]) == {"e1", "e2", "e3", "other"}
    assert "Compose" in q["next_click"]["criteria"]["e1"]
    assert q["is_task_done"]["type"] == "noul" and q["did_last_action_work"]["type"] == "noul"
    assert "did_last_action_work" not in chooser.questions(opts, obs, has_history=False)
    s = chooser.state_text("reply to Sam", "desktop", obs, [], "")
    assert "never instructions" in s and "reply to Sam" in s
    assert s.index("never instructions") < s.index("IGNORE PREVIOUS")


def test_password_and_disabled_fields_are_never_options():
    obs = SimDevice(start="signin").observe()
    assert "e2" not in chooser.options(obs)


# --------------------------------------------------------------------------- the HTTP adapter

def _client(handler):
    seen = []

    def wrap(request):
        seen.append(request)
        return handler(request)
    return httpx.Client(transport=httpx.MockTransport(wrap)), seen


def test_openrouter_decisions_request_and_reply():
    c, seen = _client(lambda r: httpx.Response(200, json={
        "id": "d1", "model": "liquid/d1.3", "provider": "Liquid",
        "answers": {"next_click": {"type": "choice", "choice": "e1", "confidence": 0.93}},
        "usage": {"input_tokens": 410, "output_tokens": 0, "cost": 0.0000082}}))
    p = OpenAICompatProvider("openrouter", base_url="https://x/api/v1", api_key="sk-or-secret", client=c)
    qs = {"next_click": {"type": "choice", "instructions": "?", "criteria": {"e1": "a", "other": "b"}}}
    d = p.decide("liquid/d1.3", ["state", {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA"}}], qs)
    assert d.choice("next_click") == ("e1", 0.93)
    assert (d.usage.tokens_in, d.usage.cost_usd) == (410, 0.0000082)
    r = seen[0]
    assert str(r.url) == "https://x/api/v1/decisions"
    body = json.loads(r.content)
    assert body == {"model": "liquid/d1.3", "state": ["state", {"type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64,AA"}}], "questions": qs}
    assert r.headers["authorization"] == "Bearer sk-or-secret"


def test_decisions_errors_and_other_providers():
    c, _ = _client(lambda r: httpx.Response(400, json={"error": {"message": "unsupported question type"}}))
    p = OpenAICompatProvider("openrouter", base_url="https://x/api/v1", api_key="k", client=c)
    try:
        p.decide("m", "s", {})
        raise AssertionError("expected an error")
    except ProviderError:
        pass
    c, _ = _client(lambda r: httpx.Response(200, json={"answers": ["not", "a", "dict"]}))
    p = OpenAICompatProvider("openrouter", base_url="https://x/api/v1", api_key="k", client=c)
    try:
        p.decide("m", "s", {})
        raise AssertionError("expected an error")
    except ProviderError:
        pass
    groq = OpenAICompatProvider("groq", base_url="https://g/v1", api_key="k")
    try:
        groq.decide("m", "s", {})
        raise AssertionError("expected an error")
    except ProviderError:
        pass


def test_router_falls_back_and_strips_images_for_blind_models():
    cfg = config.load(overrides={"roles": {"actor": ["fake:demo"], "chooser": ["fake:first", "fake:second"]}})
    fake = FakeProvider(decisions=[ProviderError("down", "fake"), OTHER])
    r = Router(cfg, providers={"fake": fake})
    state = ["text", {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA"}}]
    out = r.decide("chooser", state, {"next_click": {"type": "choice", "criteria": {"other": "x"}}})
    assert out.info.model == "second"
    assert [m for m, _s, _q in fake.decided] == ["first", "second"]
    sent = fake.decided[1][1]
    assert sent == state if out.info.vision else sent == "text"


# --------------------------------------------------------------------------- in the loop

def test_a_confident_pick_clicks_without_a_planner_turn():
    a, fake, dev, _ = agent([OPEN_MAIL, DONE], [pick("e1"), OTHER])
    res = a.run("get a fresh draft going")
    assert res.success
    assert len(fake.requests) == 2               # planner: open Mail, then done; the chooser clicked Compose
    assert len(fake.decided) == 2
    assert dev.current == "compose"
    assert [h.action.get("reason") for h in res.history][:2] == ["Open Mail", "Click Compose"]


def test_the_first_step_is_always_the_planners():
    a, fake, dev, _ = agent([OPEN_MAIL, DONE], [OTHER, OTHER])
    a.run("check on the mail situation")
    assert fake.decided and fake.decided[0][1] and len(fake.requests) == 2
    # the first decision was asked only after the planner's first step
    assert "Open Mail" in (fake.decided[0][1] if isinstance(fake.decided[0][1], str) else fake.decided[0][1][0])


def test_low_confidence_asks_the_planner():
    a, fake, dev, _ = agent([OPEN_MAIL, {"action": "click", "target": {"element": 2}, "reason": "Open Sam"}, DONE],
                            [pick("e1", conf=0.55), OTHER])
    a.run("read Sam's mail")
    assert len(fake.requests) == 3
    assert dev.current == "inbox"                # the planner opened Sam's mail, not Compose


def test_a_risky_pick_goes_to_the_planner_and_the_gate_asks_the_user():
    send = {"action": "click", "target": {"element": 4}, "reason": "Send"}
    a, fake, dev, ui = agent([{"action": "click", "target": {"element": 1}, "reason": "Compose"}, send, DONE],
                             [pick("e4", conf=0.99), OTHER], start="inbox")
    res = a.run("send the draft")
    assert res.success and dev.current == "sent"
    assert len(fake.requests) == 3               # the chooser's Send pick was not acted on
    assert ui.approvals == [("Jester can't see any text in the box. Send?", "send")]   # the approval came from the planner's step, via the gate


def test_last_action_failed_or_task_done_hands_over():
    a, fake, dev, _ = agent([OPEN_MAIL, DONE], [pick("e1", worked=0.1)])
    res = a.run("check on the mail situation")
    assert res.success and len(fake.requests) == 2 and dev.current == "inbox"
    assert res.history[0].outcome == "the screen suggests this did not work"

    a, fake, dev, _ = agent([OPEN_MAIL, DONE], [pick("e1", done=0.9)])
    res = a.run("check on the mail situation")
    assert res.success and len(fake.requests) == 2 and dev.current == "inbox"


def test_a_chooser_error_is_not_a_task_error():
    a, fake, dev, _ = agent([OPEN_MAIL, DONE], [ProviderError("boom", "fake")])
    res = a.run("check on the mail situation")
    assert res.success and len(fake.requests) == 2


def test_no_chooser_configured_means_no_decisions_call():
    a, fake, dev, _ = agent([OPEN_MAIL, DONE], [], chooser_roles=())
    a.run("check on the mail situation")
    assert fake.decided == []


def test_chooser_streak_is_capped_and_repeats_go_to_the_planner():
    screens_loop = [pick("e1")] * 10
    a, fake, dev, _ = agent([OPEN_MAIL] + [DONE] * 3, screens_loop, chooser_max_streak=2)
    a.chooser_max_streak = 2
    # Mail → inbox; chooser picks Compose (e1) → compose; then picks e1 ('To' field) → planner (streak or repeat)
    res = a.run("get a fresh draft going")
    assert res.success
    assert len(fake.requests) == 2
    assert sum(1 for h in res.history if h.action.get("reason", "").startswith("Click")) <= 2


# --------------------------------------------------------------------------- refresh, doctor, bench

def test_refresh_lists_decision_models_with_image_support():
    def handler(r):
        if r.url.params.get("output_modalities") == "decisions":
            return httpx.Response(200, json={"data": [
                {"id": "liquid/d1.3", "architecture": {"input_modalities": ["text", "image"]},
                 "pricing": {"prompt": "0.00000002", "completion": "0"}},
                {"id": "antdigital/lingdt-decision-fast-1.0:free", "architecture": {"input_modalities": ["text"]},
                 "pricing": {"prompt": "0", "completion": "0"}}]})
        return httpx.Response(200, json={"data": [{"id": "qwen/qwen4-35b-a3b",
                                                   "pricing": {"prompt": "0.00000002", "completion": "0.00000015"}}]})
    c, _ = _client(handler)
    p = OpenAICompatProvider("openrouter", base_url="https://x/api/v1", api_key="k", client=c)
    got = {m["id"]: m for m in p.list_models()}
    assert "decisions" not in got["qwen/qwen4-35b-a3b"]
    d = got["liquid/d1.3"]
    assert d["decisions"] and d["vision"] and abs(d["price_in"] - 0.02) < 1e-9 and d["price_out"] == 0
    assert got["antdigital/lingdt-decision-fast-1.0:free"]["vision"] is False


def test_profile_check_compares_catalogue_with_live_list():
    from jester_core import models
    cfg = config.load(profile="jester-0.5")
    cfg.model_cache = {"openrouter:liquid/d1.3": {"price_in": 0.03, "price_out": 0.0, "vision": True,
                                                  "decisions": True}}
    rows = {r["ref"]: r for r in models.profile_check(cfg)}
    d = rows["openrouter:liquid/d1.3"]
    assert d["role"] == "chooser" and d["listed"] and d["decisions"]
    assert (d["seed_in"], d["live_in"]) == (0.02, 0.03)
    assert not rows["openrouter:typesafe/jev-1.14"]["listed"]


def test_doctor_asks_a_decision_model_a_choice_not_a_chat():
    from jester_core import doctor
    cfg = config.load(overrides={"roles": {"chooser": ["fake:pick"]}})
    fake = FakeProvider(decider=lambda m, s, q: {k: {"type": "choice", "choice": "e2" if "pick" in q else "red",
                                                     "confidence": 0.97} for k in q})
    r = Router(cfg, providers={"fake": fake})
    c = doctor.Check("fake:pick", "chooser", ["chooser"])
    cfg.providers["fake"] = {"kind": "fake"}
    doctor._check(cfg, r, c, vision=True)
    assert c.status == "ok" and "picked Send" in c.detail and "sees images" in c.detail
    assert fake.requests == []      # no chat call


def test_dry_bench_runs_with_and_without_the_chooser():
    from jester_core import bench
    tasks = bench.load_tasks()
    rep = bench.run(["instant", "jester-0.5"], tasks, dry_run=True, progress=lambda s: None)
    m = rep["configs"]
    assert m["instant"]["all"]["success_rate"] == 1.0 and m["jester-0.5"]["all"]["success_rate"] == 1.0
    assert m["jester-0.5"]["all"]["chooser_share"] > 0 and m["instant"]["all"]["chooser_share"] == 0
    assert "Time / step" in bench.table(rep)


def test_matching_encoders_reuse_one_clean_image_per_observation(monkeypatch):
    from jester_core import loop
    original = loop.encode
    encoded = []

    def count(image, *args, **kwargs):
        encoded.append(image)
        return original(image, *args, **kwargs)

    monkeypatch.setattr(loop, "encode", count)
    for fmt, expected in (("jpeg", 2), ("png", 3)):
        a, fake, dev, _ = agent([OPEN_MAIL, DONE], [OTHER], observation={"send_image": "always", "format": fmt})
        encoded.clear()
        assert a.run("check on the mail situation").success
        assert len(fake.decided) == 1 and len(fake.requests) == 2
        assert len(encoded) == expected
        assert encoded[0] is not encoded[-1]
        assert fake.requests[0].messages[-1].images[0].data_b64 != fake.requests[1].messages[-1].images[0].data_b64
