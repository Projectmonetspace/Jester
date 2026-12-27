"""Tasks on disk: a crash is offered back with what was done, never re-run blindly."""
import json

from jester_core.taskstore import TaskStore, resume_text


def test_a_clean_finish_leaves_nothing_to_recover(tmp_path):
    s = TaskStore(tmp_path / "tasks.json")
    s.begin("open notes", None, [])
    s.checkpoint(1, "Click Notes")
    s.end()
    assert TaskStore(tmp_path / "tasks.json").recover() is None


def test_a_crash_is_recovered_with_its_checkpoints_and_queue(tmp_path):
    s = TaskStore(tmp_path / "tasks.json")
    s.begin("email the report to Sam", "act", [("then book the room", None)])
    s.checkpoint(1, "Click Compose")
    s.checkpoint(2, "Type sam@example.com")
    s.checkpoint(3, "Click Send", approved="send")
    # … the process dies here: no end() …
    again = TaskStore(tmp_path / "tasks.json")
    rec = again.recover()
    assert rec["task"]["text"] == "email the report to Sam" and len(rec["task"]["done"]) == 3
    assert rec["queue"] == [{"text": "then book the room", "mode": None}]
    text = resume_text(rec)
    assert text.startswith("email the report to Sam") and "Click Send  [you approved this: send]" in text
    assert "never send, submit, buy or delete anything a second time" in text
    assert again.recover() == rec                      # still offered after another restart
    assert again.take_interrupted() == rec and again.interrupted() is None
    assert json.loads((tmp_path / "tasks.json").read_text())["interrupted"] is None


def test_only_a_queue_is_recovered_too_and_broken_files_are_ignored(tmp_path):
    p = tmp_path / "tasks.json"
    s = TaskStore(p)
    s.save_queue([("water the plants", None)])
    rec = TaskStore(p).recover()
    assert rec["task"] is None and rec["queue"][0]["text"] == "water the plants"
    assert resume_text(rec) is None
    p.write_text("{oops")
    assert TaskStore(p).recover() is None


def test_checkpoints_redact_keys(tmp_path):
    s = TaskStore(tmp_path / "t.json")
    s.begin("set up", None, [])
    s.checkpoint(1, "Type sk-or-v1-abcdefghijklmnop1234")
    assert "abcdefghijklmnop" not in (tmp_path / "t.json").read_text()


def test_unchanged_queue_is_not_written_again(tmp_path, monkeypatch):
    s = TaskStore(tmp_path / "tasks.json")
    calls = []
    monkeypatch.setattr(s, "_write", lambda: calls.append(s.state["queue"]))
    for _ in range(4):
        s.save_queue([("open notes", "act")])
    s.save_queue([])
    assert len(calls) == 2
