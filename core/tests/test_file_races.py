"""Two programs, one file: nothing is written over that nobody said yes to."""
import pytest

from jester_core.tools import ToolError
from jester_core.tools.files import Files


# ------------------------------------------------------------------ another program writes at the same moment

@pytest.mark.parametrize("links", [True, False])
@pytest.mark.parametrize("name, args", [("files.write", {"path": "new.txt", "text": "mine"}), ("docs.write", {"path": "new.docx", "text": "mine"}),
                                        ("files.move", {"from": "a.txt", "to": "new.txt"}), ("files.move", {"from": "a.txt", "to": "new.txt", "copy": True})])
def test_a_file_that_comes_meanwhile_is_never_written_over(tmp_path, monkeypatch, name, args, links):
    from jester_core import safefile
    work = tmp_path / "Work"
    work.mkdir()
    (work / "a.txt").write_text("old")
    f = Files([str(work)], bin_dir=tmp_path / "bin")
    t = next(t for t in f.tools() if t.name == name)
    if not links:
        monkeypatch.setattr(safefile.os, "link", lambda *a: (_ for _ in ()).throw(PermissionError()))
    target = work / (args.get("to") or args["path"])
    real = safefile.publish_new

    def late(tmp, dst):         # the last moment before it takes its place
        target.write_text("theirs")
        real(tmp, dst)
    for m in ("jester_core.tools.files", "jester_core.tools.documents"):
        monkeypatch.setattr(f"{m}.publish_new", late)
    assert t.check(args) is None
    with pytest.raises(ToolError, match="left alone"):
        t.run(args, None)
    assert target.read_text() == "theirs" and sorted(p.name for p in work.iterdir()) == ["a.txt", target.name]
    assert (work / "a.txt").read_text() == "old"


def test_what_you_said_yes_to_is_the_file_you_saw(tmp_path):
    (tmp_path / "n.txt").write_text("one")
    f = Files([str(tmp_path)], bin_dir=tmp_path.parent / "bin2")
    t = next(t for t in f.tools() if t.name == "files.write")
    args = {"path": "n.txt", "text": "mine"}
    assert t.check(args) is not None
    (tmp_path / "n.txt").write_text("changed by you")
    with pytest.raises(ToolError, match="changed by another program"):
        t.run(args, None)
    assert (tmp_path / "n.txt").read_text() == "changed by you"
    assert t.check(args) is not None and t.run(args, None).startswith("Replaced")
