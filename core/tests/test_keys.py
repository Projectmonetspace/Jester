"""Several API keys at once: one per provider, each sent only to its own provider; upgrades keep what was saved."""
from __future__ import annotations

import sys
import types

import httpx
import pytest
from jester_core import config, keys, onboard, slots
from jester_core.secrets import get_secret

OR, GROQ = "sk-or-v1-" + "a" * 40, "gsk_" + "b" * 40


@pytest.fixture
def keychain(monkeypatch):
    """A working OS keychain, in memory."""
    store: dict[tuple[str, str], str] = {}
    m = types.ModuleType("keyring")
    m.set_password = lambda s, n, v: store.__setitem__((s, n), v)
    m.get_password = lambda s, n: store.get((s, n))
    m.delete_password = lambda s, n: store.pop((s, n))
    monkeypatch.setitem(sys.modules, "keyring", m)
    monkeypatch.setattr(keys, "_session", set())
    return store


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_second_key_does_not_replace_the_first(keychain):
    cfg = config.load()
    assert keys.save(cfg, "openrouter", OR) == "keychain" and keys.save(cfg, "groq", GROQ) == "keychain"
    assert get_secret("OPENROUTER_API_KEY") == OR and get_secret("GROQ_API_KEY") == GROQ
    main, _ = keys.rows(cfg)
    by = {r.id: r for r in main}
    assert by["openrouter"].status == "key saved (…aaaa, keychain)" and by["groq"].last4 == "bbbb"
    assert by["gemini"].status == "no key" and by["ollama"].status == "no key needed"
    assert [r.id for r in main] == list(keys.MAIN)


def test_the_key_saved_by_the_current_release_is_still_there(keychain):
    """v0.6.1 kept the key in the keychain as jester / OPENROUTER_API_KEY: same place, nothing to move."""
    keychain[("jester", "OPENROUTER_API_KEY")] = OR
    cfg = config.load()
    assert slots.now(cfg, "planner").ref.startswith("openrouter:")
    keys.save(cfg, "groq", GROQ)
    assert keychain[("jester", "OPENROUTER_API_KEY")] == OR


def test_a_key_in_the_old_file_moves_to_the_keychain(keychain):
    onboard._save_to_file("OPENROUTER_API_KEY", OR)
    assert onboard.migrate_file_keys() == ["OPENROUTER_API_KEY"] and get_secret("OPENROUTER_API_KEY") == OR


def test_the_old_config_still_loads_and_keeps_its_models(keychain):
    keychain[("jester", "OPENROUTER_API_KEY")] = OR
    p = config.default_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('profile = "instant"\n\n[roles]\nplanner = ["openrouter:qwen/qwen4-35b-a3b", '
                 '"openrouter:deepseek/deepseek-v4.1-flash-1214"]\n\n[voice]\nspeak = "always"\n')
    cfg = config.load()
    assert slots.now(cfg, "planner").ref == "openrouter:qwen/qwen4-35b-a3b" and cfg.voice["speak"] == "always"
    assert slots.now(cfg, "clicker").ref == "" and slots.now(cfg, "stt").ref      # Instant has one model for every step


def test_prefix_suggests_only_when_it_is_certain():
    cfg = config.load()
    assert keys.suggest(cfg, OR) == "openrouter" and keys.suggest(cfg, "sk-ant-api03-x") == "anthropic"
    assert keys.suggest(cfg, "sk-proj-x") == "openai"
    assert keys.suggest(cfg, "sk-1234") == "" and keys.suggest(cfg, "sk_abc") == ""     # DeepSeek? OpenAI? Sarvam?


@pytest.mark.parametrize("pid,host", [("openrouter", "openrouter.ai"), ("groq", "api.groq.com"),
                                      ("sarvam", "api.sarvam.ai"), ("anthropic", "api.anthropic.com"),
                                      ("gemini", "generativelanguage.googleapis.com"), ("deepseek", "api.deepseek.com")])
def test_a_key_goes_to_its_own_provider_only(keychain, pid, host):
    cfg = config.load()
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(400 if pid == "sarvam" else 200, json={"data": {} if pid == "openrouter" else []})
    keys.save(cfg, pid, "secret-" + "k" * 20)
    ok, said = keys.test(cfg, pid, client(handler))[:2]
    assert ok, said
    assert {r.url.host for r in seen} == {host} and "secret-" not in str(seen[0].url)
    assert not any("completions" in r.url.path for r in seen)


def test_a_refused_key_says_so(keychain):
    cfg = config.load()
    keys.save(cfg, "sarvam", "x" * 20)
    keys.save(cfg, "groq", GROQ)
    refuse = client(lambda r: httpx.Response(403, json={"error": {"code": "invalid_api_key_error"}}))
    assert keys.test(cfg, "sarvam", refuse)[:3] == (False, "Sarvam refused this key.", True)
    assert keys.test(cfg, "groq", refuse)[0] is False
    assert keys.test(cfg, "openai", refuse)[:2] == (False, "No key saved.")


def test_removing_a_key_leaves_the_others(keychain):
    cfg = config.load()
    keys.save(cfg, "openrouter", OR)
    keys.save(cfg, "groq", GROQ)
    assert "planner" in keys.row(cfg, "openrouter").uses
    assert keys.remove(cfg, "openrouter") == ""
    assert get_secret("OPENROUTER_API_KEY") is None and get_secret("GROQ_API_KEY") == GROQ


def test_a_key_from_the_environment_is_not_ours_to_delete(keychain, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", GROQ)
    assert "GROQ_API_KEY" in keys.remove(config.load(), "groq")


def test_without_a_keychain_it_lasts_for_the_session(no_keyring, monkeypatch):
    monkeypatch.setattr(keys, "_session", set())
    cfg = config.load()
    assert keys.save(cfg, "groq", GROQ) == "session"
    assert "this session only" in keys.row(cfg, "groq").status
    assert keys.remove(cfg, "groq") == "" and get_secret("GROQ_API_KEY") is None


def test_your_own_provider(keychain):
    cfg = config.load()
    pid, path = keys.add_custom(cfg, "My Server", "https://llm.example.com/v1/", "key-" + "z" * 20)
    cfg = config.load(path)
    assert "z" * 20 not in path.read_text()               # the key is never in the config file
    r = keys.row(cfg, pid)
    assert (pid, r.name, r.custom, r.last4) == ("custom-my-server", "My Server", True, "zzzz")
    cfg = config.load(slots.choose(cfg, "planner", f"{pid}:some-model"))
    assert slots.now(cfg, "planner").ref == f"{pid}:some-model" and "planner" in keys.row(cfg, pid).uses
    path = keys.remove_custom(cfg, pid)
    assert "custom-my-server]" not in path.read_text() and not any("MY_SERVER" in n for _, n in keychain)


@pytest.mark.parametrize("url", ["http://llm.example.com/v1", "ftp://x/v1", "llm.example.com", "https://u:p@x.com/v1", ""])
def test_an_unsafe_address_is_refused(url):
    with pytest.raises(ValueError):
        keys.check_url(url)


def test_a_local_server_may_use_http():
    assert keys.check_url("http://localhost:8080/v1/") == "http://localhost:8080/v1"
    assert keys.check_url("https://x.com/v1/chat/completions") == "https://x.com/v1"


def test_your_own_server_without_a_key_is_ready_and_free(keychain):
    pid, path = keys.add_custom(config.load(), "Home box", "http://localhost:8000/v1")
    cfg = config.load(slots.choose(config.load(path), "planner", f"{pid}:m1"))
    assert onboard.usable_planner(cfg) == f"{pid}:m1" and cfg.model_info(pid, "m1").free
    # with a key somebody may send a bill: the price stays unknown, and the high rate counts
    paid, path = keys.add_custom(cfg, "Paid box", "https://llm.example.com/v1", "key-" + "z" * 20)
    assert not config.load(path).model_info(paid, "m1").free
