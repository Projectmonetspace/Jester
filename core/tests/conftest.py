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
    yield tmp_path


def _offline_model_list(monkeypatch):
    """Tests never fetch OpenRouter's model list; reasoning settings fall back to the generic ones."""
    import jester_core.reasoning as r

    def offline():
        raise OSError("no network in tests")
    r.reset()
    monkeypatch.setattr(r, "fetcher", offline)


@pytest.fixture
def no_keyring(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "keyring", None)
