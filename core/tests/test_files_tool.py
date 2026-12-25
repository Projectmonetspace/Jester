import os
import sys
import time
import zipfile

import pytest

from jester_core import config, onboard
from jester_core.tools import ToolError
from jester_core.tools.files import Files
from test_loop import UI, agent


@pytest.fixture
def box(tmp_path):
    root = tmp_path / "Docs"
    (root / "Reports").mkdir(parents=True)
    (root / "Reports" / "june.csv").write_bytes(b"month,total\njune,42\n")
    (root / "todo.txt").write_bytes("Buy milk\nकल मीटिंग\n".encode())
    (tmp_path / "outside.txt").write_bytes(b"private")
    return Files([str(root)], tmp_path / "bin"), root


def tools(f):
    return {t.name: t for t in f.tools()}


def test_off_without_folders():
    assert Files([]).tools() == []


def test_list_find_read(box):
    f, root = box
    t = tools(f)
    assert "Reports/" in t["files.list"].run({}) and "todo.txt" in t["files.list"].run({})
    assert "june.csv" in t["files.find"].run({"query": "june"})
    assert "june.csv" in t["files.find"].run({"query": "*.csv"})
    assert "todo.txt" in t["files.find"].run({"query": "मीटिंग", "inside": True})
    assert "june,42" in t["files.read"].run({"path": "Reports/june.csv"})
    assert "june,42" in t["files.read"].run({"path": "Docs/Reports/june.csv"})
    assert "कल मीटिंग" in t["files.read"].run({"path": str(root / "todo.txt")})


def test_a_big_folder_shows_the_first_150(box, monkeypatch):
    f, root = box
    for i in range(400):
        (root / f"{'B' if i % 2 else 'b'}{i:03d}.txt").write_bytes(b"x")
        (root / f".hidden{i}").write_bytes(b"x")
    (root / "zoo").mkdir()
    asked, real = [], os.stat
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: (asked.append(str(p)), real(p, *a, **k))[1])
    head, *rows = f.list({}).splitlines()
    assert head == f"{root}:" and [r.split("  ")[0] for r in rows[:4]] == ["Reports/", "zoo/", "b000.txt", "B001.txt"]
    assert len(rows) == 151 and rows[-2].startswith("B147.txt  1 B  20") and rows[-1] == "… and 253 more"
    assert len(asked) < 200                       # only what is shown is looked up


@pytest.mark.skipif(sys.platform == "win32", reason="links need admin rights on Windows")
def test_broken_links_are_listed_by_name(tmp_path):
    f = Files([str(tmp_path)])
    os.symlink("nowhere", tmp_path / "broken")
    assert f.list({}) == f"{tmp_path.resolve()}:\nbroken"
    os.symlink("circle", tmp_path / "circle")
    (tmp_path / "a.txt").write_bytes(b"x")
    assert [r.split("  ")[0] for r in f.list({}).splitlines()[1:]] == ["broken", "circle", "a.txt"]


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs a folder this user can't enter")
@pytest.mark.skipif(sys.version_info >= (3, 14), reason="Path.is_file() no longer says so from Python 3.14 on")
def test_a_folder_that_cannot_be_entered_says_so(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"x")
    f = Files([str(tmp_path)])
    tmp_path.chmod(0o444)
    try:
        with pytest.raises(PermissionError):
            f.list({})
    finally:
        tmp_path.chmod(0o755)


def test_long_files_come_in_pages(box):
    f, root = box
    (root / "long.txt").write_bytes(b"a" * 5500 + b"END")
    first = f.read({"path": "long.txt"})
    assert "next page: start=5500" in first and "END" not in first
    assert f.read({"path": "long.txt", "start": 5500}).startswith("END")


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "Reports/../../outside.txt", "~/x.txt"])
def test_nothing_outside_the_folder(box, path):
    f, _ = box
    for call in (f.read, f.delete, f.open):
        with pytest.raises(ToolError):
            call({"path": path})
    with pytest.raises(ToolError):
        f.write({"path": path, "text": "x"})
    with pytest.raises(ToolError):
        f.move({"from": "todo.txt", "to": path})


@pytest.mark.skipif(sys.platform == "win32", reason="links need admin rights on Windows")
def test_a_link_out_of_the_folder_is_refused(box, tmp_path):
    f, root = box
    os.symlink(tmp_path / "outside.txt", root / "link.txt")
    os.symlink(tmp_path, root / "up")
    for p in ("link.txt", "up/outside.txt"):
        with pytest.raises(ToolError):
            f.read({"path": p})


@pytest.mark.parametrize("name", [".env", "prod.env", "id_rsa", "server.pem", "vault.kdbx", "Passwords.txt", ".ssh/config"])
def test_key_files_never_open(box, name):
    f, root = box
    p = root / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(b"SECRET")
    with pytest.raises(ToolError):
        f.read({"path": name})
    assert name.split("/")[-1] not in f.find({"query": name.split("/")[-1][:4].strip(".") or "env"}).split("“")[0]


def test_program_data_and_jesters_own_files_stay_shut(box, monkeypatch):
    f, root = box
    monkeypatch.setenv("JESTER_HOME", str(root / "jester"))
    for name in ("AppData/Roaming/x.txt", "jester/mcp.json", "jester/config.toml"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"x")
        with pytest.raises(ToolError):
            f.read({"path": name})
        with pytest.raises(ToolError):
            f.write({"path": name, "text": "x"})


def test_what_needs_a_click(box):
    f, _ = box
    t = tools(f)
    w = t["files.write"].check
    assert w({"path": "new.txt", "text": "x"}) is None
    assert w({"path": "todo.txt", "text": "x", "append": True}) is None
    assert "Replace" in w({"path": "todo.txt", "text": "x"}).prompt
    assert "can run" in w({"path": "go.bat", "text": "x"}).prompt
    assert "can run" in w({"path": "go.sh.txt", "text": "x"}).prompt
    assert "can run" in t["files.move"].check({"from": "todo.txt", "to": "todo.ps1"}).prompt
    d = t["files.delete"].check({"path": "Reports"})
    assert d.category == "delete" and "everything in it" in d.prompt


def test_replace_and_delete_can_be_undone(box, tmp_path):
    f, root = box
    f.write({"path": "todo.txt", "text": "new"})
    assert (root / "todo.txt").read_text() == "new"
    f.delete({"path": "Reports"})
    assert not (root / "Reports").exists()
    kept = [p for p in (tmp_path / "bin").rglob("*") if p.is_file()]
    assert {p.name for p in kept} == {"todo.txt", "june.csv"}
    assert "Buy milk" in next(p for p in kept if p.name == "todo.txt").read_text(encoding="utf-8")


def test_the_bin_forgets_after_30_days(box, tmp_path):
    f, _ = box
    f.delete({"path": "todo.txt"})
    (tmp_path / "bin" / "mine").mkdir()
    assert f.empty_old() == 0
    assert f.empty_old(time.time() + 31 * 86400) == 1
    assert (tmp_path / "bin" / "mine").exists()  # only what the bin itself made


def test_moves_never_replace(box):
    f, root = box
    (root / "Reports" / "todo.txt").write_bytes(b"other")
    with pytest.raises(ToolError, match="already exists"):
        f.move({"from": "todo.txt", "to": "Reports"})
    f.move({"from": "todo.txt", "to": "Archive/"})
    assert (root / "Archive").is_file() or (root / "Archive" / "todo.txt").is_file()
    with pytest.raises(ToolError):
        f.delete({"path": str(root)})


def _zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)


def test_word_excel_powerpoint(box):
    f, root = box
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    _zip(root / "a.docx", {"word/document.xml": f"<w:document {w}><w:body><w:p><w:r><w:t>Hello </w:t></w:r><w:r>"
                           "<w:t>there</w:t></w:r></w:p><w:p><w:r><w:t>Second</w:t></w:r></w:p></w:body></w:document>"})
    assert f.read({"path": "a.docx"}) == "Hello there\nSecond"
    s = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    _zip(root / "b.xlsx", {
        "xl/workbook.xml": f'<workbook {s}><sheets><sheet name="Costs"/></sheets></workbook>',
        "xl/sharedStrings.xml": f"<sst {s}><si><t>Rent</t></si></sst>",
        "xl/worksheets/sheet1.xml": f'<worksheet {s}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c>'
                                    '<c r="C1"><v>900</v></c></row></sheetData></worksheet>'})
    assert f.read({"path": "b.xlsx"}) == "Sheet: Costs\nRent,,900\n"
    a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    _zip(root / "c.pptx", {"ppt/slides/slide1.xml": f"<p {a}><a:p><a:r><a:t>Title</a:t></a:r></a:p></p>"})
    assert "Title" in f.read({"path": "c.pptx"})


def test_entity_bombs_and_binaries_are_refused(box):
    f, root = box
    _zip(root / "bomb.docx", {"word/document.xml": '<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'})
    (root / "x.bin").write_bytes(b"\0\1\2" * 50)
    (root / "y.pdf").write_bytes(b"%PDF-1.7")
    for n in ("bomb.docx", "x.bin", "y.pdf"):
        with pytest.raises(ToolError):
            f.read({"path": n})


def test_folders_are_saved_without_touching_the_rest(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('# mine\nprofile = "instant"\n\n[files]\nfolders = [\n  "x",  # old\n]\n\n[limits]\nmax_steps = 9\n')
    onboard.save_folders(["C:\\Users\\Me\\Docs", "~/ü"], p)
    cfg = config.load(p)
    assert cfg.files["folders"] == ["C:\\Users\\Me\\Docs", "~/ü"] and cfg.limits["max_steps"] == 9
    assert p.read_text(encoding="utf-8").startswith("# mine")


def test_a_whole_task_with_files(box):
    f, root = box
    from jester_core.tools import ToolBox

    script = [{"action": "tool", "name": "files.read", "args": {"path": "Reports/june.csv"}},
              {"action": "tool", "name": "files.write", "args": {"path": "summary.md", "text": "June: 42"}},
              {"action": "tool", "name": "files.delete", "args": {"path": "todo.txt"}},
              {"action": "done", "summary": "Wrote it", "success": True}]
    ui = UI(approve=True)
    a, fake, dev = agent(script, ui)
    a.tools = ToolBox(f.tools())
    res = a.run("summarise june.csv into summary.md and delete todo.txt")
    assert res.success and (root / "summary.md").read_text() == "June: 42" and not (root / "todo.txt").exists()
    assert [c for _, c in ui.approvals] == ["delete"] and dev.performed == []
    a, fake, dev = agent([script[2], script[3]], UI(approve=True))
    a.tools = ToolBox(f.tools())
    (root / "todo.txt").write_bytes(b"x")
    a.run("summarise june.csv")
    assert (root / "todo.txt").exists()  # you never asked to delete anything
