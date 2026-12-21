import pytest


@pytest.fixture(autouse=True)
def offline_model_list(monkeypatch, tmp_path):
    """Tests never fetch OpenRouter's model list; reasoning settings fall back to the generic ones."""
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "jester-home"))  # task list, spending, logs: never the real ones
    import jester_core.reasoning as r

    def offline():
        raise OSError("no network in tests")
    r.reset()
    monkeypatch.setattr(r, "fetcher", offline)
    monkeypatch.setattr(r, "_cache_file", lambda: __import__("pathlib").Path("/nonexistent/jester-models.json"))
    from jester_core.onboard import KEY_PREFIXES  # a session-only key goes into os.environ: put it back after
    for _, name in KEY_PREFIXES:
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    import jester_core.picks as p
    monkeypatch.setattr(p, "_speed_file", lambda: tmp_path / "openrouter-speed.json")
