import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from jester_core import reminders, vault


def test_whole_phrase_once(monkeypatch):
    store = reminders.Reminders()
    assert not store.match("milk")
    assert "Saved" in store.add("milk powder", "Bring a bag")
    assert "already" in store.add("MILK POWDER", "replacement")
    assert not store.match("buttermilk powder")
    assert store.match("find milk, powder prices")
    assert not store.match("milk powder")
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: store.take(), range(4)))
    assert sorted(answers) == ["", "", "", "Bring a bag"]
    assert not store.match("milk powder")


def test_expiry_and_private_export(tmp_path, monkeypatch):
    store = reminders.Reminders()
    monkeypatch.setattr(reminders, "time", SimpleNamespace(time=lambda: 100))
    store.add("tea", "Pack biscuits")
    export = tmp_path / "out.json"
    store.export(export)
    assert json.loads(export.read_text())[0]["note"] == "Pack biscuits"
    with pytest.raises(FileExistsError):
        store.export(export)
    monkeypatch.setattr(reminders, "time", SimpleNamespace(time=lambda: 100 + 7 * 86400))
    assert not store.match("tea")
    assert "biscuits" not in vault.read(store.path)


def test_manage_when_off_and_refuse_sensitive():
    store = reminders.Reminders()
    assert "Turn on" in reminders.command("remind me when I mention rent to pay", False)
    assert "sensitive" in reminders.command("remind me when I mention bank to use my password", True)
    assert not store.path.exists()
    reminders.command("remind me when I mention rent to check dates", True)
    assert "Forgot" in reminders.command("forget reminder about rent", False)
    assert not store.match("rent")
    store.add("tea", "Check dates")
    store.clear()
    assert not store.match("tea")


def test_bad_file_is_preserved():
    store = reminders.Reminders()
    vault.write(store.path, "corrupt")
    with pytest.raises(ValueError):
        store.add("topic", "note")
    assert vault.read(store.path) == "corrupt"
