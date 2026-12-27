"""What Jester keeps is encrypted, survives an upgrade, and is never lost to a missing key."""
from __future__ import annotations

import json
import os
import sys

import pytest

pytest.importorskip("cryptography")

from jester_core import log, vault
from jester_core.memory import Memory
from jester_core.paths import data_dir
from jester_core.schedule import Schedules
from jester_core.skills import Skills
from jester_core.taskstore import TaskStore


@pytest.fixture
def keychain(monkeypatch):
    """A keychain of the test's own."""
    box: dict = {}
    monkeypatch.setattr(vault, "_keychain_get", lambda: box.get("k"))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: box.__setitem__("k", v))
    return box


def restart(monkeypatch):
    for name, value in (("_key", None), ("_asked", False), ("_on", False), ("_off", False)):
        monkeypatch.setattr(vault, name, value)


def disk():
    return b"".join(f.read_bytes() for f in data_dir().rglob("*") if f.is_file())


def test_everything_is_encrypted_and_reads_back(keychain, monkeypatch):
    assert vault.use(True) and vault.problem() == ""
    Memory().add("Asha's desk is on floor seven")
    TaskStore().begin("write to Asha about floor seven", "act", [])
    Skills().save("floor seven", "go to floor seven", ["Open the map"])
    Schedules().add("visit floor seven", {"type": "weekly", "days": [0], "time": "09:00"})
    logger = log.StepLogger("20260504-100000-abcdef")
    logger.write(1, "action", message="typed floor seven")
    logger.close()
    assert b"floor seven" not in disk() and b"Asha" not in disk()
    assert sorted(p.name for p in data_dir().glob("*.json*")) == ["memory.json.enc", "schedules.json.enc", "skills.json.enc", "tasks.json.enc"]
    restart(monkeypatch)                                     # another day, the same keychain
    assert vault.use(True)
    assert Memory().facts[0]["text"] == "Asha's desk is on floor seven" and Skills().items[0]["name"] == "floor seven"
    assert TaskStore().state["current"]["text"].endswith("floor seven") and Schedules().items[0]["text"] == "visit floor seven"
    assert log.read(log.log_dir() / "20260504-100000-abcdef")[0]["message"] == "typed floor seven"


def test_an_upgrade_encrypts_what_was_there(keychain):
    Memory().add("The blue folder has the invoices")
    assert b"blue folder" in disk()
    assert vault.use(True)
    assert b"blue folder" not in disk() and not (data_dir() / "memory.json").exists()
    assert Memory().facts[0]["text"] == "The blue folder has the invoices"


def test_turning_it_off_makes_them_plain_again(keychain):
    vault.use(True)
    Memory().add("The blue folder has the invoices")
    assert vault.use(False) is False
    assert json.loads((data_dir() / "memory.json").read_text(encoding="utf-8"))["facts"] and not (data_dir() / "memory.json.enc").exists()
    Memory().add("The red one has the letters")
    assert b"red one" in disk() and len(Memory().facts) == 2


def test_without_a_keychain_nothing_breaks_and_it_says_so():
    assert vault.use(True) is False and "no keychain" in vault.problem()
    Memory().add("The blue folder has the invoices")
    assert (data_dir() / "memory.json").exists() and len(Memory().facts) == 1


def test_a_lost_key_never_destroys_the_file(keychain, monkeypatch):
    vault.use(True)
    Memory().add("The blue folder has the invoices")
    before = (data_dir() / "memory.json.enc").read_bytes()
    keychain.clear()
    restart(monkeypatch)
    vault.use(True)                                          # a new key
    m = Memory()
    assert m.facts == []
    m.add("A new fact")
    kept = list(data_dir().glob("memory.json.enc.locked-*"))
    assert len(kept) == 1 and kept[0].read_bytes() == before and [f["text"] for f in Memory().facts] == ["A new fact"]


def test_a_changed_or_swapped_file_is_refused(keychain):
    vault.use(True)
    Memory().add("The blue folder has the invoices")
    e = data_dir() / "memory.json.enc"
    raw = bytearray(e.read_bytes())
    (data_dir() / "skills.json.enc").write_bytes(bytes(raw))        # one file in the place of another
    with pytest.raises(vault.Locked):
        vault.read(data_dir() / "skills.json")
    raw[-1] ^= 1
    e.write_bytes(bytes(raw))
    with pytest.raises(vault.Locked):
        vault.read(data_dir() / "memory.json")


def test_a_process_that_did_not_turn_it_on_keeps_it_encrypted(keychain, monkeypatch):
    vault.use(True)
    Memory().add("The blue folder has the invoices")
    restart(monkeypatch)
    m = Memory()                                             # a script, or a command that forgot
    m.add("The red one has the letters")
    assert len(Memory().facts) == 2 and b"red one" not in disk()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_only_you_can_open_them(keychain):
    vault.use(True)
    Memory().add("The blue folder has the invoices")
    assert os.stat(data_dir() / "memory.json.enc").st_mode & 0o077 == 0


def test_the_key_is_not_in_any_file_or_message(keychain, caplog):
    vault.use(True)
    Memory().add("The blue folder has the invoices")
    assert keychain["k"].encode() not in disk() and keychain["k"] not in caplog.text


def test_custom_logs_and_screenshots_follow_encryption(keychain, tmp_path):
    vault.use(True)
    from PIL import Image
    lg = log.StepLogger("t1", tmp_path / "mine", screenshots=True)
    name = lg.screenshot(1, Image.new("RGB", (5, 5), "red"))
    assert name == "step001.jpg.enc" and not (lg.dir / "step001.jpg").exists()
    assert vault.read_bytes(lg.dir / "step001.jpg").startswith(b"\xff\xd8")
    lg.write(1, "action", message="plain")
    lg.close()
    assert "plain" not in (lg.dir / "steps.jsonl").read_text(encoding="utf-8")
    assert log.read(lg.dir)[0]["message"] == "plain"


def test_a_keychain_that_never_answers_does_not_hang_it(monkeypatch):
    import time
    monkeypatch.setattr(vault, "WAIT_S", 0.2)
    monkeypatch.setattr(vault, "_keychain_get", lambda: time.sleep(5))
    t = time.monotonic()
    assert vault.use(True) is False and time.monotonic() - t < 2 and "TimeoutError" in vault.problem()


def test_a_check_of_a_build_asks_the_keychain_nothing(monkeypatch):
    asked = []
    monkeypatch.setattr(vault, "_keychain_get", lambda: asked.append(1))
    vault.leave_alone()
    assert vault.use(True) is False and asked == []


def test_while_the_keychain_is_away_the_encrypted_file_stays(keychain, monkeypatch):
    vault.use(True)
    Memory().add("The blue folder has the invoices")
    before = (data_dir() / "memory.json.enc").read_bytes()
    restart(monkeypatch)
    real = vault._keychain_get
    monkeypatch.setattr(vault, "_keychain_get", lambda: (_ for _ in ()).throw(RuntimeError("locked")))
    vault.use(True)
    Memory().add("Not kept")
    assert (data_dir() / "memory.json.enc").read_bytes() == before and not (data_dir() / "memory.json").exists()
    restart(monkeypatch)
    monkeypatch.setattr(vault, "_keychain_get", real)
    vault.use(True)
    assert [f["text"] for f in Memory().facts] == ["The blue folder has the invoices"]


def test_long_lived_logger_checks_retention_again(tmp_path, monkeypatch):
    now, calls = [0], []
    monkeypatch.setattr(log.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(log, "prune", lambda root, days: calls.append(days))
    for hour in (0, 1, 5, 6, 7):
        now[0] = hour * 3600
        log.StepLogger(str(hour), tmp_path, keep_days=7).close()
    assert calls == [7, 7]
