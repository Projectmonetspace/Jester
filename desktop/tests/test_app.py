"""The whole app, started the way you start it. Only the microphone and the global keys are left out."""
import pytest
from jester_core.config import load
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_desktop import app as appmod
from jester_desktop.runner import Session
from PySide6.QtCore import QTimer


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(Session, "start_listening", lambda self: False)
    monkeypatch.setattr(appmod.DesktopApp, "hands_free_wanted", lambda self: False)
    cfg = load(None)
    cfg.browser["port"] = 0
    cfg.providers["fake"] = {"kind": "fake"}
    cfg.roles = {"planner": ["fake:m"]}
    cfg.planner["chooser"] = False
    return cfg


def test_the_app_starts_and_quits(cfg, monkeypatch):
    seen = []
    quit_ = appmod.DesktopApp.quit

    def look(self):
        self.open_tools()
        self.reload_tools()
        self.reload_config()
        self.open_setup()
        self._tools.close()
        self._setup.close()
        seen.append(self.session.resident)
        quit_(self)
    exec_ = appmod.DesktopApp.exec

    def run(self):
        QTimer.singleShot(300, lambda: look(self))
        return exec_(self)
    monkeypatch.setattr(appmod.DesktopApp, "exec", run)
    assert appmod.run_resident(cfg, say=lambda text: None) == 0
    assert seen == [True]


def test_one_task_and_out(cfg, monkeypatch):
    """`jester "do X"`"""
    from jester_core.datatypes import Observation
    from jester_desktop.device import DesktopDevice
    from PIL import Image
    monkeypatch.setattr(DesktopDevice, "begin_task", lambda self: None)
    monkeypatch.setattr(DesktopDevice, "observe", lambda self: Observation(
        "desktop", 640, 480, [], 0.0, "Mail", "Inbox", True, Image.new("RGB", (640, 480))))
    done = '{"actions": [{"action": "done", "summary": "Nothing to do", "success": true}]}'
    router = Router(cfg, providers={"fake": FakeProvider("fake", script=[done] * 3)})
    res = appmod.run_once(cfg, "look at the inbox", router=router, warn=lambda text: None)
    assert res is not None and res.success and res.summary.startswith("Nothing to do")
