"""Word, Excel, PowerPoint and PDF files: made, read back, and changed without losing what was there. Made-up content."""
from __future__ import annotations

import threading
import zipfile

import docx
import openpyxl
import pptx
import pypdf
import pytest
from jester_core.tools import ToolError, documents
from jester_core.tools.files import Files
from jester_desktop import runner  # noqa: F401 - says how PDFs are drawn
from jester_desktop.app import ensure_qapp

REPORT = """# Garden report

The **tomatoes** did well, the *beans* did not.

- Water at six
- नमस्ते पौधे

1. Dig
2. Sow

| Plant | Kilos |
|---|---|
| Tomato | 12.5 |
| Bean | 3 |

---

## Next year
More sun.

1. Plan again"""


@pytest.fixture
def files(tmp_path):
    (tmp_path / "docs").mkdir()
    return Files([str(tmp_path / "docs")], tmp_path / "bin")


def tool(files, name):
    return next(t for t in files.tools() if t.name == name)


def make(files, name, text=REPORT):
    said = tool(files, "docs.write").run({"path": name, "text": text}, None)
    return files.roots[0] / name, said


def edit(files, name, *changes, **kw):
    return tool(files, "docs.edit").run({"path": name, "changes": list(changes), **kw}, None)


def test_a_word_file(files):
    p, said = make(files, "report.docx")
    d = docx.Document(str(p))
    assert [x.text for x in d.paragraphs if x.style.name == "Heading 1"] == ["Garden report"] and "Created" in said
    assert any(r.bold and r.text == "tomatoes" for x in d.paragraphs for r in x.runs)
    assert d.tables[0].cell(1, 1).text == "12.5" and "नमस्ते" in files.read({"path": "report.docx"})
    nums = [x._p.pPr.numPr.numId.val for x in d.paragraphs if x.style.name == "List Number" and x._p.pPr.numPr is not None]
    assert len(set(nums)) == 2                                   # the second list begins at 1 again


def test_words_in_several_formats_are_replaced_and_keep_their_look(files):
    p = files.roots[0] / "letter.docx"
    d = docx.Document()
    par = d.add_paragraph("Dear ")
    par.add_run("Mr ").bold = True
    par.add_run("Rao").italic = True
    par.add_run(", thanks, Mr Rao.")
    d.add_table(1, 1).cell(0, 0).text = "Mr Rao"
    d.sections[0].header.paragraphs[0].text = "To Mr Rao"
    d.save(str(p))
    before = p.read_bytes()
    said = edit(files, "letter.docx", {"find": "Mr Rao", "replace": "Dr Iyer"}, {"append": "## P.S.\nSee you."})
    d = docx.Document(str(p))
    assert d.paragraphs[0].text == "Dear Dr Iyer, thanks, Dr Iyer." and "4×" in said
    assert [r.text for r in d.paragraphs[0].runs if r.bold] == ["Dr Iyer"] and d.tables[0].cell(0, 0).text == "Dr Iyer"
    assert d.sections[0].header.paragraphs[0].text == "To Dr Iyer" and d.paragraphs[-1].text == "See you."
    assert next(files.bin.rglob("letter.docx")).read_bytes() == before       # the old one is in the bin


def test_a_workbook(files):
    p, said = make(files, "costs.xlsx", "# May\nItem,Cost,Phone\nSeeds,12.50,+91 98765\nPots,7,007\nAll,=SUM(B2:B3)\n# June\n| Item | Cost |\n|---|---|\n| Soil | 4 |")
    wb = openpyxl.load_workbook(str(p))
    assert wb.sheetnames == ["May", "June"] and "sheet May with 4 rows" in said
    m = wb["May"]
    assert (m["B2"].value, m["B3"].value, m["C2"].value, m["C3"].value, m["B4"].value) == (12.5, 7, "+91 98765", "007", "=SUM(B2:B3)")
    assert wb["June"]["B2"].value == 4 and "=SUM(B2:B3)" in files.read({"path": "costs.xlsx"})
    edit(files, "costs.xlsx", {"cell": "B2", "value": "15"}, {"sheet": "june", "row": ["Hose", "20"]}, {"find": "Pots", "replace": "Big pots"},
         {"append": "# July\nItem,Cost\nRake,9"})
    wb = openpyxl.load_workbook(str(p))
    assert wb["May"]["B2"].value == 15 and wb["May"]["A3"].value == "Big pots" and wb["June"]["B3"].value == 20 and wb["July"]["B2"].value == 9


def test_line_five_is_row_five(files):
    wb = openpyxl.Workbook()
    wb.active["A5"] = "here"
    wb.save(str(files.roots[0] / "gap.xlsx"))
    assert files.read({"path": "gap.xlsx"}).split("\n")[5] == "here"           # after the line with the sheet's name


@pytest.mark.parametrize("formula", ['=WEBSERVICE("http://x.example")', "=cmd|' /C calc'!A0", "='[other.xlsx]S'!A1", '=IMAGE("https://x")'])
def test_formulas_that_reach_out_are_refused(files, formula):
    with pytest.raises(ToolError, match="fetch or start"):
        make(files, "bad.xlsx", "| a |\n|---|\n| " + formula.replace("|", "\\|") + " |")
    assert not list(files.roots[0].iterdir())                                   # nothing half-made is left


def test_a_workbook_with_a_chart_is_left_alone(files):
    p = files.roots[0] / "chart.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append([1, 2])
    c = openpyxl.chart.BarChart()
    c.add_data(openpyxl.chart.Reference(wb.active, min_col=1, min_row=1, max_col=2))
    wb.active.add_chart(c, "D1")
    wb.save(str(p))
    before = p.read_bytes()
    with pytest.raises(ToolError, match="charts"):
        edit(files, "chart.xlsx", {"cell": "A1", "value": 5})
    assert p.read_bytes() == before


def test_slides(files):
    p, said = make(files, "talk.pptx", "# Bees\n- They **dance**\n- They work\nNotes: smile here\n# Numbers\n| Year | Hives |\n|---|---|\n| 2025 | 4 |\n# End")
    s = pptx.Presentation(str(p))
    assert "3 slides" in said and [x.shapes.title.text for x in s.slides] == ["Bees", "Numbers", "End"]
    assert s.slides[0].notes_slide.notes_text_frame.text == "smile here"
    assert [par.text for par in s.slides[0].placeholders[1].text_frame.paragraphs] == ["They dance", "They work"]
    edit(files, "talk.pptx", {"find": "Bees", "replace": "Honey bees"}, {"delete_slide": 2}, {"append": "# Thanks\n- Bye"})
    s = pptx.Presentation(str(p))
    assert [x.shapes.title.text for x in s.slides] == ["Honey bees", "End", "Thanks"]


def test_a_pdf_also_from_a_tasks_own_thread(files):
    ensure_qapp()
    out = []
    t = threading.Thread(target=lambda: out.append(make(files, "report.pdf")))
    t.start()
    t.join(30)
    p, said = out[0]
    text = " ".join(files.read({"path": "report.pdf"}).split())       # how the words are spaced depends on the computer's fonts
    assert "2 pages" in said and "Garden report" in text and "Tomato" in text and "Next year" in text.split("[page 2]")[1]
    assert pypdf.PdfReader(str(p)).metadata.title == "Garden report"
    make(files, "more.pdf", "# Extra")
    edit(files, "report.pdf", {"merge": "more.pdf"}, {"pages": "3,1"}, {"rotate": 90}, save_as="new.pdf")
    r = pypdf.PdfReader(str(files.roots[0] / "new.pdf"))
    assert len(r.pages) == 2 and "Extra" in r.pages[0].extract_text() and r.pages[0].rotation == 90
    assert len(pypdf.PdfReader(str(p)).pages) == 2                              # the original is as it was
    for bad, why in (({"pages": "9"}, "only 2 pages"), ({"find": "a", "replace": "b"}, "can't be changed"), ({"fill": {"x": 1}}, "no field")):
        with pytest.raises(ToolError, match=why):
            edit(files, "report.pdf", bad)


def test_what_asks_you_first(files):
    make(files, "a.docx")
    w, e = tool(files, "docs.write"), tool(files, "docs.edit")
    assert w.check({"path": "new.docx", "text": ""}) is None and "Replace" in w.check({"path": "a.docx", "text": ""}).prompt
    assert "Change" in e.check({"path": "a.docx", "changes": []}).prompt and e.check({"path": "a.docx", "changes": [], "save_as": "b.docx"}) is None
    assert "Replace" in e.check({"path": "a.docx", "changes": [], "save_as": "a.docx"}).prompt


def test_all_changes_or_none(files):
    p, _ = make(files, "a.docx")
    before = p.read_bytes()
    with pytest.raises(ToolError, match="nothing was changed"):
        edit(files, "a.docx", {"find": "Garden", "replace": "Park"}, {"find": "not there", "replace": "x"})
    assert p.read_bytes() == before and len(list(files.roots[0].iterdir())) == 1


def test_what_it_refuses(files, tmp_path):
    with pytest.raises(ToolError, match="outside"):
        make(files, str(tmp_path / "other.docx"))
    with pytest.raises(ToolError, match="works with"):
        make(files, "macro.docm")
    with pytest.raises(ToolError, match="hidden"):
        make(files, "a.docx", "card [hidden card number]")
    (files.roots[0] / "broken.docx").write_bytes(b"not a zip")
    with pytest.raises(ToolError, match="isn't a file I can read"):
        edit(files, "broken.docx", {"append": "x"})
    with zipfile.ZipFile(files.roots[0] / "odd.docx", "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(ToolError, match="couldn't work with"):
        edit(files, "odd.docx", {"append": "x"})
    (files.roots[0] / "bad.pdf").write_bytes(b"%PDF-1.4 nonsense")
    with pytest.raises(ToolError, match="couldn't read|no text"):
        files.read({"path": "bad.pdf"})


def test_the_libraries_wait_until_they_are_needed():
    import subprocess
    import sys
    code = "import sys, jester_desktop.app; print([m for m in ('docx','openpyxl','pptx','pypdf','lxml') if m in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60).stdout.strip() == "[]"


def test_pages():
    assert documents.pages("1-3,5", 6) == [0, 1, 2, 4] and documents.pages("4-", 5) == [3, 4] and documents.pages("3-1", 3) == [2, 1, 0]
