"""Model slots: the model shown is the model sent, for every job; presets, fallbacks and what really ran."""
from __future__ import annotations

import json

import httpx
import pytest
from jester_core import catalogue, config, slots, voice
from jester_core.catalogue import Catalogue, Model
from jester_core.loop import Agent, NullInteraction
from jester_core.providers.openai_compat import OpenAICompatProvider
from jester_core.providers.router import Router, decision_prompt, read_decision
from jester_core.sim import SimDevice

BASE = "https://openrouter.ai/api/v1"
QWEN, DEEP = "qwen/qwen4-35b-a3b", "deepseek/deepseek-v4.1-flash-1214"
LOUD = (b"\x00\x20\x00\xe0" * 8000)     # half a second of a loud tone


class OpenRouter:
    """Answers like OpenRouter and writes down (path, model) of every request."""

    def __init__(self, down=(), click="e1"):
        self.sent: list[tuple[str, str]] = []
        self.bodies: list[dict] = []
        self.down, self.click, self.turn = set(down), click, 0

    def __call__(self, req):
        b = json.loads(req.content)
        path = req.url.path.removeprefix("/api/v1")
        self.sent.append((path, b["model"]))
        self.bodies.append(b)
        if b["model"] in self.down:
            return httpx.Response(503, json={"error": "overloaded"})
        usage = {"prompt_tokens": 1000, "completion_tokens": 20, "cost": 0.0001,
                 "completion_tokens_details": {"reasoning_tokens": 0}}
        if path == "/decisions":
            q = b["questions"]
            a = {k: ({"type": "choice", "choice": self.click, "confidence": 0.95} if v["type"] == "choice" else
                     {"type": "noul", "noul": 0.1 if "finished" in v["instructions"] else 0.9, "confidence": 0.9})
                 for k, v in q.items()}
            return httpx.Response(200, json={"model": b["model"], "answers": a, "provider": "Host",
                                             "usage": {"input_tokens": 900, "output_tokens": 0, "cost": 0.00004}})
        if path == "/audio/transcriptions":
            return httpx.Response(200, json={"text": "open notes", "usage": {"seconds": 1, "cost": 0.00001}})
        if any(isinstance(m["content"], list) and any(p["type"] == "input_audio" for p in m["content"]) for m in b["messages"]):
            return httpx.Response(200, json={"model": b["model"], "choices": [{"message": {"content": "open notes"}}], "usage": usage})
        self.turn += 1
        reply = ({"plan": "open it", "actions": [{"action": "click", "target": {"element": 1}}]} if self.turn == 1 else
                 {"actions": [{"action": "done", "summary": "Opened", "success": True}]})
        if b.get("stream"):
            chunk = {"model": b["model"], "provider": "Host", "choices": [{"delta": {"content": json.dumps(reply)}}]}
            end = {"model": b["model"], "choices": [], "usage": usage}
            return httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\ndata: {json.dumps(end)}\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json={"model": b["model"], "choices": [{"message": {"content": json.dumps(reply)}}], "usage": usage})


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    monkeypatch.setattr(voice, "local_available", lambda: False)
    voice.take_uses()


def router(cfg, api):
    c = httpx.Client(transport=httpx.MockTransport(api))
    return Router(cfg, providers={"openrouter": OpenAICompatProvider("openrouter", BASE, "k", client=c)}), c


def run(cfg, api):
    r, _ = router(cfg, api)
    return Agent(cfg, SimDevice("desktop"), NullInteraction(), r, settle_s=0).run("press the first button")


def test_the_model_shown_is_the_model_sent(key):
    """For each job, with a clicker and another planner picked: the name on screen is the id in the request."""
    cfg = config.load(slots.choose(config.load(), "clicker", "openrouter:liquid/d1.3"))
    cfg = config.load(slots.choose(cfg, "planner", f"openrouter:{QWEN}"))
    api = OpenRouter()
    r, client = router(cfg, api)
    from jester_core.providers.base import Message

    r.decide("chooser", "s", {})
    assert api.sent[-1] == ("/decisions", slots.now(cfg, "clicker").model)
    r.complete("planner", [Message("user", "plan, type, or an unsure click")])
    assert api.sent[-1] == ("/chat/completions", slots.now(cfg, "planner").model) == ("/chat/completions", QWEN)
    r.complete("grounder", [Message("user", "where")])
    assert api.sent[-1] == ("/chat/completions", slots.now(cfg, "grounder").model)
    voice.make_transcriber(cfg, client).transcribe(LOUD)
    assert api.sent[-1] == ("/chat/completions", slots.now(cfg, "stt").model)
    line = slots.line(cfg)
    for s in ("clicker", "planner", "stt"):
        assert f"{slots.TITLES[s]}: {slots.display(slots.now(cfg, s).ref)}" in line


@pytest.mark.parametrize("ref", [f"openrouter:{QWEN}", f"openrouter:{DEEP}", "openrouter:some/new-model"])
def test_picking_a_model_changes_the_planner_in_every_mode(key, ref):
    for mode in config.profiles():
        cfg = config.load(slots.use_preset(config.load(), mode))
        cfg = config.load(slots.choose(cfg, "planner", ref))
        assert slots.now(cfg, "planner").ref == ref
        api = OpenRouter()
        r, _ = router(cfg, api)
        from jester_core.providers.base import Message
        r.complete("planner", [Message("user", "x")])
        assert api.sent == [("/chat/completions", ref.split(":", 1)[1])]
        slots.set_chain(cfg, "planner", list(config.profiles()[mode]["roles"]["planner"]))


def test_no_model_name_is_written_into_the_screens():
    """Names come from the live config; a maker's or model's name in UI text would go stale."""
    import re
    from pathlib import Path

    import jester_core
    root = Path(jester_core.__file__).resolve().parents[2]
    names = re.compile(r"DeepSeek|Qwen\d|Gemini [\d.]+|Flash-Lite|Liquid|Kimi|Claude|GPT-\d", re.IGNORECASE)
    ui = [root / "desktop/jester_desktop" / f for f in ("setup_window.py", "app.py", "hud/view.py", "hud/demo.py", "models_page.py")]
    bad = []
    for f in ui:
        if f.is_file():
            bad += [f"{f.name}:{n}" for n, ln in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if names.search(ln)]
    assert bad == []


def test_after_a_task_the_models_that_ran_come_from_the_replies(key):
    cfg = config.load(slots.choose(config.load(), "planner", f"openrouter:{QWEN}"))
    res = run(cfg, OpenRouter())
    planner = next(ln for ln in res.models if ln.startswith("Planner: "))
    assert "qwen4-35b-a3b" in planner and "calls" in planner and "tokens" in planner and "$0.000" in planner
    assert "fallback" not in planner
    rows = slots.last()
    assert {r["model"] for r in rows if r["slot"] == "planner"} == {f"openrouter:{QWEN}"}
    assert sum(r["calls"] for r in rows) == res.usage.calls


def test_a_fallback_is_named_with_its_reason(key):
    cfg = config.load(slots.choose(config.load(), "planner", f"openrouter:{QWEN}"))
    res = run(cfg, OpenRouter(down=[QWEN]))
    planner = next(ln for ln in res.models if ln.startswith("Planner: "))
    assert "deepseek-v4.1-flash-1214" in planner and "fallback, because qwen4-35b-a3b" in planner and "503" in planner


def test_a_clicker_that_never_answers_is_reported():
    from jester_core.usage import UsageTracker
    u = UsageTracker(failed={"chooser": {"openrouter:liquid/d1.3": "openrouter: timed out"}})
    assert slots.ran_lines(slots.ran(u)) == ["Clicker: didn't answer (d1.3: timed out), so the planner picked"]


def test_speech_counts_towards_the_task_it_started(key):
    cfg = config.load()
    api = OpenRouter()
    _, client = router(cfg, api)
    voice.make_transcriber(cfg, client).transcribe(LOUD)
    res = run(cfg, api)
    assert any(ln.startswith("Voice: ") and "1 call" in ln for ln in res.models)
    assert voice.take_uses() == []


# ------------------------------------------------------------------ choosing

def catalogue_of(*models):
    cat = Catalogue(list(models), 1e12)
    catalogue._save(cat)
    return cat


def test_choosing_keeps_the_presets_fallbacks_and_going_back_restores_it(key):
    cfg = config.load()
    base = list(cfg.roles["planner"])
    cfg = config.load(slots.choose(cfg, "planner", f"openrouter:{QWEN}"))
    assert cfg.roles["planner"][0] == f"openrouter:{QWEN}" and set(cfg.roles["planner"]) == set(base)
    assert slots.current_preset(cfg) == "Custom"
    cfg = config.load(slots.choose(cfg, "planner", base[0]))
    assert cfg.roles["planner"] == base and slots.current_preset(cfg) == "instant"


def test_a_decision_model_can_only_be_the_clicker(key):
    catalogue_of(Model("openrouter", "liquid/d9", "D9", kind="decision"), Model("openrouter", "a/chat", "Chat"))
    cfg = config.load()
    with pytest.raises(ValueError, match="clicker"):
        slots.choose(cfg, "planner", "openrouter:liquid/d9")
    cfg = config.load(slots.choose(cfg, "clicker", "openrouter:liquid/d9"))
    assert slots.now(cfg, "clicker").ref == "openrouter:liquid/d9"
    assert cfg.model_info("openrouter", "liquid/d9").decisions


def test_the_grounder_needs_eyes_and_known_coordinates(key):
    catalogue_of(Model("openrouter", "a/blind", "Blind"), Model("openrouter", "a/sees", "Sees", vision=True),
                 Model("openrouter", QWEN, "Q", vision=True))
    cfg = config.load()
    for ref, why in (("a/blind", "see"), ("a/sees", "position")):
        with pytest.raises(ValueError, match=why):
            slots.choose(cfg, "grounder", f"openrouter:{ref}")
    slots.choose(cfg, "grounder", f"openrouter:{QWEN}")


def test_slots_can_be_off_but_never_the_planner(key):
    cfg = config.load(slots.set_chain(config.load(), "clicker", []))
    assert slots.now(cfg, "clicker").ref == "" and slots.now(cfg, "clicker").name.startswith("the planner (")
    with pytest.raises(ValueError):
        slots.set_chain(cfg, "planner", [])
    cfg = config.load(slots.set_chain(cfg, "tts", []))
    assert slots.now(cfg, "tts").name == "Off"
    cfg = config.load(slots.choose(cfg, "tts", slots.SYSTEM_VOICE))
    assert slots.now(cfg, "tts").ref == slots.SYSTEM_VOICE and cfg.voice["speak"] == "auto"


def test_presets_fill_the_slots_and_a_mix_can_be_named(key):
    cfg = config.load(slots.choose(config.load(), "stt", "openrouter:a/stt"))
    cfg = config.load(slots.use_preset(cfg, "max-quality"))
    assert slots.current_preset(cfg) == "max-quality" and slots.now(cfg, "stt").ref == "openrouter:a/stt"   # yours stays
    cfg = config.load(slots.choose(cfg, "planner", f"openrouter:{DEEP}"))
    assert slots.current_preset(cfg) == "Custom"
    slots.save_preset(cfg, "Work laptop")
    assert slots.current_preset(cfg) == "Work laptop"
    cfg = config.load(slots.use_preset(cfg, "instant"))
    cfg = config.load(slots.use_preset(cfg, "Work laptop"))
    assert slots.now(cfg, "planner").ref == f"openrouter:{DEEP}" and slots.current_preset(cfg) == "Work laptop"
    with pytest.raises(ValueError):
        slots.save_preset(cfg, "Instant")


# ------------------------------------------------------------------ what each slot sends

def test_slot_settings_reach_the_request(key):
    from jester_core.providers.base import Message
    over = {"slots": {"planner": {"temperature": 0.7, "max_tokens": 1234, "host": "latency", "thinking": "low"},
                      "grounder": {"host": "Venice"}}}
    cfg = config.load(overrides=over)
    api = OpenRouter()
    r, _ = router(cfg, api)
    r.complete("planner", [Message("user", "x")])
    b = api.bodies[-1]
    assert (b["temperature"], b["max_tokens"], b["provider"]) == (0.7, 1234, {"sort": "latency"})
    assert b["reasoning"] == {"effort": "low", "exclude": True}
    r.complete("grounder", [Message("user", "x")])
    b = api.bodies[-1]
    assert b["provider"] == {"order": ["Venice"], "allow_fallbacks": True}
    assert b["reasoning"].get("enabled") is False or b["reasoning"].get("effort") == "none"


def test_a_bigger_reply_limit_counts_against_the_spending_limit(key):
    from jester_core.budget import BudgetExceeded
    from jester_core.providers.base import Message
    cfg = config.load(overrides={"slots": {"planner": {"max_tokens": 30000}}, "limits": {"max_cost_usd": 0.001}})
    api = OpenRouter()
    r, _ = router(cfg, api)
    r.budget.task_limited = True
    with pytest.raises(BudgetExceeded):
        r.complete("planner", [Message("user", "x")])
    assert api.sent == []


QS = {"pick": {"type": "choice", "instructions": "Which?", "criteria": {"e1": "button 'Cancel'", "e2": "button 'Send'"}},
      "done": {"type": "noul", "instructions": "Finished?"}}


def test_a_chat_model_can_be_the_clicker(key):
    cfg = config.load(slots.choose(config.load(), "clicker", f"openrouter:{QWEN}"))

    def api(req):
        b = json.loads(req.content)
        assert req.url.path.endswith("/chat/completions") and "e2: button 'Send'" in b["messages"][0]["content"]
        return httpx.Response(200, json={"model": b["model"], "choices": [{"message": {"content":
                              '{"pick": {"choice": "e2", "confidence": 0.9}, "done": {"probability": 0.2}}'}}],
                              "usage": {"prompt_tokens": 50, "completion_tokens": 20, "cost": 0.00001}})
    r, _ = router(cfg, api)
    d = r.decide("chooser", "Task: send", QS).decision
    assert d.choice("pick") == ("e2", 0.9) and d.yes("done")[0] == 0.2
    assert slots.ran(r.usage)[0]["model"] == f"openrouter:{QWEN}"


@pytest.mark.parametrize("text", ["I'd click Send.", '{"pick": {"choice": "e9", "confidence": 0.9}}',
                                  '{"pick": {"choice": "e2", "confidence": 7}}', '{"pick": "e2"}', "[]", ""])
def test_a_bad_answer_is_no_pick(text):
    assert read_decision(text, QS) == {}


def test_pictures_reach_a_chat_clicker():
    m = decision_prompt(["words", {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}}], QS)
    assert m[1].images[0].data_b64 == "QUJD" and m[1].images[0].mime == "image/jpeg"


# ------------------------------------------------------------------ speech

def test_a_transcription_model_uses_its_own_endpoint_and_falls_back(key):
    catalogue_of(Model("openrouter", "a/stt", "A", kind="stt", price_in=0.0001, price_out=0.0))
    cfg = config.load(slots.set_chain(config.load(), "stt", ["openrouter:b/stt", "openrouter:a/stt"]))
    api = OpenRouter(down=["b/stt"])
    _, client = router(cfg, api)
    out = voice.make_transcriber(cfg, client).transcribe(LOUD)
    assert out.text == "open notes"
    assert api.sent == [("/audio/transcriptions", "b/stt"), ("/audio/transcriptions", "a/stt")]
    use = voice.take_uses()[0]
    assert use.model == "a/stt" and use.cost_usd == 0.00001 and "openrouter:b/stt" in use.instead_of


def test_without_a_choice_voice_works_as_before(key):
    cfg = config.load()
    assert "stt" not in cfg.roles
    assert [r.split(":", 1)[1] for r in slots.now(cfg, "stt").chain] == voice.OPENROUTER_VOICE


def test_which_slots_use_a_provider(key):
    uses = slots.uses_of(config.load(profile="jester-0.5"), "openrouter")
    assert {"clicker", "planner", "grounder", "stt"} <= set(uses)
    assert slots.uses_of(config.load(), "groq") == {}


def test_a_text_only_planner_never_gets_a_screenshot(key):
    """The uncensored models on OpenRouter are text-only: Jester sends them the element list, no picture."""
    from jester_core.providers.base import Image, Message
    ref = "openrouter:cognitivecomputations/dolphin-mistral-24b-venice-edition"
    catalogue_of(Model("openrouter", ref.split(":", 1)[1], "Venice", vision=False))
    cfg = config.load(slots.choose(config.load(), "planner", ref))
    api = OpenRouter()
    r, _ = router(cfg, api)
    r.complete("planner", [Message("user", "Screen: [1] button 'Send'", images=[Image("QUJD")])])
    assert "QUJD" not in json.dumps(api.bodies[-1]) and "button 'Send'" in json.dumps(api.bodies[-1])
    res = run(cfg, api := OpenRouter())
    assert api.bodies and "image_url" not in json.dumps([b for b in api.bodies if b["model"] in ref])
    assert any(ln.startswith("Planner: Venice") for ln in res.models)


def test_what_takes_over_when_a_provider_goes(key, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
    cat = catalogue_of(Model("groq", "g1", "G1"), Model("openrouter", "a/b", "B"))
    cfg = config.load()
    assert slots.replacements(cfg, "planner", "openrouter", cat) == [("groq:g1", "G1 (Groq)")]
    assert slots.replacements(cfg, "clicker", "openrouter", cat)[0] == ("", "No clicker: the planner picks")
    assert slots.replacements(cfg, "tts", "openrouter", cat)[0][0] == ""       # the system's voice was in use anyway


V050 = {"chooser": ["openrouter:liquid/d1.3", "openrouter:typesafe/jev-1.14"],
        "chooser_vision": ["openrouter:liquid/d1.3-ultra", "openrouter:typesafe/jev-1.14"],
        "planner": ["openrouter:deepseek/deepseek-v4.1-flash-1214", "openrouter:qwen/qwen4-35b-a3b", "gemini:@free-flash"],
        "grounder": ["openrouter:qwen/qwen4-35b-a3b", "ollama:qwen4:35b-a3b"]}   # its catalogue at 206a879


def test_the_0_5_0_preset_is_what_0_5_0_used_with_nothing_of_yours_over_it(key):
    from jester_core import onboard, voice
    cfg = config.load(slots.choose(config.load(), "stt", "openrouter:slow/stt"))
    cfg = config.load(slots.choose(cfg, "planner", "openrouter:slow/planner"))
    onboard.save_values("slots.planner", {"thinking": "high", "host": "price", "max_tokens": 9000})
    onboard.save_values("slots.stt", {"host": "price"})
    onboard.save_values("slots.tts", {"voice": "Mine"})
    onboard.save_values("planner", {"reasoning_effort": "high", "max_batch": 3})
    onboard.save_values("limits", {"max_cost_usd": 0.07})
    cfg = config.load(slots.use_preset(config.load(), "jester-0.5"))
    assert {r: cfg.roles[r] for r in slots.PRESET_ROLES} == V050 and slots.current_preset(cfg) == "jester-0.5"
    assert slots.now(cfg, "stt").ref == "openrouter:google/gemini-2.5-flash-lite" and voice.engine_for(cfg) == "openrouter"
    assert not any(cfg.slots.get(s) for s in slots.CLEAN_SLOTS) and cfg.planner.get("reasoning_effort", "off") == "off"
    assert cfg.slots["tts"] == {"voice": "Mine"} and cfg.planner["max_batch"] == 3 and cfg.limits["max_cost_usd"] == 0.07
    assert slots.preset_label("jester-0.5").startswith(config.profiles()["jester-0.5"]["title"])
    onboard.save_values("slots.planner", {"thinking": "low"})                 # changed again: your own mix, so it can be chosen again
    assert slots.current_preset(config.load()) == "Custom"
    cfg = config.load(slots.use_preset(config.load(), "jester-0.5"))
    assert slots.current_preset(cfg) == "jester-0.5"
    assert slots.current_preset(config.load(slots.use_preset(cfg, "instant"))) == "instant"


def test_data_routes_include_fallback_and_separate_audio():
    cfg = config.load(profile="local-free")
    cfg.roles["stt"] = ["local:tiny", "openrouter:voice"]
    cfg.browser["research_model"] = "hosted:research"
    cfg.limits.update(max_cost_usd=0, no_task_limit=False)
    cfg.providers["ollama"]["base_url"] = "http://[::1]:11434/v1"
    summary = slots.data_routes(cfg)
    assert "Screen and instructions · local server" in summary
    assert "Speech · local decoder → external or unverified" in summary
    assert "Research overrides · external or unverified" in summary
    assert "Free models only" in summary
    cfg.providers["ollama"]["base_url"] = "https://private-server.invalid/secret-path"
    cfg.roles["stt"] = []
    summary = slots.data_routes(cfg)
    assert "Speech · off" in summary and "local server" not in summary
    assert "private-server" not in summary and "secret-path" not in summary
    cfg.browser["research_model"] = "incomplete"
    assert "invalid model reference" in slots.data_routes(cfg)
