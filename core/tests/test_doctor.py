import httpx

from jester_core import config, doctor, models
from jester_core.providers.openai_compat import OpenAICompatProvider
from jester_core.providers.router import Router


def test_doctor_reports_missing_keys_and_working_models(monkeypatch):
    monkeypatch.setenv("MYSRV_KEY", "mysrv-secret-123456789")
    seen = []

    def handler(r):
        seen.append(r)
        body = r.read().decode()
        text = "red" if "image_url" in body else "ok"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    cfg = config.load(overrides={
        "roles": {"actor": ["groq:x", "mysrv:vl-model"]},
        "providers": {"mysrv": {"kind": "openai", "base_url": "http://srv/v1", "key_env": "MYSRV_KEY",
                                "models": [{"id": "vl-model", "vision": True}]}}})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    router = Router(cfg, providers={"mysrv": OpenAICompatProvider("mysrv", base_url="http://srv/v1",
                                                                  api_key="mysrv-secret-123456789", client=client)})
    res = doctor.run(cfg, router=router)
    assert [c.status for c in res] == ["skip", "ok"]
    assert res[0].key == "missing" and "GROQ_API_KEY" in res[0].detail
    assert res[1].key == "environment" and "sees images" in res[1].detail
    assert len(seen) == 2
    assert all("mysrv-secret" not in repr(c) for c in res)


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
