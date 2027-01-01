"""Word, Excel, PowerPoint and PDF files: made from plain text, and changed in place (docs.write, docs.edit).

The text is a little Markdown: "# Heading", "- point", "1. point", "**bold**", "*italic*", "| a | b |" tables, "---" for a new
page. For slides every "# Title" starts one, and "Notes: …" are its speaker notes. For Excel it is CSV or tables, and
"# Name" starts a sheet.

A file is changed on a copy, read back, and only then put in the old one's place; the old one goes to Jester's bin. What a
library would silently lose (the charts of a workbook, for example) is refused instead. The libraries (python-docx, openpyxl,
python-pptx, pypdf) are loaded only when one of these files is touched.
"""
from __future__ import annotations

import csv
import html
import io
import os
import re
import warnings
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .. import privacy
from ..safefile import publish_new
from . import ToolError

KINDS = (".docx", ".xlsx", ".pptx", ".pdf")
MAX_CHARS = 200_000
MAX_CELLS = 200_000
MAX_UNPACKED = 300_000_000
make_pdf: Callable[[str, Path, str], None] | None = None      # (html, where to, title): the desktop app draws PDFs with Qt


def _need(module: str) -> Any:
    import importlib

    try:
        return importlib.import_module(module)
    except ImportError:
        raise ToolError(f"the part for this kind of file isn't installed ({module})") from None


# ------------------------------------------------------------------------------ the text

Span = tuple[str, bool, bool]                                 # words, bold, italic


def spans(text: str) -> list[Span]:
    out: list[Span] = []
    for part in re.split(r"(\*\*[^*\n]+\*\*|(?<![\w*])\*[^*\s][^*\n]*\*(?![\w*]))", text):
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append((part[2:-2], True, False))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append((part[1:-1], False, True))
        elif part:
            out.append((part, False, False))
    return out


def plain(text: str) -> str:
    return "".join(s for s, _, _ in spans(text))


def blocks(text: str) -> Iterator[tuple[str, Any]]:
    """("h1".."h3", words) ("bullet", words) ("number", words) ("table", rows) ("break", "") ("p", words)"""
    lines = text.replace("\r\n", "\n").split("\n")
    i, para = 0, []

    def flush() -> Iterator[tuple[str, Any]]:
        if para:
            yield "p", " ".join(para)
            para.clear()
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("|") and s.count("|") >= 2:
            yield from flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", lines[i].strip().strip("|"))]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            wide = max(map(len, rows), default=0)
            if rows:
                yield "table", [r + [""] * (wide - len(r)) for r in rows]
            continue
        if m := re.match(r"(#{1,3})\s+(.+)", s):
            yield from flush()
            yield f"h{len(m[1])}", m[2]
        elif m := re.match(r"[-*•]\s+(.+)", s):
            yield from flush()
            yield "bullet", m[1]
        elif m := re.match(r"\d{1,3}[.)]\s+(.+)", s):
            yield from flush()
            yield "number", m[1]
        elif re.fullmatch(r"-{3,}|\*{3,}", s):
            yield from flush()
            yield "break", ""
        elif s:
            para.append(s)
        else:
            yield from flush()
        i += 1
    yield from flush()


def _value(text: Any) -> Any:
    """What a cell gets: a number for a number, a formula for "=…", else the words."""
    if text is None or isinstance(text, (bool, int, float)):
        return text
    s = str(text).strip()
    if s.startswith("="):
        if re.search(r"\b(WEBSERVICE|FILTERXML|RTD|CALL|REGISTER(\.ID)?|EXEC|IMAGE|IMPORT\w+)\s*\(|\|.*!|\[[^\]]*\.(xls|csv)|https?:|\\\\", s, re.I):
            raise ToolError(f"I don't write formulas that fetch or start something: {s[:60]}")
        return s
    if re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d{1,10})?", s):       # not 007, a phone number with +, or a card number
        return float(s) if "." in s else int(s)
    return s


def _sheets(text: str) -> list[tuple[str, list[list[str]]]]:
    out: list[tuple[str, list[list[str]]]] = []
    name, lines = "Sheet1", []

    def flush() -> None:
        body = "\n".join(lines).strip("\n")
        if body or (out == [] and name != "Sheet1"):
            tables = [r for kind, rows in blocks(body) if kind == "table" for r in rows] if body.lstrip().startswith("|") else None
            out.append((name, tables if tables is not None else list(csv.reader(io.StringIO(body)))))
        lines.clear()
    for line in text.replace("\r\n", "\n").split("\n"):
        if m := re.match(r"#{1,3}\s+(.+)", line.strip()):
            flush()
            name = re.sub(r"[\[\]:*?/\\]", " ", plain(m[1])).strip()[:31] or "Sheet"
        else:
            lines.append(line)
    flush()
    return out


# ------------------------------------------------------------------------------ making

def _docx_add(doc: Any, text: str) -> int:
    def fill(par: Any, words: str) -> None:
        for s, bold, italic in spans(words):
            run = par.add_run(s)
            run.bold, run.italic = bold or None, italic or None
    n = 0
    fresh = True                    # numbering starts again after anything that isn't a numbered point
    for kind, what in blocks(text):
        n += 1
        if kind[0] == "h":
            fill(_style(doc, f"Heading {kind[1]}"), what)
        elif kind == "bullet":
            fill(_style(doc, "List Bullet"), what)
        elif kind == "number":
            par = _style(doc, "List Number")
            if fresh:
                _restart(doc, par)
            fill(par, what)
        elif kind == "table":
            t = doc.add_table(rows=0, cols=len(what[0]))
            if "Table Grid" in [s.name for s in doc.styles]:
                t.style = "Table Grid"
            for r, row in enumerate(what):
                for cell, words in zip(t.add_row().cells, row):
                    fill(cell.paragraphs[0], words)
                    if r == 0:
                        for run in cell.paragraphs[0].runs:
                            run.bold = True
            doc.add_paragraph()
        elif kind == "break":
            doc.add_page_break()
        else:
            fill(doc.add_paragraph(), what)
        fresh = kind != "number"
    return n


def _style(doc: Any, name: str) -> Any:
    try:
        return doc.add_paragraph(style=name)
    except KeyError:                # somebody's own template without it
        return doc.add_paragraph()


def _restart(doc: Any, par: Any) -> None:
    """A second numbered list begins at 1 again, not where the first one ended."""
    try:
        from docx.oxml.ns import qn

        numbering = doc.part.numbering_part.element
        num_id = par.style.element.pPr.numPr.numId.val
        abstract = next(x for x in numbering.findall(qn("w:num")) if x.numId == num_id).abstractNumId.val
        num = numbering.add_num(abstract)
        num.add_lvlOverride(ilvl=0).add_startOverride(1)
        pr = par._p.get_or_add_pPr().get_or_add_numPr()
        pr.get_or_add_ilvl().val, pr.get_or_add_numId().val = 0, num.numId
    except (AttributeError, KeyError, StopIteration, NotImplementedError):
        pass


def _slides(prs: Any, text: str) -> int:
    from pptx.util import Pt

    made, body, empty = 0, None, True             # empty: nothing is written in the slide's text yet
    slide: Any = None

    def layout(i: int) -> Any:
        ls = prs.slide_layouts
        return ls[i] if i < len(ls) else ls[0]

    def begin(title: str) -> Any:
        nonlocal made, body, empty
        made, empty = made + 1, True
        s = prs.slides.add_slide(layout(1))
        if s.shapes.title is not None:
            s.shapes.title.text = plain(title)
        body = next((p for p in s.placeholders if p.placeholder_format.idx == 1 and p.has_text_frame), None)
        return s

    def line(words: str, level: int) -> None:
        nonlocal empty
        if body is None:
            return
        tf = body.text_frame
        par, empty = tf.paragraphs[0] if empty else tf.add_paragraph(), False
        par.level = level
        for s, bold, italic in spans(words):
            run = par.add_run()
            run.text, run.font.bold, run.font.italic = s, bold or None, italic or None
    for kind, what in blocks(text):
        if kind == "h1" or slide is None:
            slide = begin(what if kind in ("h1", "h2", "h3") else "")
            if kind in ("h1", "h2", "h3"):
                continue
        if kind == "p" and (m := re.match(r"(?:speaker )?notes?:\s*(.+)", what, re.I | re.S)):
            slide.notes_slide.notes_text_frame.text = plain(m[1])
        elif kind == "table":
            rows = what[:30]
            w, h = prs.slide_width, prs.slide_height
            shape = slide.shapes.add_table(len(rows), len(rows[0]), int(w * 0.06), int(h * 0.28), int(w * 0.88), int(h * 0.07) * len(rows))
            for r, row in enumerate(rows):
                for c, words in enumerate(row):
                    cell = shape.table.cell(r, c)
                    cell.text = plain(words)
                    for par in cell.text_frame.paragraphs:
                        par.font.size = Pt(14)
            if body is not None and empty:          # no empty "Click to add text" under the table
                body._element.getparent().remove(body._element)
                body = None
        elif kind != "break":
            line(what, 0)
    return made


def to_html(text: str) -> str:
    def words(t: str) -> str:
        return "".join(("<b>" if b else "") + ("<i>" if i else "") + html.escape(s) + ("</i>" if i else "") + ("</b>" if b else "")
                       for s, b, i in spans(t))
    out, open_, brk = [], "", ""
    for kind, what in blocks(text):
        tag = {"bullet": "ul", "number": "ol"}.get(kind, "")
        if open_ and tag != open_:
            out.append(f"</{open_}>")
            open_ = ""
        if tag:
            if not open_:
                out.append(f"<{tag}>")
                open_ = tag
            out.append(f"<li>{words(what)}</li>")
        elif kind[0] == "h":
            out.append(f"<{kind}{brk}>{words(what)}</{kind}>")
            brk = ""
        elif kind == "table":
            rows = "".join("<tr>" + "".join(f"<{'th' if r == 0 else 'td'}>{words(c)}</{'th' if r == 0 else 'td'}>" for c in row) + "</tr>"
                           for r, row in enumerate(what))
            out.append(f'<table border="1" cellspacing="0" cellpadding="5" width="100%">{rows}</table><p></p>')
        elif kind == "break":
            brk = ' style="page-break-before: always"'
        else:
            out.append(f"<p{brk}>{words(what)}</p>")
            brk = ""
    return "\n".join(out) + (f"</{open_}>" if open_ else "")


def make(p: Path, text: str) -> str:
    """Write a new file of the kind its name says. What is in it, in a few words."""
    if len(text) > MAX_CHARS:
        raise ToolError(f"too long: at most {MAX_CHARS} characters at once; docs.edit can append the rest")
    if privacy.mark() in text:
        raise ToolError("the text has “[hidden …]” in it, which stands for something kept from you. Ask the user to do this part")
    ext = p.suffix.lower()
    title = next((plain(w) for k, w in blocks(text) if k == "h1"), p.stem)[:200]
    if ext == ".docx":
        doc = _need("docx").Document()
        n = _docx_add(doc, text)
        doc.core_properties.title, doc.core_properties.author, doc.core_properties.comments = title, "", ""
        doc.save(str(p))
        return f"{n} paragraphs and tables"
    if ext == ".xlsx":
        xl = _need("openpyxl")
        wb, sheets = xl.Workbook(), _sheets(text)
        wb.remove(wb.active)
        if sum(len(r) for _, rows in sheets for r in rows) > MAX_CELLS:
            raise ToolError("too many cells for one go")
        for name, rows in sheets or [("Sheet1", [])]:
            ws = wb.create_sheet(name)
            for row in rows:
                ws.append([_value(c) for c in row])
            if len(rows) > 1:
                for c in ws[1]:
                    c.font = xl.styles.Font(bold=True)
                ws.freeze_panes = "A2"
            for i, col in enumerate(ws.iter_cols(values_only=True), 1):
                ws.column_dimensions[xl.utils.get_column_letter(i)].width = min(60, max((len(str(v)) for v in col if v is not None), default=8) + 2)
        wb.properties.creator, wb.properties.title = "", title
        wb.save(str(p))
        return ", ".join(f"sheet {n} with {len(r)} rows" for n, r in sheets) or "empty"
    if ext == ".pptx":
        pptx = _need("pptx")
        prs = pptx.Presentation()
        prs.slide_width, prs.slide_height = pptx.util.Inches(13.333), pptx.util.Inches(7.5)
        _fit_layouts(prs)
        n = _slides(prs, text)
        prs.core_properties.title, prs.core_properties.author = title, ""
        prs.save(str(p))
        return f"{n} slides"
    if ext == ".pdf":
        if make_pdf is None:
            raise ToolError("PDFs can only be made by the desktop app; make a .docx instead")
        make_pdf(to_html(text), p, title)
        return f"{len(_need('pypdf').PdfReader(str(p)).pages)} pages"
    raise ToolError("the name must end in .docx, .xlsx, .pptx or .pdf; for other text files use files.write")


def _fit_layouts(prs: Any) -> None:
    """The library's own template is 4:3: stretch its places to the wide slide."""
    k = prs.slide_width / 9144000
    for part in [prs.slide_master, *prs.slide_layouts]:
        for sh in part.placeholders:
            if sh._element.xpath("./p:spPr/a:xfrm"):
                sh.left, sh.width = int(sh.left * k), int(sh.width * k)


# ------------------------------------------------------------------------------ changing

def _swap(runs: list[Any], find: str, put: str) -> int:
    """Replace words that may be spread over differently formatted pieces; the new words look like the first piece."""
    text = "".join(r.text or "" for r in runs)
    hits = [m.start() for m in re.finditer(re.escape(find), text)]
    for at in reversed(hits):
        end, pos, first = at + len(find), 0, True
        for r in runs:
            t = r.text or ""
            a, b = max(at, pos), min(end, pos + len(t))
            if a < b:
                r.text = t[: a - pos] + (put if first else "") + t[b - pos:]
                first = False
            pos += len(t)
    return len(hits)


def _check_zip(p: Path) -> list[str]:
    try:
        with zipfile.ZipFile(p) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise ToolError("the document is too big")
            return z.namelist()
    except zipfile.BadZipFile:
        raise ToolError(f"{p.name} isn't a file I can read (it may have a password)") from None


def _find(c: dict[str, Any]) -> tuple[str, str] | None:
    if "find" not in c:
        return None
    find, put = str(c["find"]), str(c.get("replace") if c.get("replace") is not None else "")
    if not find:
        raise ToolError("find is empty")
    return find, put


def _edit_docx(src: Path, changes: list[dict[str, Any]], to: Path) -> list[str]:
    docx = _need("docx")
    from docx.oxml.ns import qn
    from docx.text.run import Run

    doc, said = docx.Document(str(src)), []
    parts = [doc.element.body]
    for s in doc.sections:
        parts += [x._element for x in (s.header, s.footer) if not x.is_linked_to_previous]
    for c in changes:
        if (f := _find(c)) is not None:
            n = sum(_swap([Run(r, doc) for r in par.iter(qn("w:r"))], *f) for part in parts for par in part.iter(qn("w:p")))
            if not n:
                raise ToolError(f"“{f[0][:60]}” isn't in the document; nothing was changed. files.read shows its text")
            said.append(f"replaced “{f[0][:40]}” {n}×")
        elif c.get("append"):
            said.append(f"added {_docx_add(doc, str(c['append']))} paragraphs at the end")
        else:
            raise ToolError("for Word a change is {find, replace} or {append}")
    doc.save(str(to))
    return said


LOSES = {"xl/charts/": "charts", "xl/pivotTables/": "pivot tables", "xl/vbaProject": "macros", "xl/externalLinks/": "links to other workbooks",
         "xl/slicers/": "slicers", "xl/diagrams/": "diagrams", "xl/drawings/drawing": "pictures or shapes", "xl/threadedComments/": "comment threads"}


def _edit_xlsx(src: Path, changes: list[dict[str, Any]], to: Path) -> list[str]:
    names = _check_zip(src)
    lost = sorted({what for part, what in LOSES.items() if any(n.startswith(part) for n in names)})
    if lost:
        raise ToolError(f"this workbook has {' and '.join(lost)}, which would be lost. Change it in Excel on the screen instead")
    xl = _need("openpyxl")
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        wb = xl.load_workbook(str(src))
    if any("will be removed" in str(w.message) for w in warned):
        raise ToolError("this workbook uses features that would be lost. Change it in Excel on the screen instead")
    said = []

    def sheet(c: dict[str, Any]) -> Any:
        name = str(c.get("sheet") or "")
        if not name:
            return wb.active
        got = next((s for s in wb.worksheets if s.title.casefold() == name.casefold()), None)
        if got is None:
            raise ToolError(f"there is no sheet {name}; there are: {', '.join(wb.sheetnames)}")
        return got
    for c in changes:
        if (f := _find(c)) is not None:
            n = 0
            for ws in [sheet(c)] if c.get("sheet") else wb.worksheets:
                for row in ws.iter_rows():
                    for cell in row:
                        if isinstance(cell.value, str) and not cell.value.startswith("=") and f[0] in cell.value:
                            n += cell.value.count(f[0])
                            cell.value = _value(cell.value.replace(*f))
                        elif isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool) and str(cell.value) == f[0]:
                            n, cell.value = n + 1, _value(f[1])
            if not n:
                raise ToolError(f"“{f[0][:60]}” isn't in the workbook; nothing was changed")
            said.append(f"replaced “{f[0][:40]}” {n}×")
        elif c.get("cell"):
            ref, ws = str(c["cell"]).upper().replace("$", ""), sheet(c)
            if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}", ref):
                raise ToolError(f"{ref} isn't a cell like B2")
            ws[ref].value = _value(c.get("value"))
            said.append(f"{ws.title}!{ref} = {str(c.get('value'))[:40]}")
        elif isinstance(c.get("row"), list):
            ws = sheet(c)
            ws.append([_value(v) for v in c["row"]])
            said.append(f"added row {ws.max_row} to {ws.title}")
        elif c.get("append"):
            for name, rows in _sheets(str(c["append"])):
                if any(s.title.casefold() == name.casefold() for s in wb.worksheets) and name != "Sheet1":
                    raise ToolError(f"there is a sheet {name} already")
                ws = wb.active if name == "Sheet1" else wb.create_sheet(name)
                for row in rows:
                    ws.append([_value(v) for v in row])
                said.append(f"added {len(rows)} rows to {ws.title}")
        else:
            raise ToolError("for Excel a change is {cell, value}, {row: [...]}, {find, replace} or {append}; sheet names the sheet")
    wb.save(str(to))
    return said


def _shapes(shapes: Any) -> Iterator[Any]:
    for sh in shapes:
        if sh.shape_type == 6:                                       # a group
            yield from _shapes(sh.shapes)
        else:
            yield sh


def _edit_pptx(src: Path, changes: list[dict[str, Any]], to: Path) -> list[str]:
    _check_zip(src)
    prs, said = _need("pptx").Presentation(str(src)), []
    for c in changes:
        if (f := _find(c)) is not None:
            n = 0
            for s in prs.slides:
                frames = [sh.text_frame for sh in _shapes(s.shapes) if sh.has_text_frame]
                frames += [cell.text_frame for sh in _shapes(s.shapes) if getattr(sh, "has_table", False) for row in sh.table.rows for cell in row.cells]
                if s.has_notes_slide and s.notes_slide.notes_text_frame is not None:
                    frames.append(s.notes_slide.notes_text_frame)
                n += sum(_swap(list(par.runs), *f) for tf in frames for par in tf.paragraphs)
            if not n:
                raise ToolError(f"“{f[0][:60]}” isn't on any slide; nothing was changed")
            said.append(f"replaced “{f[0][:40]}” {n}×")
        elif c.get("append"):
            said.append(f"added {_slides(prs, str(c['append']))} slides at the end")
        elif c.get("delete_slide"):
            i, ids = int(c["delete_slide"]), prs.slides._sldIdLst
            if not 1 <= i <= len(ids):
                raise ToolError(f"there is no slide {i}; there are {len(ids)}")
            prs.part.drop_rel(ids[i - 1].rId)
            ids.remove(ids[i - 1])
            prs.part.rename_slide_parts([x.rId for x in ids])        # else the next new slide takes the name of an old one
            said.append(f"deleted slide {i}")
        else:
            raise ToolError("for PowerPoint a change is {find, replace}, {append} or {delete_slide: number}")
    prs.save(str(to))
    return said


def pages(spec: str, count: int) -> list[int]:
    """ "1-3,5" → [0, 1, 2, 4] """
    out: list[int] = []
    for part in str(spec).replace(" ", "").split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d*))?", part)
        if m is None:
            raise ToolError(f"{part!r} isn't a page or a range like 2-5")
        a, b = int(m[1]), int(m[2] or count) if "-" in part else int(m[1])
        if not (1 <= a <= count and 1 <= b <= count):
            raise ToolError(f"there are only {count} pages")
        out += range(a - 1, b) if a <= b else range(a - 1, b - 2, -1)
    return out


def _pdf(p: Path) -> Any:
    r = _need("pypdf").PdfReader(str(p))
    if r.is_encrypted and not r.decrypt(""):
        raise ToolError(f"{p.name} has a password")
    return r


def _edit_pdf(src: Path, changes: list[dict[str, Any]], to: Path, where: Callable[[Any], Path]) -> list[str]:
    pypdf = _need("pypdf")
    said = []
    w = pypdf.PdfWriter(clone_from=_pdf(src))
    for c in changes:
        if c.get("pages"):
            want, new = pages(c["pages"], len(w.pages)), pypdf.PdfWriter()
            for i in want:
                new.add_page(w.pages[i])
            w = new
            said.append(f"kept pages {c['pages']}")
        elif c.get("merge"):
            other = where(c["merge"])
            if other.suffix.lower() != ".pdf":
                raise ToolError("only a PDF can be merged into a PDF")
            w.append(_pdf(other))
            said.append(f"added {other.name}")
        elif c.get("rotate") is not None:
            turn = int(c["rotate"])
            if turn % 90:
                raise ToolError("rotate is 90, 180 or 270")
            for pg in w.pages:
                pg.rotate(turn)
            said.append(f"turned by {turn}°")
        elif isinstance(c.get("fill"), dict):
            have = w.get_fields() or {}
            wrong = [k for k in c["fill"] if k not in have]
            if wrong:
                raise ToolError(f"there is no field {wrong[0]!r}; there are: {', '.join(list(have)[:40]) or 'none'}")
            for pg in w.pages:
                if "/Annots" in pg:
                    w.update_page_form_field_values(pg, {k: str(v) for k, v in c["fill"].items()}, auto_regenerate=False)
            w.set_need_appearances_writer(True)
            said.append(f"filled in {', '.join(c['fill'])}")
        else:
            raise ToolError("for a PDF a change is {pages: \"1-3,5\"}, {merge: path}, {rotate: 90} or {fill: {field: value}}; "
                            "the words of a PDF can't be changed")
    with open(to, "wb") as fh:
        w.write(fh)
    return said


def edit(src: Path, changes: Any, to: Path, where: Callable[[Any], Path]) -> str:
    """Apply the changes to a copy at `to`. All of them, or none."""
    if not isinstance(changes, list) or not changes or not all(isinstance(c, dict) for c in changes) or len(changes) > 200:
        raise ToolError("changes is a list like [{\"find\": \"old\", \"replace\": \"new\"}]")
    if privacy.mark() in str(changes):
        raise ToolError("the changes have “[hidden …]” in them, which stands for something kept from you. Ask the user to do this part")
    ext = src.suffix.lower()
    if ext == ".pdf":
        said = _edit_pdf(src, changes, to, where)
    else:
        _check_zip(src)
        said = {".docx": _edit_docx, ".xlsx": _edit_xlsx, ".pptx": _edit_pptx}[ext](src, changes, to)
    return "; ".join(said)


def pdf_text(p: Path, limit: int = 400_000) -> str:
    out: list[str] = []
    total = 0
    r = _pdf(p)
    for i, pg in enumerate(r.pages, 1):
        t = re.sub(r"[ \t\u00a0]+", " ", pg.extract_text() or "").strip()
        out.append(f"[page {i}]\n{t}")
        total += len(t)
        if total > limit:
            out.append(f"[… {len(r.pages) - i} more pages]")
            break
    if not total:
        raise ToolError("this PDF has no text in it (it is probably scanned); files.open it and read it on the screen")
    fields = r.get_fields() or {}
    if fields:
        out.append("[form fields] " + ", ".join(f"{k}={v.get('/V', '')}" for k, v in list(fields.items())[:80]))
    return "\n\n".join(out)


def save(work: Callable[[Path], str], p: Path, keep_old: Callable[[Path], Any], read_back: Callable[[Path], str],
         new: bool = False) -> str:
    """Do the work on a file beside `p`, read it back, and only then put it in place. new: nobody said yes to replacing a file, so one
    that came there meanwhile stays (FileExistsError)."""
    tmp = p.with_name(f".{p.stem[:80]}.jester-tmp{p.suffix.lower()}")
    try:
        try:
            said = work(tmp)
            try:
                read_back(tmp)
            except ToolError as e:
                if "no text in it" not in str(e):
                    raise
        except (ToolError, OSError):
            raise
        except Exception as e:  # noqa: BLE001 - a damaged or odd file: many kinds of error, one meaning
            raise ToolError(f"couldn't work with {p.name}: {type(e).__name__}: {str(e)[:120]}") from None
        if new:
            publish_new(tmp, p)
            return said
        if p.exists():
            keep_old(p)
        try:
            os.replace(tmp, p)
        except PermissionError:
            raise ToolError(f"{p.name} is open in another program; ask the user to close it") from None
        return said
    finally:
        tmp.unlink(missing_ok=True)
