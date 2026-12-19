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
    import jester_core.secrets as s
    monkeypatch.setattr(s, "_known", set())
    yield tmp_path


@pytest.fixture
def no_keyring(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "keyring", None)
