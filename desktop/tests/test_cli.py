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


def test_bare_task_runs_on_the_desktop(capsys, monkeypatch):
    from jester_desktop import cli
    seen = {}

    def fake_run(args, cfg, task, router):
        seen.update(task=task, mode=args.mode, router=router)
        return 0
    monkeypatch.setattr(cli, "_run_desktop", fake_run)
    assert main(["open firefox"]) == 0
    assert seen == {"task": "open firefox", "mode": None, "router": None}
    assert main(["run", "--point", "where", "is", "export"]) == 2  # needs a model, and none is set up
    assert "jester setup" in capsys.readouterr().out
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-0123456789abcdef")
    assert main(["run", "--point", "where", "is", "export"]) == 0
    assert seen["task"] == "where is export" and seen["mode"] == "point"


def test_fake_script_router(tmp_path, monkeypatch):
    from jester_desktop import cli
    script = tmp_path / "s.json"
    script.write_text('[{"actions": [{"action": "done", "summary": "ok", "success": true}]}]')
    seen = {}
    monkeypatch.setattr(cli, "_run_desktop", lambda args, cfg, task, router: seen.update(r=router, cfg=cfg) or 0)
    assert main(["run", "--fake-script", str(script), "anything"]) == 0
    assert seen["r"] is not None and seen["cfg"].roles["planner"] == ["fake:script"]
    seen["r"].close()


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
    assert '"planner"' in out and '"profile": "instant"' in out


def test_selftest_passes_from_source(tmp_path, monkeypatch):
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    out = tmp_path / "selftest.txt"
    assert main(["selftest", "--out", str(out)]) == 0
    text = out.read_text()
    assert text.rstrip().endswith("PASS") and "ok    offline task" in text and "MCP relay" in text and "ok    briefing" in text


def test_output_survives_a_legacy_code_page(monkeypatch):
    import io

    from jester_desktop import cli
    raw = io.BytesIO()
    legacy = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr("sys.stdout", legacy)
    cli._utf8_stdio()
    print("Jester │ ✓ done")
    legacy.flush()
    assert raw.getvalue().decode("utf-8").strip() == "Jester │ ✓ done"


def test_tools_folders_and_connections(capsys, tmp_path, monkeypatch):
    import json
    import sys
    from pathlib import Path

    from jester_core import onboard
    monkeypatch.setattr(onboard, "keychain_save", lambda k, v: k == "SVC_TOKEN")
    (tmp_path / "Docs").mkdir()
    assert main(["tools"]) == 0 and "Folders: none" in capsys.readouterr().out
    assert main(["tools", "allow", "nowhere"]) == 1
    assert main(["tools", "allow", str(tmp_path / "Docs")]) == 0
    fake = Path(__file__).parents[2] / "core" / "tests" / "mcp_server.py"
    assert main(["tools", "add", json.dumps({"demo": {"command": sys.executable, "args": [str(fake), "new"],
                                                      "env": {"SVC_TOKEN": "abc"}}})]) == 0
    saved = json.loads((tmp_path / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["demo"]
    assert saved["env"] == {"SVC_TOKEN": "${SVC_TOKEN}"} and "keychain" in capsys.readouterr().out
    monkeypatch.setenv("SVC_TOKEN", "abc")
    assert main(["tools", "readonly", "demo", "env"]) == 0
    assert main(["tools"]) == 0
    out = capsys.readouterr().out
    assert str(tmp_path / "Docs") in out and "demo: 5 tools" in out
    assert "asks you (the server says it only reads)" in out and "runs without asking" in out
    assert main(["tools", "remove", "demo"]) == 0 and main(["tools", "remove", str(tmp_path / "Docs")]) == 0
    assert main(["tools", "add", "{broken"]) == 1
    capsys.readouterr()
    assert main(["tools"]) == 0 and "Connections: none" in capsys.readouterr().out


def test_skills(capsys, tmp_path):
    (tmp_path / "SKILL.md").write_text("---\nname: lead-research\n---\nLook on LinkedIn first.\n", encoding="utf-8")
    assert main(["skills", "add", "weekly report", "email Sam the numbers", "--check", "The mail is in Sent."]) == 0
    assert main(["skills", "import", str(tmp_path / "SKILL.md")]) == 0
    assert "only guides Jester" in capsys.readouterr().out
    assert main(["skills"]) == 0
    out = capsys.readouterr().out
    assert "weekly report" in out and "lead research" in out and "from a file" in out and out.count("with a check") == 1
    assert main(["skills", "export", "weekly report"]) == 0 and "name: weekly-report" in capsys.readouterr().out
    assert main(["skills", "remove", "weekly report"]) == 0 and main(["skills", "remove", "weekly report"]) == 1
    assert main(["skills", "add", "bank", "log in with password hunter2"]) == 1
