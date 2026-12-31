import io
import json
import os
import sys

import pytest

from jester_core.tools.mcp import McpError, Server
from jester_desktop.mcp_stdio import MAX_LINE, Session, serve


def test_no_requests_until_initialized_and_no_notification_effects():
    seen = []
    s = Session(lambda *args: seen.append(args))
    msg = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "jester_minimize", "arguments": {"app": "chrome"}}}
    assert "error" in s.rpc(dict(msg, id=1))
    assert s.rpc(msg) is None
    assert not seen


def test_approval_once_and_scoped_revocation():
    seen, dismissed = [], []
    s = Session(lambda *args: seen.append(args), dismissed.append)
    def request():
        return s.call("jester_minimize", {"app": "chrome"})["task_id"]
    ticket = request()
    with pytest.raises(ValueError):
        request()
    with pytest.raises(ValueError):
        Session(lambda *a: None).call("jester_cancel", {"task_id": ticket})
    assert s.call("jester_cancel", {"task_id": ticket})["state"] == "cancelled"
    assert dismissed == [ticket]
    s.decide(ticket, True, lambda: pytest.fail("late action"))
    second = request()
    s.decide(second, False, lambda: pytest.fail("denied"))
    assert s.state == "denied"
    third = request()
    s.decide(third, True, lambda: True)
    s.decide(third, True, lambda: pytest.fail("duplicate"))
    assert s.state == "done"
    last = request()
    s.close()
    s.decide(last, True, lambda: pytest.fail("late approval after disconnect"))
    assert dismissed[-1] == last
    with pytest.raises(ValueError):
        request()


@pytest.mark.parametrize("bad", [{"app": "chrome", "approve": True}, {"app": "mail"}, {"app": "chrome and print"}, {}])
def test_no_generic_control(bad):
    s = Session(lambda *a: pytest.fail("no request"))
    with pytest.raises(ValueError):
        s.call("jester_minimize", bad)


def test_invalid_and_oversized_messages():
    out = io.StringIO()
    s = Session()
    serve(s, io.BytesIO(b"not json\n" + b"X" * (MAX_LINE + 1)), out)
    assert json.loads(out.getvalue())["error"]["code"] == -32600 and s.closed


@pytest.mark.parametrize("allow", [False, True])
def test_real_stdio_client(tmp_path, allow):
    args = ["-m", "jester_desktop.cli", "mcp-stdio"]
    if allow:
        args.append("--allow-window-requests")
    server = Server("external", {"command": sys.executable, "args": args,
                                "env": {"JESTER_HOME": str(tmp_path), "QT_QPA_PLATFORM": "offscreen"}})
    try:
        server.connect()
        assert server.state == "on", server.error
        tools = {t["name"]: t for t in server.raw_tools}
        info = json.loads(server.call(tools["jester_info"], {}))
        assert info["window_requests"] is allow and not info["screen_access"]
        if not allow:
            assert list(tools) == ["jester_info"]
            return
        ticket = json.loads(server.call(tools["jester_minimize"], {"app": "firefox"}))
        assert ticket["state"] == "pending"
        args = {"task_id": ticket["task_id"]}
        assert json.loads(server.call(tools["jester_cancel"], args))["state"] == "cancelled"
        assert json.loads(server.call(tools["jester_status"], args))["state"] == "cancelled"
        with pytest.raises(McpError):
            server.call(tools["jester_status"], {"task_id": "unrelated"})
    finally:
        server.close()


@pytest.mark.parametrize("matching", [True, False])
def test_require_local_launcher(tmp_path, matching):
    import subprocess
    from pathlib import Path

    from jester_desktop.mcp_launch import _image

    # The program that starts the relay. On a Mac python.org's Python hands over to Python.app, so there sys.executable isn't it.
    # On Windows a virtual environment's python.exe stays, and starts the real one: sys.executable is what the relay sees.
    pin = str(tmp_path / "missing") if not matching else sys.executable if sys.platform == "win32" else _image(os.getpid())
    result = subprocess.run([sys.executable, "-m", "jester_desktop.cli", "mcp-stdio", "--require-launcher", pin],
                            input=b'{"jsonrpc":"2.0","method":"ping","id":1}\n',
                            capture_output=True, timeout=20)
    assert (result.returncode == 0) is matching
    if matching:
        assert json.loads(result.stdout)["result"] == {}
    else:
        assert not result.stdout and str(Path(pin)).encode() not in result.stderr


def test_changed_launcher_invalidates_session(tmp_path, monkeypatch):
    from jester_desktop import mcp_launch as launcher

    image = tmp_path / "test-launcher"
    image.touch()
    monkeypatch.setattr(launcher.os, "getppid", lambda: 2000)
    monkeypatch.setattr(launcher, "_image", lambda pid: str(image))
    before = launcher.Launcher.current(str(image))
    assert before and not launcher.Launcher.current(image.name)
    image.rename(tmp_path / "old-image")
    image.touch()
    assert launcher.Launcher.current() != before
    monkeypatch.setattr(launcher.os, "getppid", lambda: 1)
    assert launcher.Launcher.current() is None
