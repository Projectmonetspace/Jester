"""First-run setup helpers: key detection and storage, writing chosen models into config.toml."""
from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

import pytest
from jester_core import config as jconfig
from jester_core import onboard
from jester_core.secrets import get_secret, redact


def test_detect_key():
    assert onboard.detect_key("  sk-or-v1-abc ") == "OPENROUTER_API_KEY"
    assert onboard.detect_key("AIzaSyXXXX") == "GEMINI_API_KEY"
    assert onboard.detect_key("gsk_123") == "GROQ_API_KEY"
    assert onboard.detect_key("hello") is None


def test_without_a_keychain_a_key_stays_in_memory_not_on_disk(no_keyring, tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert onboard.save_key("OPENROUTER_API_KEY", " sk-or-v1-0123456789abcdef ") == "session"
    assert get_secret("OPENROUTER_API_KEY") == "sk-or-v1-0123456789abcdef"
    assert not (onboard.config_dir() / ".env").exists()


def test_save_key_to_a_private_env_file_only_when_asked(no_keyring, tmp_path):
    where = onboard.save_key("OPENROUTER_API_KEY", " sk-or-v1-0123456789abcdef ", store="file")
    assert where.endswith(".env")
    assert get_secret("OPENROUTER_API_KEY") == "sk-or-v1-0123456789abcdef"
    onboard.save_key("OPENROUTER_API_KEY", "sk-or-v1-replacedreplaced", store="file")  # replaces, no duplicate
    text = Path(where).read_text(encoding="utf-8")
    assert text.count("OPENROUTER_API_KEY=") == 1 and "replacedreplaced" in text
    if sys.platform != "win32":
        assert oct(os.stat(where).st_mode & 0o777) == "0o600"
    assert "replacedreplaced" not in redact("key sk-or-v1-replacedreplaced")


def test_save_key_uses_the_keychain_when_it_works(monkeypatch):
    store = {}

    class FakeKeyring:
        @staticmethod
        def set_password(svc, name, value):
            store[(svc, name)] = value

        @staticmethod
        def get_password(svc, name):
            return store.get((svc, name))
    monkeypatch.setitem(sys.modules, "keyring", FakeKeyring)
    assert onboard.save_key("GEMINI_API_KEY", "AIza-test-key-123456") == "keychain"
    assert store[("jester", "GEMINI_API_KEY")] == "AIza-test-key-123456"


def test_keys_in_the_env_file_move_to_the_keychain(monkeypatch):
    store = {}

    class FakeKeyring:
        @staticmethod
        def set_password(svc, name, value):
            store[(svc, name)] = value

        @staticmethod
        def get_password(svc, name):
            return store.get((svc, name))
    path = onboard.config_dir() / ".env"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# mine\nOPENROUTER_API_KEY=sk-or-v1-movemovemove123\nJESTER_THEME=dark\n", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "keyring", FakeKeyring)
    assert onboard.migrate_file_keys() == ["OPENROUTER_API_KEY"]
    assert store[("jester", "OPENROUTER_API_KEY")] == "sk-or-v1-movemovemove123"
    text = path.read_text(encoding="utf-8")
    assert "sk-or-v1" not in text and "JESTER_THEME=dark" in text
    path.write_text("GEMINI_API_KEY=AIza-only-key-1234567890\n", encoding="utf-8")
    assert onboard.migrate_file_keys() == ["GEMINI_API_KEY"] and not path.exists()
    assert onboard.migrate_file_keys() == []


def test_save_key_rejects_junk(no_keyring):
    with pytest.raises(ValueError):
        onboard.save_key("OPENROUTER_API_KEY", "  ")
    with pytest.raises(ValueError):
        onboard.save_key("OPENROUTER_API_KEY", "a\nb")


ROLES = {"planner": ["openrouter:qwen/qwen4-35b-a3b", "gemini:@free-flash"]}


def test_save_roles_creates_the_file(tmp_path):
    p = onboard.save_roles(ROLES, tmp_path / "c.toml")
    assert tomllib.loads(p.read_text())["roles"] == ROLES


def test_save_roles_keeps_the_template_comments(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text(jconfig.EXAMPLE_TOML)
    onboard.save_roles(ROLES, p)
    text = p.read_text()
    assert "# [roles]" in text and "max_cost_usd = 0.05    # per task" in text
    doc = tomllib.loads(text)
    assert doc["roles"] == ROLES and doc["limits"]["max_steps"] == 40
    assert jconfig.load(p).roles["planner"] == ROLES["planner"]


def test_save_roles_replaces_a_multiline_entry_and_keeps_others(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('profile = "fast-cheap"\n[roles]\nplanner = [\n  "openrouter:a/b",  # first\n  "openrouter:c/d",\n]\n'
                 'grounder = ["ollama:qwen4:35b-a3b"]\n\n[limits]\nmax_steps = 12\n')
    onboard.save_roles(ROLES, p)
    onboard.save_roles(ROLES, p)  # idempotent
    doc = tomllib.loads(p.read_text())
    assert doc["roles"] == {**ROLES, "grounder": ["ollama:qwen4:35b-a3b"]} and doc["limits"]["max_steps"] == 12
    assert p.read_text().count("planner =") == 1


def test_save_roles_adds_a_grounder(tmp_path):
    p = onboard.save_roles(ROLES, tmp_path / "c.toml")
    onboard.save_roles({"grounder": ["openrouter:x/y:free"]}, p)
    assert tomllib.loads(p.read_text())["roles"]["grounder"] == ["openrouter:x/y:free"]


def test_needs_setup_until_a_key_exists(monkeypatch):
    cfg = jconfig.load()
    assert onboard.needs_setup(cfg)
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-something-long")
    assert onboard.usable_planner(cfg) == "gemini:" + cfg.resolve_model("gemini", "@free-flash")
    assert not onboard.needs_setup(jconfig.load(profile="local-free"))


def test_current_choice(tmp_path):
    p = onboard.save_roles(ROLES, tmp_path / "c.toml")
    assert onboard.current_choice(jconfig.load(p)) == "qwen/qwen4-35b-a3b"


def test_choosing_the_default_removes_the_override(tmp_path):
    p = onboard.save_roles({**ROLES, "grounder": ["openrouter:x/y:free"]}, tmp_path / "c.toml")
    roles = onboard.roles_to_save("deepseek/deepseek-v4.1-flash-1214")
    assert roles == {"planner": None, "grounder": None}
    onboard.save_roles(roles, p)
    assert "roles" not in tomllib.loads(p.read_text()) or not tomllib.loads(p.read_text())["roles"]
    cfg = jconfig.load(p)
    assert cfg.roles["planner"][0] == "openrouter:deepseek/deepseek-v4.1-flash-1214"


def test_choosing_a_free_model_without_credits_sets_both_roles():
    roles = onboard.roles_to_save("google/gemma-4-31b-it:free", has_credits=False)
    assert roles["planner"][0] == roles["grounder"][0] == "openrouter:google/gemma-4-31b-it:free"
