"""The model picker's data: free list calls only, cache, ranks, tabs, filters, sorting and prices."""
from __future__ import annotations

import json
import time

import httpx
import pytest
from jester_core import catalogue, config, speedtest
from jester_core.catalogue import Model, View

NOW = 1_797_900_000.0
THINK = {"default_enabled": True, "supported_efforts": ["none", "low", "high"]}


def row(mid, name=None, pin="0.0000001", pout="0.0000004", **kw):
    return {"id": mid, "name": name or mid, "created": kw.pop("created", 1), "context_length": 200_000,
            "pricing": {"prompt": pin, "completion": pout, **kw.pop("price", {})},
            "architecture": {"input_modalities": ["text", "image"] if kw.pop("sees", True) else ["text"]},
            "supported_parameters": ["response_format"],
            "benchmarks": {"artificial_analysis": {"intelligence_index": kw.pop("iq", None)}}, **kw}


CHAT = [
    row("big/closed", "Big: Closed", "0.000005", "0.00002", iq=65, reasoning={"mandatory": True, "supported_efforts": ["low"]}),
    row("deep/flash", "Deep: Flash", iq=44, is_open_weight=True, reasoning=THINK, sees=False),
    row("qwen/q4", "Qwen: Q4", "0.00000006", "0.0000002", iq=30, is_open_weight=True, created=NOW - 86400),
    row("qwen/q4:free", "Qwen: Q4 (free)", "0", "0", is_open_weight=True),
    row("qwen/q4:batch", "Qwen: Q4 (batch)", "0.00000003", "0.0000001", iq=30, endpoints=["/api/v1/batches"]),
    row("openrouter/auto", "Auto Router", "-1", "-1"),
    row("google/song", "Google: Song", "0", "0", price={"request": "0.1"}),
    row("small/raw", "Small: Raw 24B", description="An uncensored fine-tune.", sees=False),
    row("cognitivecomputations/dolphin-mistral-24b-venice-edition", "Venice: Uncensored", sees=False),
    row("aaa/new-thing", "AAA: New thing"),
    row("zzz/new-thing", "ZZZ: New thing"),
]
DECISIONS = [row("liquid/d9", "Liquid: D9", "0.00000004", "0", sees=False)]
SPEED = ["qwen/q4", "big/closed", "deep/flash", "qwen/q4:free", "small/raw", "aaa/new-thing", "cognitivecomputations/"
         "dolphin-mistral-24b-venice-edition", "google/song", "openrouter/auto", "qwen/q4:batch", "zzz/new-thing"]


class Net:
    """OpenRouter, Ollama and Groq as a mock that writes down every request."""

    def __init__(self):
        self.seen: list[tuple[str, str]] = []
        self.up = True

    def __call__(self, req):
        self.seen.append((req.method, req.url.path))
        if not self.up:
            raise httpx.ConnectError("offline")
        q = dict(req.url.params)
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"model": "llama9:8b", "size": 5e9, "details": {"parameter_size": "8B"}, "capabilities": ["vision"]},
                {"model": "hermes-abliterated:8b", "size": 5e9, "details": {}}]})
        if req.url.host == "api.groq.com":
            assert req.headers["authorization"] == "Bearer gsk_test"
            return httpx.Response(200, json={"data": [{"id": "whisper-large-v9"}, {"id": "fast-chat"}, {"id": "guard-1"}]})
        if req.url.path != "/api/v1/models":
            return httpx.Response(500)
        assert "authorization" not in req.headers       # public lists: the key isn't sent
        kind = q.get("output_modalities")
        if kind:
            return httpx.Response(200, json={"data": DECISIONS if kind == "decisions" else [
                row("a/stt", "A: STT", "0.0001", "0")] if kind == "transcription" else [
                row("a/tts", "A: TTS", "0.000015", "0", supported_voices=["x", "y"])]})
        order = {"throughput-high-to-low": SPEED, "most-popular": SPEED}.get(q.get("sort"))
        if q.get("sort") == "intelligence-high-to-low":
            order = [m["id"] for m in sorted(CHAT, key=lambda m: -(m["benchmarks"]["artificial_analysis"]
                                                                   ["intelligence_index"] or 0))]
        by = {m["id"]: m for m in CHAT}
        return httpx.Response(200, json={"data": [by[i] for i in order] if order else CHAT})


@pytest.fixture
def net():
    return Net()


@pytest.fixture
def cat(net):
    return catalogue.refresh(config.load(), httpx.Client(transport=httpx.MockTransport(net)))


def ids(shown):
    return [m.id for m in shown.models]


def everything(cat, **kw):
    return catalogue.show(cat.models, View(chips=frozenset(), **kw), now=NOW)


def test_loading_only_ever_gets_lists(net, cat, monkeypatch):
    """Opening, refreshing, filtering, sorting and choosing send no completion."""
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    cfg = config.load()
    c = httpx.Client(transport=httpx.MockTransport(net))
    catalogue.refresh(cfg, c)
    got = catalogue.cached()
    for tab in catalogue.TABS:
        for by in catalogue.SORT_NAMES:
            for chip in catalogue.CHIPS:
                catalogue.show(got.models, View(tab, frozenset({chip}), "q", by, True))
    catalogue.top_picks(got.models)
    from jester_core import slots
    slots.choose(cfg, "planner", "openrouter:qwen/q4")
    assert {m for m, _ in net.seen} == {"GET"}
    assert {p for _, p in net.seen} <= {"/api/v1/models", "/api/tags", "/openai/v1/models"}


def test_what_a_row_knows(cat):
    m = cat.get("openrouter:big/closed")
    assert (m.maker, m.name, m.vision, m.open, m.intelligence) == ("Big", "Closed", True, False, 65)
    assert m.thinks and not m.can_be_quiet
    assert cat.get("openrouter:deep/flash").can_be_quiet        # thinks, but can be told not to
    assert cat.get("openrouter:a/tts").voices == ["x", "y"]
    assert cat.get("openrouter:qwen/q4:batch") is None          # answers hours later: not for a live screen


def test_unrated_models_say_so_and_come_last(cat):
    m = cat.get("openrouter:aaa/new-thing")
    assert catalogue.intelligence_text(m) == "not rated" and "intelligence" not in m.ranks
    rated = {"big/closed", "deep/flash", "qwen/q4"}
    for reverse in (False, True):
        got = ids(everything(cat, sort="intelligence", reverse=reverse))
        assert set(got[:3]) == rated
    assert ids(everything(cat, sort="intelligence"))[:3] == ["big/closed", "deep/flash", "qwen/q4"]
    assert "aaa/new-thing" not in ids(catalogue.show(cat.models, View(chips=frozenset({"smartest"}))))


def test_models_openrouter_has_no_speed_for_get_no_rank(cat):
    assert cat.get("openrouter:qwen/q4").ranks["speed"] == 1
    m = cat.get("openrouter:zzz/new-thing")          # in the id-ordered tail of the list
    assert "speed" not in m.ranks and catalogue.speed_text(m) == "speed unknown"
    assert catalogue.ranks(["m/z", "m/b", "m/x", "a/a", "b/b", "c/c"]) == {"m/z": 1, "m/b": 2, "m/x": 3}


def test_negative_prices_vary_and_are_never_cheap_or_free(cat):
    m = cat.get("openrouter:openrouter/auto")
    assert m.varies and not m.free and catalogue.cost_text(m) == "price varies"
    assert catalogue.task_cost(m) is None and catalogue.value(m) is None
    for chips in ({"cheapest"}, {"free"}):
        assert "openrouter/auto" not in ids(catalogue.show(cat.models, View(chips=frozenset(chips))))
    assert ids(everything(cat, sort="cost"))[-1] == "openrouter/auto"


def test_free_means_every_price_is_zero(cat):
    assert cat.get("openrouter:qwen/q4:free").free
    song = cat.get("openrouter:google/song")          # tokens are free, each request isn't
    assert not song.free and catalogue.task_cost(song) == pytest.approx(2.0)
    assert ids(catalogue.show(cat.models, View(chips=frozenset({"free"})))) and "google/song" not in ids(
        catalogue.show(cat.models, View(chips=frozenset({"free"}))))


def test_best_value_is_for_rated_paid_models(cat):
    q = cat.get("openrouter:qwen/q4")
    cost = 20 * (3000 * 0.06 + 200 * 0.2) / 1e6
    assert catalogue.task_cost(q) == pytest.approx(cost) and catalogue.value(q) == pytest.approx(30 / cost)
    assert catalogue.value(cat.get("openrouter:qwen/q4:free")) is None
    assert ids(everything(cat, sort="value"))[:3] == ["qwen/q4", "deep/flash", "big/closed"]


def test_tabs_and_counts(cat):
    s = catalogue.show(cat.models, View(chips=frozenset()), favourites=["openrouter:qwen/q4"])
    assert s.counts == {"all": 13, "favourites": 1, "frontier": 1, "open": 5, "uncensored": 3, "decision": 1, "local": 2}
    assert ids(everything(cat, tab="frontier")) == ["big/closed"]        # closed, and high in the ranking
    assert ids(catalogue.show(cat.models, View("frontier", frozenset()), frontier_top=0)) == []
    assert ids(everything(cat, tab="decision")) == ["liquid/d9"]
    assert {"qwen/q4", "deep/flash", "llama9:8b"} <= set(ids(everything(cat, tab="open")))


def test_uncensored_list_and_guesses(cat):
    by = {m.id: catalogue.uncensored(m) for m in everything(cat, tab="uncensored").models}
    assert by == {"cognitivecomputations/dolphin-mistral-24b-venice-edition": "uncensored",
                  "small/raw": "auto-detected", "hermes-abliterated:8b": "auto-detected"}
    q = cat.get("openrouter:qwen/q4")
    assert catalogue.uncensored(q, ["openrouter:qwen/q4"]) == "added by you"
    labels = {e["ref"]: e["label"] for e in catalogue.uncensored_list()["models"]}
    assert labels["openrouter:nousresearch/hermes-4-405b"] == "lightly filtered"


def test_filters_combine_with_and(cat):
    def got(*chips, tab="all", q=""):
        return set(ids(catalogue.show(cat.models, View(tab, frozenset(chips), q), now=NOW,
                                      recommended=["openrouter:deep/flash"])))
    assert got("new") == {"qwen/q4"}
    assert got("recommended") == {"deep/flash"} and got("recommended", "sees") == set()
    assert "big/closed" not in got("quiet") and "deep/flash" in got("quiet")
    assert got("sees", "quiet", "new") == {"qwen/q4"}
    assert got("smartest") == {"big/closed"}                     # best 25% of the three that are rated
    assert got("smartest", tab="open") == {"deep/flash"}         # ... within the tab
    assert got("smartest", "cheapest") == {"qwen/q4"}            # nothing is in both quarters: the best value instead
    assert got(q="qwen q4") == {"qwen/q4", "qwen/q4:free"} and got(q="big/closed") == {"big/closed"}


def test_hidden_blind_models_are_counted_and_the_chip_to_drop_is_named(cat):
    s = catalogue.show(cat.models, View(chips=frozenset({"sees"})))
    assert s.hidden_blind == 5 and all(m.vision for m in s.models)     # incl. a local one with no word on vision
    s = catalogue.show(cat.models, View(chips=frozenset({"sees", "recommended"})), recommended=["openrouter:deep/flash"])
    assert s.models == [] and (s.drop, s.drop_gives) == ("recommended", 8)


def test_offline_uses_the_cache(net, cat):
    net.up = False
    before = catalogue.cached()
    c = httpx.Client(transport=httpx.MockTransport(net))
    again = catalogue.refresh(config.load(), c)
    assert again.problems == {"openrouter": "not reachable"}
    assert {m.ref for m in again.models if m.provider == "openrouter"} == {m.ref for m in before.models if m.provider == "openrouter"}
    assert catalogue.cached().get("openrouter:qwen/q4").intelligence == 30


def test_cache_goes_stale_after_a_day(cat):
    assert not cat.stale(cat.fetched_at + 23 * 3600) and cat.stale(cat.fetched_at + 25 * 3600)
    assert catalogue.Catalogue().stale()


def test_no_cache_and_offline_is_empty_not_an_error(net):
    net.up = False
    got = catalogue.refresh(config.load(), httpx.Client(transport=httpx.MockTransport(net)))
    assert got.models == [] and got.problems["openrouter"] == "not reachable"


def test_other_providers_are_listed_only_with_a_key(net, monkeypatch):
    c = httpx.Client(transport=httpx.MockTransport(net))
    assert not any(m.provider == "groq" for m in catalogue.refresh(config.load(), c).models)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    got = {m.id: m.kind for m in catalogue.refresh(config.load(), c).models if m.provider == "groq"}
    assert got == {"whisper-large-v9": "stt", "fast-chat": "chat"}


@pytest.mark.parametrize("kind,pin,pout,want", [
    ("stt", 0.0001, 0, (0.006, "per minute of speech")),
    ("stt", 0.1, 0, None),                                  # per hour? per minute? it doesn't say
    ("stt", 0.0000025, 0.00001, None),                      # billed per token
    ("tts", 0.000015, 0, (0.015, "per 1,000 characters")),
    ("tts", 0, 0.0025, (0.15, "per minute of speech")),
    ("tts", 0.0000005, 0.00001, None),
])
def test_speech_prices_are_converted_or_unknown(kind, pin, pout, want):
    m = Model("openrouter", "x/y", kind=kind, price_in=pin, price_out=pout)
    got = catalogue.speech_price(m)
    if want is None:
        assert got is None and catalogue.cost_text(m) == "price unknown"
    else:
        assert got == (pytest.approx(want[0]), want[1]) and want[1] in catalogue.cost_text(m)


def test_top_picks_are_at_most_five_and_name_their_source(cat):
    top = catalogue.top_picks(cat.models)
    assert 0 < len(top) <= 5
    fastest = next(m for labels, m in top if "fastest" in labels)
    assert fastest.id == "qwen/q4" and catalogue.speed_text(fastest) == "Speed rank #1 on OpenRouter"
    took = {fastest.ref: {"s": 0.561, "at": time.time()}}
    text = catalogue.speed_text(fastest, took)
    assert text.startswith("0.56 s measured on your connection") and "rank" not in text


# ------------------------------------------------------------------ speed tests

class Answers(Net):
    def __call__(self, req):
        if req.method == "POST":
            self.seen.append((req.method, req.url.path))
            body = json.loads(req.content)
            self.bodies.append(body)
            if req.url.path.endswith("/decisions"):
                return httpx.Response(200, json={"model": body["model"], "answers": {}, "usage": {"cost": 0.00001}})
            return httpx.Response(200, json={"model": body["model"], "provider": "Host", "choices": [
                {"message": {"content": "OK"}}], "usage": {"prompt_tokens": 15, "completion_tokens": 1, "cost": 0.00001}})
        return super().__call__(req)

    bodies: list = []


@pytest.fixture
def paid(cat, monkeypatch):
    from jester_core.providers.openai_compat import OpenAICompatProvider
    from jester_core.providers.router import Router
    net = Answers()
    net.bodies = []
    cfg = config.load()
    catalogue.teach_config(cfg, ["openrouter:liquid/d9"], cat)
    p = OpenAICompatProvider("openrouter", "https://openrouter.ai/api/v1", "k",
                             client=httpx.Client(transport=httpx.MockTransport(net)))
    return cfg, Router(cfg, providers={"openrouter": p}), net


def test_measure_sends_one_tiny_request_each_and_never_more_than_five(paid):
    cfg, router, net = paid
    refs = [f"openrouter:{m}" for m in ("big/closed", "deep/flash", "qwen/q4", "qwen/q4:free", "small/raw")]
    out = speedtest.run(cfg, refs, router)
    assert len(net.bodies) == 5 and all(b["max_tokens"] <= 16 for b in net.bodies)
    by = {b["model"]: b.get("reasoning") for b in net.bodies}
    assert by["deep/flash"] == {"effort": "none"} and by["big/closed"] == {"effort": "low", "exclude": True}
    assert all(r.seconds is not None and r.host == "Host" for r in out)
    with pytest.raises(ValueError):
        speedtest.run(cfg, [*refs, "openrouter:aaa/new-thing"], router)
    assert len(net.bodies) == 5


def test_a_decision_model_is_tested_on_its_own_endpoint(paid):
    cfg, router, net = paid
    speedtest.run(cfg, ["openrouter:liquid/d9"], router)
    assert net.seen == [("POST", "/api/v1/decisions")]


def test_results_are_kept_a_week_with_their_date(paid):
    cfg, router, _ = paid
    speedtest.run(cfg, ["openrouter:qwen/q4"], router)
    kept = speedtest.saved()["openrouter:qwen/q4"]
    assert kept["s"] >= 0 and abs(kept["at"] - time.time()) < 60
    assert speedtest.saved(time.time() + 6.9 * 86400) and not speedtest.saved(time.time() + 7.1 * 86400)


def test_the_estimate_covers_what_is_sent(cat):
    ms = [cat.get("openrouter:qwen/q4"), cat.get("openrouter:qwen/q4:free")]
    assert speedtest.estimate(ms) == pytest.approx(60 * 6e-8 + 16 * 2e-7)
    assert speedtest.estimate_text(ms) == "under $0.0001" and speedtest.estimate_text(ms[1:]) == "free"
    assert speedtest.estimate_text([cat.get("openrouter:openrouter/auto")]) == "cost unknown"


def test_smartest_and_cheapest_with_no_overlap_shows_best_value_and_says_so():
    ms = [Model("openrouter", f"m/{i}", f"M{i}", intelligence=float(i), price_in=i ** 2 * 1e-7, price_out=0.0, vision=True)
          for i in range(1, 17)]                      # smarter is always dearer: no model is in both quarters
    s = catalogue.show(ms, View(chips=frozenset({"smartest", "cheapest"})))
    assert ids(s) == ["m/1", "m/2", "m/3", "m/4"] and "most intelligence for their price" in s.note
    ms.append(Model("openrouter", "m/gem", "Gem", intelligence=99.0, price_in=1e-9, price_out=0.0, vision=True))
    s = catalogue.show(ms, View(chips=frozenset({"smartest", "cheapest"})))
    assert ids(s) == ["m/gem"] and not s.note         # a real overlap is shown as it is


def test_a_token_meant_for_git_is_not_used_to_list_models(net, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_" + "x" * 36)
    catalogue.refresh(config.load(), httpx.Client(transport=httpx.MockTransport(net)))
    assert {p for _, p in net.seen} == {"/api/v1/models", "/api/tags"}


@pytest.mark.parametrize("text,want", [
    ("dolphin3", "ollama:dolphin3"), ("dolphin3:8b", "ollama:dolphin3:8b"), ("ollama run dolphin3", "ollama:dolphin3"),
    ("hf.co/a/B-GGUF:Q4_K_M", "ollama:hf.co/a/B-GGUF:Q4_K_M"), ("a/B-GGUF", "ollama:hf.co/a/B-GGUF"),
    ("https://huggingface.co/a/B-GGUF/tree/main", "ollama:hf.co/a/B-GGUF"), ("https://evil.example/a/b", None),
    ("two words", None), ("x; rm -rf /", None), ("", None)])
def test_pasted_local_names(text, want):
    if want is None:
        with pytest.raises(ValueError):
            catalogue.local_ref(text)
    else:
        assert catalogue.local_ref(text) == want


def test_bad_speedtest_entries_do_not_promote_models(tmp_path, monkeypatch):
    import json
    path = tmp_path / "times.json"
    monkeypatch.setattr(speedtest, "_file", lambda: path)
    path.write_text("[]")
    assert speedtest.saved() == {}
    now = 1_000_000
    path.write_text(json.dumps({"valid": {"s": 1, "at": now}, "invalid": {"at": True}, "old": {"at": 1},
                                "future": {"at": now+1}, "missing": {}}))
    assert speedtest.saved(now) == {"valid": {"s": 1, "at": now}}
