import subprocess
from pathlib import Path

import pytest
from packaged import trial


@pytest.mark.parametrize("output, error", [
    ("", "ValueError"),
    ("not json", "JSONDecodeError"),
    ('{"ready_s": true}', "ValueError"),
    ('{"ready_s": NaN}', "ValueError"),
    ('{"ready_s": 1}', "missing fields"),
    ('line\n{"ready_s":1,"bar_ms":2,"idle_cpu":0,"idle_mb":4,"secret":"private"}', ""),
])
def test_isolated_output_and_cleanup(monkeypatch, output, error):
    locations = []

    def run(cmd, **kwargs):
        home = Path(kwargs["env"]["JESTER_HOME"])
        locations.append(home)
        assert Path(kwargs["cwd"]) == home
        Path(cmd[cmd.index("--out") + 1]).write_text(output, encoding="utf8")

    monkeypatch.setattr(subprocess, "run", run)
    row = trial(Path("test"), 1, [])
    assert row["error"] == error and "secret" not in row and not locations[0].exists()


def test_timeout_and_missing_file(monkeypatch, tmp_path):
    assert trial(tmp_path / "missing", 1, [])["error"] == "FileNotFoundError"

    def timeout(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    assert trial(Path("test"), 1, []) == {"error": "TimeoutExpired"}
