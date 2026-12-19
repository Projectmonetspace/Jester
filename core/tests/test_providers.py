import json

import httpx
import pytest

from jester_core.providers.anthropic import AnthropicProvider
from jester_core.providers.base import AuthError, BadRequest, Image, Message, ProviderError, RateLimited, Request
from jester_core.providers.gemini import GeminiProvider
from jester_core.providers.openai_compat import OpenAICompatProvider

IMG = Image("aGVsbG8=", "image/jpeg", 10, 10)
REQ = Request([Message("system", "sys"), Message("user", "hi", [IMG])], "m1", json_mode=True)


def client(handler):
    seen = []

    def wrap(request: httpx.Request):
        seen.append(request)
        return handler(request)
    return httpx.Client(transport=httpx.MockTransport(wrap)), seen


def test_openai_request_and_response():
    c, seen = client(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": '{"action":"done"}'}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 8, "cost": 0.0012}}))
    p = OpenAICompatProvider("openrouter", base_url="https://x/v1", api_key="sk-or-secret", client=c)
    resp = p.complete(REQ)
    assert resp.text == '{"action":"done"}'
    assert (resp.usage.tokens_in, resp.usage.tokens_out, resp.usage.cost_usd) == (120, 8, 0.0012)
    r = seen[0]
    assert str(r.url) == "https://x/v1/chat/completions"
    assert r.headers["authorization"] == "Bearer sk-or-secret"
    body = json.loads(r.content)
    assert body["response_format"] == {"type": "json_object"}
    assert body["usage"] == {"include": True}
    parts = body["messages"][1]["content"]
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,aGVsbG8=")


def test_openai_no_key_sends_no_auth_header():
    c, seen = client(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}))
    OpenAICompatProvider("ollama", base_url="http://localhost:11434/v1", client=c).complete(REQ)
    assert "authorization" not in seen[0].headers


@pytest.mark.parametrize("status,exc", [(429, RateLimited), (401, AuthError), (403, AuthError),
                                        (400, BadRequest), (404, BadRequest), (500, ProviderError), (503, ProviderError)])
def test_status_mapping(status, exc):
    c, _ = client(lambda r: httpx.Response(status, headers={"retry-after": "7"}, text="nope"))
    with pytest.raises(exc) as e:
        OpenAICompatProvider("groq", base_url="https://x", api_key="gsk_abcdefghijklmnop", client=c).complete(REQ)
    if exc is RateLimited:
        assert e.value.retry_after == 7
    assert "gsk_abcdefghijklmnop" not in str(e.value)


def test_connection_error_is_provider_error():
    def boom(r):
        raise httpx.ConnectError("refused")
    c, _ = client(boom)
    with pytest.raises(ProviderError):
        OpenAICompatProvider("ollama", base_url="http://localhost:1", client=c).complete(REQ)


def test_openai_list_models_reads_vision_and_prices():
    c, _ = client(lambda r: httpx.Response(200, json={"data": [
        {"id": "a/b:free", "architecture": {"input_modalities": ["text", "image"]}, "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "c/d", "architecture": {"input_modalities": ["text"]}, "pricing": {"prompt": "0.000001", "completion": "0.000002"}}]}))
    models = OpenAICompatProvider("openrouter", base_url="https://x", client=c).list_models()
    assert models[0] == {"id": "a/b:free", "vision": True, "price_in": 0.0, "price_out": 0.0, "free": True}
    assert models[1]["vision"] is False and models[1]["price_in"] == pytest.approx(1.0)


def test_anthropic_request_and_response():
    c, seen = client(lambda r: httpx.Response(200, json={
        "content": [{"type": "text", "text": "hello"}], "usage": {"input_tokens": 50, "output_tokens": 3}}))
    p = AnthropicProvider("anthropic", base_url="https://api.anthropic.com", api_key="sk-ant-xyz123456", client=c)
    resp = p.complete(REQ)
    assert resp.text == "hello" and resp.usage.tokens_in == 50
    r = seen[0]
    assert str(r.url) == "https://api.anthropic.com/v1/messages"
    assert r.headers["x-api-key"] == "sk-ant-xyz123456" and r.headers["anthropic-version"]
    body = json.loads(r.content)
    assert body["system"] == "sys"
    assert [m["role"] for m in body["messages"]] == ["user"]
    assert any(part.get("type") == "image" for part in body["messages"][0]["content"])


def test_gemini_request_and_response():
    c, seen = client(lambda r: httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "answer"}]}}],
        "usageMetadata": {"promptTokenCount": 70, "candidatesTokenCount": 5, "thoughtsTokenCount": 10}}))
    p = GeminiProvider("gemini", base_url="https://g/v1beta", api_key="AIzaSecretKey1234567890", client=c)
    resp = p.complete(REQ)
    assert resp.text == "answer"
    assert resp.usage.tokens_in == 70 and resp.usage.tokens_out == 15
    r = seen[0]
    assert str(r.url) == "https://g/v1beta/models/m1:generateContent"
    assert "key=" not in str(r.url) and r.headers["x-goog-api-key"] == "AIzaSecretKey1234567890"
    body = json.loads(r.content)
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "image/jpeg"


def test_gemini_blocked_prompt_is_an_error():
    c, _ = client(lambda r: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(ProviderError):
        GeminiProvider("gemini", base_url="https://g", api_key="k" * 10, client=c).complete(REQ)
