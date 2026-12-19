import os

import pytest

from jester_desktop.cli import main


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JESTER_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for k in list(os.environ):
        if k.endswith(("_API_KEY", "_TOKEN")):
            monkeypatch.delenv(k, raising=False)


def test_dry_run_stops_at_unapproved_send(capsys):
    code = main(["run", "--dry-run", "email Sam"])
    out = capsys.readouterr().out
    assert code == 1 and "cancelled" in out and "Log:" in out


def test_bare_task_is_run_shorthand(capsys):
    assert main(["scroll down", "--dry-run"]) == 0
    assert "Scrolled down" in capsys.readouterr().out


def test_real_desktop_not_yet(capsys):
    assert main(["open firefox"]) == 2
    assert "Phase 3" in capsys.readouterr().out


def test_doctor_never_prints_keys(capsys, monkeypatch, tmp_path):
    # A local server that refuses connections: no traffic leaves this machine.
    cfg = tmp_path / "c.toml"
    cfg.write_text('[roles]\nactor = ["gemini:gemini-flash-latest", "local:m"]\n'
                   '[providers.local]\nkind = "openai"\nbase_url = "http://127.0.0.1:9/v1"\nkey_env = "LOCAL_TEST_KEY"\n')
    monkeypatch.setenv("LOCAL_TEST_KEY", "sk-thisisasecretkey000000")
    code = main(["doctor", "--no-vision", "--config", str(cfg)])
    out = capsys.readouterr().out
    assert "sk-thisisasecretkey" not in out
    assert "GEMINI_API_KEY" in out and "local:m" in out
    assert code == 1


def test_config_init_and_show(capsys, tmp_path):
    assert main(["config", "init"]) == 0
    assert (tmp_path / "config.toml").is_file()
    assert main(["config", "show"]) == 0
    out = capsys.readouterr().out
    assert '"planner"' in out and '"profile": "fast-cheap"' in out
