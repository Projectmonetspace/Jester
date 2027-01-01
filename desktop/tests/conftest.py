import pytest


@pytest.fixture(autouse=True)
def offline_model_list(monkeypatch, tmp_path):
    """Tests never fetch OpenRouter's model list; reasoning settings fall back to the generic ones."""
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "jester-home"))  # task list, spending, logs: never the real ones
    from jester_core import vault                                            # nor its keychain: files stay plain in tests

    def none(*_a):
        raise RuntimeError("no keychain in tests")
    for name, value in (("_keychain_get", none), ("_keychain_set", none), ("_key", None), ("_asked", False), ("_on", False), ("_off", False), ("_left", False)):
        monkeypatch.setattr(vault, name, value)
    from jester_desktop import agent_home
    monkeypatch.setattr(agent_home, "_keychain", none)
    from jester_core import sign_in
    monkeypatch.setattr(sign_in, "_mem", None)
    monkeypatch.setattr(sign_in, "_stamp", None)
    from jester_core.providers import base, router
    monkeypatch.setattr(base, "_shared", None)                               # a client made with another test's fake network
    monkeypatch.setattr(router, "warm", lambda url: None)                    # nor opens a connection ahead of time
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


@pytest.fixture(autouse=True)
def no_changes_left_behind():
    """A settings window that a test leaves open with changes would ask about them when a later test quits the app, and wait for ever."""
    yield
    import sys
    if (widgets := sys.modules.get("PySide6.QtWidgets")) and widgets.QApplication.instance():
        for w in widgets.QApplication.topLevelWidgets():
            if (edits := getattr(w, "edits", None)) is not None:
                edits.pending.clear()
