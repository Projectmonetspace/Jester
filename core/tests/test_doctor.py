import httpx

from jester_core import config, doctor, models
from jester_core.providers.openai_compat import OpenAICompatProvider
from jester_core.providers.router import Router


def _mysrv_cfg(monkeypatch, handler, coords="norm1000"):
    monkeypatch.setenv("MYSRV_KEY", "mysrv-secret-123456789")
    cfg = config.load(overrides={
        "roles": {"planner": ["groq:x", "mysrv:vl-model"], "grounder": ["mysrv:vl-model"]},
        "providers": {"mysrv": {"kind": "openai", "base_url": "http://srv/v1", "key_env": "MYSRV_KEY",
                                "models": [{"id": "vl-model", "vision": True, "coords": coords}]}}})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    router = Router(cfg, providers={"mysrv": OpenAICompatProvider("mysrv", base_url="http://srv/v1",
                                                                  api_key="mysrv-secret-123456789", client=client)})
    return cfg, router


def _reply(text, served_by=None):
    body = {"choices": [{"message": {"content": text}}]}
    if served_by:
        body["provider"] = served_by
    return httpx.Response(200, json=body)


def smart_handler(seen, coord_reply='{"x": 720, "y": 310}'):
    def handler(r):
        seen.append(r)
        body = r.read().decode()
        if "red dot" in body:
            return _reply(coord_reply, "Sail Research")
        if "image_url" in body:
            return _reply("red", "Sail Research")
        if "send the email" in body:
            return _reply('{"element": 3}', "Sail Research")
        return _reply("ok", "Sail Research")
    return handler


def test_doctor_checks_keys_vision_coords_choice_and_host(monkeypatch):
    seen = []
    cfg, router = _mysrv_cfg(monkeypatch, smart_handler(seen))
    res = {c.ref: c for c in doctor.run(cfg, profile="instant", router=router)}
    assert res["groq:x"].status == "skip" and "GROQ_API_KEY" in res["groq:x"].detail
    assert res["openrouter:deepseek/deepseek-v4.1-flash-1214"].status == "skip"  # no key
    c = res["mysrv:vl-model"]
    assert c.status == "ok", c.detail
    assert c.roles == ["planner", "grounder"] and c.key == "environment"
    assert "sees images" in c.detail and c.coords.startswith("ok") and c.choice.startswith("ok")
    assert c.served_by == "Sail Research"
    assert len(seen) == 4  # ping, image, dot, element choice
    assert all("mysrv-secret" not in repr(x) for x in res.values())


def test_doctor_spots_wrong_coordinate_convention(monkeypatch):
    # The model answers in 0..1000, but the catalogue entry claims pixels of the sent image.
    cfg, router = _mysrv_cfg(monkeypatch, smart_handler([], '{"x": 0.72, "y": 0.31}'), coords="norm1000")
    c = next(x for x in doctor.run(cfg, profile="instant", router=router) if x.ref == "mysrv:vl-model")
    assert c.status == "warn" and "norm1" in c.coords


def test_doctor_covers_every_profile_by_default():
    cfg = config.load()
    refs = {c.ref: c for c in doctor.targets(cfg)}
    assert {"openrouter:deepseek/deepseek-v4.1-flash-1214", "openrouter:deepseek/deepseek-v4.1-flash-1017",
            "openrouter:qwen/qwen4-35b-a3b", "ollama:qwen4:35b-a3b", "gemini:gemini-3.8-flash",
            "openrouter:google/gemini-3.8-flash"} <= set(refs)
    assert set(refs["openrouter:qwen/qwen4-35b-a3b"].roles) == {"planner", "grounder"}
    assert set(refs["gemini:gemini-3.8-flash"].profiles) == {"instant", "jester-0.5", "fast-cheap", "instant-free", "max-quality"}  # @free-flash + planner


def test_guess_convention():
    size = doctor.DOT_IMAGE
    assert doctor.guess_convention('{"x": 720, "y": 310}', size) == "norm1000"
    assert doctor.guess_convention('{"box_2d": [300, 710, 320, 730]}', size) == "norm1000_yx"
    assert doctor.guess_convention("(0.72, 0.31)", size) == "norm1"
    assert doctor.guess_convention("nothing", size) is None


def test_models_refresh_writes_cache(monkeypatch):
    monkeypatch.setenv("MYSRV_KEY", "k" * 12)
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [
        {"id": "new-vl", "architecture": {"input_modalities": ["text", "image"]}}]})))
    cfg = config.load(overrides={"providers": {"mysrv": {"kind": "openai", "base_url": "http://srv/v1", "key_env": "MYSRV_KEY"}}})
    router = Router(cfg, providers={"mysrv": OpenAICompatProvider("mysrv", base_url="http://srv/v1", client=client)})
    models.refresh(cfg, ["mysrv"], router=router)
    assert config.cache_path().is_file()
    cfg2 = config.load()
    assert cfg2.model_info("mysrv", "new-vl").vision is True
    assert any(r["model"] == "new-vl" for r in models.listing(cfg2, "mysrv"))


def test_model_info_priority_and_heuristics():
    cfg = config.load(overrides={"providers": {"ollama": {"models": [{"id": "ui-tars-1.5-7b", "coords": "norm1000"}]}}})
    assert cfg.model_info("ollama", "ui-tars-1.5-7b").coords == "norm1000"  # user config wins
    assert cfg.model_info("lmstudio", "ui-tars-1.5-7b").coords == "pixels_qwen_resized"
    assert cfg.model_info("openrouter", "z/model:free").free is True
    assert cfg.model_info("ollama", "anything").price_in == 0.0
    assert cfg.model_info("groq", "llama-3.3-70b").vision is False


def test_a_model_that_must_think_has_room_for_it_and_the_check_asks_as_the_work_does(monkeypatch):
    """Some models think unless told not to, others can't leave it out. With ten tokens the check got empty answers from both."""
    import json
    from jester_core import reasoning
    from jester_core.providers.router import THINKING_ROOM
    meta = {"can/stop": {"default_enabled": True, "supported_efforts": ["high", "none"]}, "must/think": {"mandatory": True, "supported_efforts": ["high", "low"]}}
    monkeypatch.setattr(reasoning, "model_meta", meta.get)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-1234567890")
    seen = []
    answers = smart_handler([])
    cfg = config.load(overrides={"roles": {"planner": ["openrouter:can/stop"], "grounder": ["openrouter:must/think"]}})
    client = httpx.Client(transport=httpx.MockTransport(lambda r: (seen.append(json.loads(r.content)), answers(r))[1]))
    router = Router(cfg, providers={"openrouter": OpenAICompatProvider("openrouter", base_url="http://srv/v1", api_key="k", client=client)})
    res = {c.ref: c for c in doctor.run(cfg, profile="instant", router=router) if c.ref in ("openrouter:can/stop", "openrouter:must/think")}
    assert [c.status for c in res.values()] == ["ok", "ok"], res
    for b in (b for b in seen if b["model"] in meta):
        if b["model"] == "can/stop":
            assert b["reasoning"] == {"effort": "none"} and b["max_tokens"] <= 200
        else:
            assert b["reasoning"]["effort"] == "low" and b["max_tokens"] > THINKING_ROOM
    # Your own limit for a job stays what you set.
    mine = config.load(overrides={"slots": {"planner": {"max_tokens": 500}}})
    info = mine.model_info("openrouter", "must/think")
    provider = OpenAICompatProvider("openrouter", base_url="http://srv/v1", api_key="k")
    assert Router(mine).request(info, provider, [], "planner", 900).max_tokens == 500
    assert Router(mine).request(info, provider, [], "grounder", 200).max_tokens == 200 + THINKING_ROOM
