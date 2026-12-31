import os

import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Every test gets its own config/log folder and no real API keys."""
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("JESTER_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    for k in list(os.environ):
        if k.endswith(("_API_KEY", "_TOKEN")) or k in ("HF_TOKEN", "GITHUB_TOKEN"):
            monkeypatch.delenv(k, raising=False)
    from jester_core.onboard import KEY_PREFIXES  # a session-only key goes into os.environ: put it back after
    for _, name in KEY_PREFIXES:
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    import jester_core.secrets as s
    monkeypatch.setattr(s, "_known", set())
    _offline_model_list(monkeypatch)
    _own_vault(monkeypatch)
    from jester_core import fastpath, sign_in
    monkeypatch.setattr(sign_in, "_mem", None)
    monkeypatch.setattr(sign_in, "_stamp", None)
    monkeypatch.setattr(fastpath, "MAC", False)              # the same answers on every machine; test_shortcuts.py has a Mac's
    yield tmp_path


def _own_vault(monkeypatch):
    """No test reaches this computer's keychain: files stay plain unless a test brings its own (see test_vault.py)."""
    from jester_core import vault

    def none(*_a):
        raise RuntimeError("no keychain in tests")
    for name, value in (("_keychain_get", none), ("_keychain_set", none), ("_key", None), ("_asked", False), ("_on", False), ("_off", False), ("_left", False)):
        monkeypatch.setattr(vault, name, value)


def _offline_model_list(monkeypatch):
    """Tests never fetch OpenRouter's model list; reasoning settings fall back to the generic ones."""
    from jester_core.providers import base, router
    monkeypatch.setattr(base, "_shared", None)                               # a client made with another test's fake network
    monkeypatch.setattr(router, "warm", lambda url: None)                    # nor opens a connection ahead of time
    import jester_core.reasoning as r

    def offline():
        raise OSError("no network in tests")
    r.reset()
    monkeypatch.setattr(r, "fetcher", offline)


@pytest.fixture
def no_keyring(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "keyring", None)
