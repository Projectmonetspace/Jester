"""The setup window: paste a key, models load, Jester picks one, the choice is saved to config.toml."""
from __future__ import annotations

import json
import os
import time
import tomllib
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from jester_core import picks, spec

FIX = json.loads((Path(spec.spec_dir()) / "fixtures" / "picks.json").read_text(encoding="utf-8"))
KEY = "sk-or-v1-0123456789abcdef0123"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("JESTER_CONFIG", str(tmp_path / "home" / "config.toml"))
    for k in list(os.environ):
        if k.endswith("_API_KEY"):
            monkeypatch.delenv(k)
    import sys
    monkeypatch.setitem(sys.modules, "keyring", None)  # no keychain: keys stay in memory unless asked
    return tmp_path / "home"


def fake_openrouter(monkeypatch, credits=True, ok=True):
    calls = []
    monkeypatch.setattr(picks, "key_info", lambda key: calls.append(("key", key)) or (
        {"ok": True, "error": "", "has_credits": credits, "label": "", "limit_remaining": None} if ok
        else {"ok": False, "error": "OpenRouter rejected this key."}))
    monkeypatch.setattr(picks, "fetch_models", lambda: FIX["models"])
    monkeypatch.setattr(picks, "measure", lambda key, ids, **kw: {
        i: {"deepseek/deepseek-v4.1-flash-1017": 0.4}.get(i, 0.9) for i in ids})
    return calls


def wait(w, until, timeout=5.0):
    from PySide6.QtWidgets import QApplication
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def window():
    from jester_desktop.app import ensure_qapp
    from jester_desktop.setup_window import SetupWindow
    ensure_qapp()
    saved = []
    return SetupWindow(on_saved=lambda: saved.append(1)), saved


def test_paste_key_loads_models_and_keeps_the_default(home, monkeypatch):
    calls = fake_openrouter(monkeypatch)
    w, saved = window()
    w.field.setText(KEY)
    w.save_key()
    assert wait(w, lambda: w.latency and not w._busy)
    assert ("key", KEY) in calls
    assert not (home / ".env").exists() and os.environ["OPENROUTER_API_KEY"] == KEY  # this session only
    assert "jester:save-file" in w.status.text()
    rows = [w.list.item(i).text() for i in range(w.list.count())]
    assert rows[0].startswith("Recommended") and any(r.startswith("Fastest") for r in rows)
    assert any("Cheapest" in r for r in rows) and any("Smartest" in r for r in rows)
    assert w._selected_id() == "deepseek/deepseek-v4.1-flash-1214"
    assert saved  # config reloaded
    doc = tomllib.loads((home / "config.toml").read_text())
    assert not doc.get("roles", {}).get("planner")  # the default needs no override
    assert "Fastest on your connection" in w.status.text()
    w._link("jester:save-file")                                  # you choose to keep it in a private file
    assert KEY in (home / ".env").read_text() and "Key saved in" in w.status.text()


def test_choosing_another_model_saves_it(home, monkeypatch):
    fake_openrouter(monkeypatch)
    w, _ = window()
    w.field.setText(KEY)
    w.save_key()
    assert wait(w, lambda: w.latency and not w._busy)
    w._select("qwen/qwen4-35b-a3b")
    w.use_selected()
    doc = tomllib.loads((home / "config.toml").read_text())
    assert doc["roles"]["planner"][0] == "openrouter:qwen/qwen4-35b-a3b"
    assert "Saved" in w.status.text()


def test_no_credits_picks_the_free_model(home, monkeypatch):
    fake_openrouter(monkeypatch, credits=False)
    w, _ = window()
    w.field.setText(KEY)
    w.save_key()
    assert wait(w, lambda: w.latency and not w._busy)
    roles = tomllib.loads((home / "config.toml").read_text())["roles"]
    assert roles["planner"][0] == roles["grounder"][0] == "openrouter:google/gemma-4-31b-it:free"


def test_bad_key_is_not_saved(home, monkeypatch):
    fake_openrouter(monkeypatch, ok=False)
    w, _ = window()
    w.field.setText(KEY)
    w.save_key()
    assert wait(w, lambda: "rejected" in w.status.text() and not w._busy)
    assert not (home / ".env").exists() and w.list.count() == 0


def test_unknown_key_shape_is_refused(home):
    w, _ = window()
    w.field.setText("hello-there")
    w.save_key()
    assert "doesn't look like" in w.status.text()


def test_gemini_key_sets_gemini_for_everything(home, monkeypatch):
    import httpx
    from jester_desktop import setup_window
    monkeypatch.setattr(setup_window.httpx, "get", lambda *a, **k: httpx.Response(200, json={"models": []}))
    w, saved = window()
    w.field.setText("AIzaSyTESTTESTTESTTESTTESTTESTTEST12")
    w.save_key()
    assert wait(w, lambda: saved and not w._busy)
    roles = tomllib.loads((home / "config.toml").read_text())["roles"]
    assert roles == {"planner": ["gemini:@free-flash"], "grounder": ["gemini:@free-flash"]}
    assert not (home / ".env").exists() and os.environ["GEMINI_API_KEY"].startswith("AIzaSy")


def test_mode_picker_saves_the_profile(home, monkeypatch):
    fake_openrouter(monkeypatch)
    w, saved = window()
    assert w.mode.currentData() == "instant"                     # today's default is shown
    w.field.setText(KEY)
    w.save_key()
    assert wait(w, lambda: w.suggestions and w.latency)
    w.mode.setCurrentIndex(w.mode.findData("fast-cheap"))
    doc = tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
    assert doc["profile"] == "fast-cheap" and w.cfg.profile == "fast-cheap"
    w.mode.setCurrentIndex(w.mode.findData("instant-free"))      # its own models: the paid pick is dropped
    doc = tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
    assert doc["profile"] == "instant-free" and "planner" not in doc.get("roles", {})
    w.list.setCurrentRow(0)
    w.use_selected()                                             # picking a model goes back to instant
    doc = tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
    assert doc["profile"] == "instant"                           # (the profile's own model: no roles line)
    assert w.mode.currentData() == "instant"
