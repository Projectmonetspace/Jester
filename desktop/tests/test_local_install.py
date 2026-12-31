import hashlib
import json
import threading
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from jester_core import config
from jester_desktop import capacity, local_install as setup


@pytest.fixture
def cfg(monkeypatch, tmp_path):
    monkeypatch.setenv("JESTER_HOME", str(tmp_path))
    monkeypatch.setenv("JESTER_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setattr(capacity, "memory", lambda: (8 * capacity.GIB, 6 * capacity.GIB))
    monkeypatch.setattr(capacity, "logical_processors", lambda: 4)
    monkeypatch.setattr(capacity, "processor", lambda: "Modern")
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    monkeypatch.setattr(setup.shutil, "disk_usage", lambda _: SimpleNamespace(free=10 * capacity.GIB))
    monkeypatch.setattr(setup, "SMALL", replace(setup.SMALL, digest=hashlib.sha256(b"release").hexdigest()))
    return config.load()


class Server:
    installed = False
    change = ""

    def __init__(self):
        self.calls = []
        self.cancel = threading.Event()

    def __call__(self, request):
        name = request.url.path.split("/")[-1]
        self.calls.append(name)
        assert "authorization" not in request.headers
        if name == setup.SMALL.tag:
            assert request.url.host == "registry.ollama.ai"
            return httpx.Response(200, content=b"release" if self.change != "registry" else b"changed")
        assert request.url.host == "127.0.0.1"
        if self.change == "redirect":
            return httpx.Response(302, headers={"location": "https://remote.invalid"})
        if name == "tags":
            digest = "wrong" if self.change == "bad" else setup.SMALL.digest
            return httpx.Response(200, json={"models": [{"name": setup.SMALL.name, "digest": digest}] if self.installed else []})
        args = json.loads(request.content)
        assert args["model"] == setup.SMALL.name
        if name == "pull":
            self.installed = self.change != "missing"
            if self.change == "cancel":
                self.cancel.set()
            if self.change == "partial":
                return httpx.Response(200, content=b'{"completed":100}\n')
            return httpx.Response(200, content=b'{"completed":100}\n{"status":"success"}\n')
        assert name == "generate" and args["prompt"] == "Reply only with OK." and args["keep_alive"] == 0
        return httpx.Response(200, json={"model": setup.SMALL.name, "done": True,
                                        "response": "OK" if self.change != "probe" else "No"})

    def run(self, cfg):
        return setup.install(cfg, setup.SMALL, self.cancel, lambda _: None)


@pytest.fixture
def server(monkeypatch):
    server = Server()
    init = httpx.Client.__init__

    def mocked(self, *args, **kw):
        kw["transport"] = httpx.MockTransport(server)
        return init(self, *args, **kw)
    monkeypatch.setattr(httpx.Client, "__init__", mocked)
    return server


def test_download_test_then_separately_apply(cfg, server):
    assert setup.recommend(cfg) == setup.SMALL
    assert server.run(cfg) >= 0
    assert server.calls == ["tags", "1.7b", "tags", "pull", "tags", "generate"]
    assert config.load().roles == cfg.roles
    server.calls.clear()
    assert server.run(cfg) >= 0
    assert server.calls == ["tags", "tags", "generate"]  # existing copy works offline
    updated = config.load(setup.use_for_screen(cfg, setup.SMALL))
    assert updated.chain("planner") == [("ollama", "qwen3:1.7b")]
    for role in ("chooser", "chooser_vision", "grounder"):
        assert updated.chain(role) == []
    assert updated.chain("stt") == cfg.chain("stt")


@pytest.mark.parametrize("case", ["registry", "existing", "bad", "missing", "probe", "partial", "cancel", "redirect"])
def test_untrusted_or_incomplete_result(cfg, server, case):
    server.installed = case == "existing"
    server.change = "bad" if server.installed else case
    with pytest.raises(setup.SetupError):
        server.run(cfg)
    if case != "probe":
        assert "generate" not in server.calls
    if case in ("registry", "existing", "redirect"):
        assert "pull" not in server.calls
    assert config.load().roles == cfg.roles


@pytest.mark.parametrize("case", ["remote", "ram", "charge", "pentium", "ceiling", "space", "key"])
def test_no_download_if_unavailable(cfg, server, monkeypatch, case):
    if case == "remote":
        cfg.providers["ollama"]["base_url"] = "http://localhost:11434@other.example/v1"
    if case == "key":
        cfg.providers["ollama"]["key_env"] = "CUSTOM"
    if case == "ram":
        monkeypatch.setattr(capacity, "memory", lambda: (8 * capacity.GIB, capacity.GIB))
    if case == "charge":
        monkeypatch.setattr(capacity, "battery_percent", lambda: 15)
    if case == "pentium":
        monkeypatch.setattr(capacity, "processor", lambda: "Intel Pentium")
    if case == "ceiling":
        cfg.browser["capacity"] = "economy"
    if case == "space":
        monkeypatch.setattr(setup.shutil, "disk_usage", lambda _: SimpleNamespace(free=1024))
    with pytest.raises(setup.SetupError):
        server.run(cfg)
    assert server.calls == (["tags"] if case == "space" else [])


def test_a_model_that_sees_is_shown_a_picture_and_finds_spots(cfg, server, monkeypatch):
    import base64
    import io

    from PIL import Image
    assert Image.open(io.BytesIO(base64.b64decode(setup.RED))).convert("RGB").getpixel((9, 9))[0] > 200
    monkeypatch.setattr(capacity, "memory", lambda: (32 * capacity.GIB, 13 * capacity.GIB))
    monkeypatch.setattr(capacity, "logical_processors", lambda: 16)
    monkeypatch.setattr(setup, "SEES_8B", replace(setup.SEES_8B, digest=hashlib.sha256(b"release").hexdigest()))
    m, asked = setup.SEES_8B, []

    def serve(request):
        path = request.url.path
        asked.append(path)
        if request.url.host == "registry.ollama.ai":
            assert path == "/v2/library/qwen3-vl/manifests/8b-instruct"
            return httpx.Response(200, content=b"release")
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m.name, "digest": m.digest}] if "/api/pull" in asked else []})
        if path == "/api/pull":
            return httpx.Response(200, content=b'{"status":"success"}\n')
        body = json.loads(request.content)
        assert body["images"] == [setup.RED] and body["model"] == "qwen3-vl:8b-instruct"
        return httpx.Response(200, json={"model": m.name, "done": True, "response": answer})
    monkeypatch.setattr(Server, "__call__", lambda self, r: serve(r))
    answer = "Red."
    assert setup.install(cfg, m, threading.Event(), lambda _: None) >= 0
    answer = "Blue"
    with pytest.raises(setup.SetupError, match="did not pass"):
        setup.install(cfg, m, threading.Event(), lambda _: None)
    updated = config.load(setup.use_for_screen(cfg, m))
    assert updated.chain("planner") == updated.chain("grounder") == [("ollama", "qwen3-vl:8b-instruct")]
    monkeypatch.setattr(capacity, "memory", lambda: (32 * capacity.GIB, 11 * capacity.GIB))
    with pytest.raises(setup.SetupError, match="memory"):
        setup.recommend(cfg, m)
