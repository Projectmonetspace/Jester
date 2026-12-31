"""Two tasks and one file (tools/claims.py), with real files."""
import os

import pytest

from jester_core.config import load
from jester_core.tools import ToolError
from jester_core.tools.kit import Kit


@pytest.fixture
def desk(tmp_path):
    cfg = load(None)
    cfg.files["folders"], cfg.browser["enabled"] = [str(tmp_path)], False
    kit = Kit(cfg)

    def task():
        box = kit.worker_box(files=True)
        tools = box.all()
        return box, lambda name, **args: tools[name].run(args, None)
    return tmp_path, task


def test_a_file_belongs_to_the_task_that_changes_it_until_that_ends(desk):
    folder, task = desk
    (one, use), (_, other) = task(), task()
    use("files.write", path="trip.txt", text="flights")
    for call in ({"name": "files.write", "path": "trip.txt", "text": "weather", "append": True}, {"name": "files.delete", "path": "trip.txt"},
                 {"name": "files.move", "from": "trip.txt", "to": "gone.txt"}):
        with pytest.raises(ToolError, match="another task is changing trip.txt"):
            other(call.pop("name"), **call)
    other("files.write", path="weather.txt", text="sunny")                 # another file is no trouble
    use("files.write", path="trip.txt", text=" and more", append=True)     # and its own file stays its own
    one.release()
    other("files.write", path="trip.txt", text=", weather", append=True)
    assert (folder / "trip.txt").read_text() == "flights and more, weather"


def test_a_folder_with_a_file_in_work_cant_be_moved_away(desk):
    folder, task = desk
    (folder / "plans").mkdir()
    (_, use), (_, other) = task(), task()
    use("files.write", path="plans/trip.txt", text="flights")
    with pytest.raises(ToolError, match="another task"):
        other("files.delete", path="plans")
    assert (folder / "plans" / "trip.txt").exists()


def test_what_changed_after_reading_has_to_be_read_again(desk):
    folder, task = desk
    f = folder / "list.txt"
    f.write_text("milk")
    _, use = task()
    assert use("files.read", path="list.txt") == "milk"
    f.write_text("milk and bread")                 # you, or another program
    with pytest.raises(ToolError, match="Read it again"):
        use("files.write", path="list.txt", text="eggs")
    assert f.read_text() == "milk and bread"
    use("files.read", path="list.txt")
    use("files.write", path="list.txt", text="milk, bread and eggs")
    use("files.write", path="list.txt", text="eggs")                       # its own change is no surprise
    assert f.read_text() == "eggs"


@pytest.mark.parametrize("lock", ["~$trip.xlsx", ".~lock.trip.xlsx#"])
def test_an_open_document_isnt_changed_behind_your_back(desk, lock):
    folder, task = desk
    _, use = task()
    use("docs.write", path="trip.xlsx", text="City,Price\nGoa,40")
    before = (folder / "trip.xlsx").read_bytes()
    (folder / lock).write_text("open")
    with pytest.raises(ToolError, match="open in another program"):
        use("docs.edit", path="trip.xlsx", changes=[{"row": ["Pune", "20"]}])
    assert (folder / "trip.xlsx").read_bytes() == before
    use("docs.edit", path="trip.xlsx", changes=[{"row": ["Pune", "20"]}], save_as="copy.xlsx")
    os.remove(folder / lock)
    use("docs.edit", path="trip.xlsx", changes=[{"row": ["Pune", "20"]}])
