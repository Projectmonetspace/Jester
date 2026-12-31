"""Ollama's own chat API: Jester says how long a question may be, instead of losing the beginning of it."""
import base64
import json

import httpx
import pytest

from jester_core import config
from jester_core.providers.base import BadRequest, Image, Message, ProviderError, Request
from jester_core.providers.ollama import MOST, ROOM, OllamaProvider
from jester_core.providers.router import Router, build_provider


class Server:
    """An Ollama that counts words as tokens. [limit]: what the model itself can take."""

    def __init__(self, limit=MOST, thinks=True, here=True):
        self.limit, self.thinks, self.here, self.asked = limit, thinks, here, []

    def __call__(self, req):
        body = json.loads(req.content)
        self.asked.append((req.url.path, body))
        if req.url.path == "/v1/chat/completions":
            return httpx.Response(200, json={"model": body["model"], "choices": [{"message": {"content": "old way"}}], "usage": {}})
        if not self.here:
            return httpx.Response(404, text="404 page not found")
        if body["model"] == "missing":
            return httpx.Response(404, json={"error": "model 'missing' not found"})
        if body.get("think") and not self.thinks:
            return httpx.Response(400, json={"error": f'"{body["model"]}" does not support thinking'})
        n, room = sum(len(m["content"].split()) for m in body["messages"]), min(body["options"]["num_ctx"], self.limit)
        if n > room:
            assert body["truncate"] is False
            return httpx.Response(400, json={"error": f"request ({n} tokens) exceeds the available context size ({room} tokens), try increasing it"})
        lines = [{"message": {"content": w}, "done": False} for w in ("All ", "read")]
        end = {"model": body["model"], "message": {"content": ""}, "done": True, "prompt_eval_count": n, "eval_count": 2}
        got = [*lines, end] if body["stream"] else [{**end, "message": {"content": "All read"}}]
        return httpx.Response(200, text="".join(json.dumps(x) + "\n" for x in got))


def make(server):
    return OllamaProvider("ollama", base_url="http://localhost:11434/v1", client=httpx.Client(transport=httpx.MockTransport(server)))


def ask(words=5, model="m", **kw):
    return Request([Message("system", "rules"), Message("user", "w " * words)], model, max_tokens=100, **kw)


def test_the_length_is_said_and_grows_when_it_must():
    s = Server()
    p = make(s)
    r = p.complete(ask(json_mode=True, extra_body={"think": False}))
    path, body = s.asked[0]
    assert (path, r.text, r.usage.tokens_in, r.usage.tokens_out) == ("/api/chat", "All read", 6, 2)
    assert body["options"] == {"num_ctx": ROOM, "num_predict": 100, "temperature": 0.2}
    assert body["truncate"] is False and body["think"] is False and body["format"] == "json"
    assert p.complete(ask(20_000)).text == "All read"                 # refused once, then with room for it
    assert [b["options"]["num_ctx"] for _, b in s.asked[1:]] == [ROOM, 32768]
    p.complete(ask())
    assert s.asked[-1][1]["options"]["num_ctx"] == 32768                # the model isn't loaded again for a short one
    p.complete(ask(model="other"))
    assert s.asked[-1][1]["options"]["num_ctx"] == ROOM


def test_a_full_question_gets_room_for_the_next_answer():
    s = Server()
    p = make(s)
    p.complete(ask(ROOM - 50))
    p.complete(ask())
    assert [b["options"]["num_ctx"] for _, b in s.asked] == [ROOM, ROOM * 2]


def test_too_long_for_the_model_is_said_and_never_cut():
    s = Server(limit=4096)
    with pytest.raises(BadRequest, match="too long for m"):
        make(s).complete(ask(9000))
    assert all(b["truncate"] is False for _, b in s.asked) and len(s.asked) < 8


def test_in_pieces_and_pictures():
    s = Server()
    p = make(s)
    got, gen = [], p.stream(ask(20_000))
    try:
        while True:
            got.append(next(gen))
    except StopIteration as e:
        done = e.value
    assert got == ["All ", "read"] and done.text == "All read" and done.usage.tokens_in == 20_001 and done.ttft_ms is not None
    pic = base64.b64encode(b"x").decode()
    p.complete(Request([Message("user", "look", images=[Image(pic, "image/png")])], "m"))
    assert s.asked[-1][1]["messages"] == [{"role": "user", "content": "look", "images": [pic]}]


def test_an_answer_that_breaks_off_is_no_answer():
    p = OllamaProvider("ollama", base_url="http://localhost:11434/v1", client=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, text='{"message": {"content": "Half"}, "done": false}\n'))))
    with pytest.raises(ProviderError, match="broke off"):
        p.complete(ask())


def test_a_model_that_cannot_think_is_asked_without_it():
    s = Server(thinks=False)
    req = ask(extra_body={"think": True})
    assert make(s).complete(req).text == "All read"
    assert "think" not in s.asked[-1][1] and req.extra_body == {"think": True}


@pytest.mark.parametrize("says", ['{"choices": [{"message": {"content": "x"}}]}', 'data: {"choices": []}', "<html>Hello</html>"])
def test_a_server_that_answers_every_address_is_asked_the_usual_way(says):
    s = Server()
    p = make(lambda r: s(r) if r.url.path.startswith("/v1") else httpx.Response(200, text=says))
    assert p.complete(ask()).text == "old way" and not p.native


def test_another_server_at_that_address_is_asked_the_usual_way():
    s = Server(here=False)
    p = make(s)
    assert p.complete(ask(extra_body={"think": False})).text == "old way" == p.complete(ask()).text
    assert [path for path, _ in s.asked] == ["/api/chat", "/v1/chat/completions", "/v1/chat/completions"]
    assert s.asked[1][1]["reasoning_effort"] == "none" and "think" not in s.asked[1][1]
    s = Server()
    p = make(s)
    with pytest.raises(BadRequest, match="not found"):                # a model that isn't there is no other server
        p.complete(ask(model="missing"))
    assert p.native and len(s.asked) == 1


def test_only_ollama_and_with_patience():
    cfg = config.load(None)
    p = build_provider(cfg, "ollama")
    assert isinstance(p, OllamaProvider) and p.timeout_s == 300
    r = Router(cfg)
    try:
        assert r._extra(cfg.model_info("ollama", "qwen3-vl:8b")) == {"think": False}
    finally:
        r.close()
