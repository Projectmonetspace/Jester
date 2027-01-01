"""File tools: list, find, read, write, move and delete inside folders you allow, and nowhere else.

Off until you allow a folder (`[files] folders`, `jester files allow ~/Documents`, or Tools in the tray menu).

- Every path is resolved (links followed) and must lie inside an allowed folder; hidden and key files never open.
- Reading, creating new files and folders, and moving without replacing run without asking: you allowed the folder.
- Replacing a file, deleting, and writing or opening anything that can run always need your click.
- Delete moves the file to Jester's bin (<data dir>/bin), so it can be brought back; the bin keeps 30 days.
- What a file says is sent to the model you chose, like the screen is.
"""

from __future__ import annotations

import csv
import fnmatch
import heapq
import io
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from .. import privacy
from ..paths import config_dir, data_dir
from ..safefile import publish_new, stamp
from . import Ask, Tool, ToolError, documents

log = logging.getLogger(__name__)

PAGE_CHARS = 5500                 # one files.read; the next page starts where it stopped
MAX_READ_BYTES = 20_000_000
MAX_WRITE_CHARS = 200_000
MAX_LIST = 150
MAX_WALK = 50_000                 # files looked at by one search
MAX_FOUND = 40                    # of them shown
BIN_DAYS = 30

SECRET_NAMES = ("*.pem", "*.key", "*.pfx", "*.p12", "*.kdbx", "*.keystore", "*.jks", "id_rsa*", "id_ed25519*", "id_ecdsa*",
                "*.ovpn", "credentials*", "secrets*", "secret.*", "passwords*", "password.*", "wallet.dat", "*.env")
_SECRET = re.compile("|".join(fnmatch.translate(os.path.normcase(x)) for x in SECRET_NAMES)).match
PROGRAM_DATA = {"appdata", "application data", "programdata", "system volume information"}  # logins, app settings
RUNS = {".exe", ".msi", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".hta", ".scr",
        ".lnk", ".url", ".reg", ".sh", ".bash", ".zsh", ".command", ".app", ".desktop", ".jar", ".py", ".pyw", ".rb",
        ".pl", ".php", ".dll", ".so", ".dylib", ".appimage", ".deb", ".rpm", ".pkg", ".dmg", ".iso", ".workflow",
        ".scpt", ".docm", ".xlsm", ".pptm", ".xll", ".service", ".plist"}


class Files:
    def __init__(self, folders: list[str], bin_dir: Path | None = None, keep_days: int = BIN_DAYS) -> None:
        self.keep_days = keep_days
        self.roots = [Path(f).expanduser().resolve() for f in folders if str(f).strip()]
        self.bin = bin_dir or data_dir() / "bin"
        self._asked: dict[Path, Any] = {}       # a file, and which version of it there was when you could still say no

    # ---------------------------------------------------------------- paths

    def _where(self, raw: Any, must_exist: bool = True) -> Path:
        text = str(raw or "").strip().strip('"')
        if not text or text in (".", "/"):
            if len(self.roots) == 1:
                return self.roots[0]
            raise ToolError("which folder? One of: " + ", ".join(map(str, self.roots)))
        p = Path(text).expanduser()
        if not p.is_absolute():
            # "Reports/june.csv" or "Documents/Reports/june.csv": looked for in each allowed folder
            tries = [r / p for r in self.roots]
            tries += [r.joinpath(*p.parts[1:]) for r in self.roots if p.parts[0].lower() == r.name.lower()]
            p = next((t for t in tries if t.exists()), None) or \
                next((t for t in reversed(tries) if t.parent.exists()), tries[0])
        real = p.resolve()
        root = next((r for r in self.roots if real == r or r in real.parents), None)
        if root is None:
            raise ToolError(f"{text} is outside the folders you may use: " + ", ".join(map(str, self.roots)))
        parts = real.relative_to(root).parts
        hidden = any(part.startswith((".", "$")) or part.lower() in PROGRAM_DATA for part in parts) or \
            (root == Path.home().resolve() and parts[:1] == ("Library",))
        own = any(d == real or d in real.parents for d in (config_dir().resolve(), data_dir().resolve()))
        if hidden or own or any(fnmatch.fnmatch(real.name.lower(), pat) for pat in SECRET_NAMES):
            raise ToolError(f"{real.name} may hold keys or settings, so Jester never opens it")
        if must_exist and not real.exists():
            raise ToolError(f"{text} doesn't exist; use files.find or files.list")
        return real

    def show(self, p: Path) -> str:
        """Short name for people: the allowed folder's name plus the rest."""
        for r in self.roots:
            if p == r or r in p.parents:
                return str(Path(r.name) / p.relative_to(r))
        return str(p)

    # ---------------------------------------------------------------- reading

    def list(self, args: dict[str, Any], cancel: Any = None) -> str:
        if not str(args.get("path") or "").strip() and len(self.roots) > 1:
            return "Folders you may use:\n" + "\n".join(str(r) for r in self.roots)
        d = self._where(args.get("path"))
        if not d.is_dir():
            raise ToolError(f"{self.show(d)} is a file; use files.read")
        total = 0

        def shown(entries: Iterable[os.DirEntry[str]]) -> Iterator[tuple[bool, str, int, os.DirEntry[str]]]:
            nonlocal total
            for i, e in enumerate(entries):
                if i == 0:
                    Path(e).is_file()       # asks the disk, which fails in a folder that can't be entered; e.is_file() needn't
                is_file = _is_file(e)
                if not e.name.startswith("."):
                    total += 1
                    yield is_file, e.name.lower(), i, e     # i: names that differ only in case keep the disk's order

        with os.scandir(d) as entries:
            first = heapq.nsmallest(MAX_LIST, shown(entries))       # sorted, without keeping or formatting the rest
        rows = [_row(e, e.name) for *_, e in first]
        extra = f"\n… and {total - MAX_LIST} more" if total > MAX_LIST else ""
        return f"{d}:\n" + ("\n".join(rows) + extra if rows else "(empty)")

    def find(self, args: dict[str, Any], cancel: threading.Event | None = None) -> str:
        want = str(args.get("query") or "").strip().lower()
        if not want:
            raise ToolError("what should I look for? Give query (part of a name, or *.pdf)")
        bases = [self._where(args["path"])] if args.get("path") else self.roots
        inside = bool(args.get("inside"))
        pattern = want if any(c in want for c in "*?") else ""
        words = want.split()
        hits: list[tuple[float, str]] = []
        for path, is_file in self._walk(bases, cancel):
            low = os.path.basename(path).lower()
            ok = fnmatch.fnmatch(low, pattern) if pattern else all(w in low for w in words)
            if not ok and inside and is_file:
                ok = _contains(Path(path), want)
            if ok:
                try:
                    hits.append((os.stat(path).st_mtime, path))
                except OSError:
                    continue
        if not hits:
            return f"Nothing matches “{want}”." + ("" if inside else " inside: true also looks in the text of files.")
        # The newest first; of equally new ones the row decides, so those at the edge are written out too.
        last = heapq.nlargest(MAX_FOUND, (when for when, _ in hits))[-1]
        rows = sorted(((when, _row(Path(p), str(Path(p)))) for when, p in hits if when >= last), reverse=True)[:MAX_FOUND]
        more = f"\n… and {len(hits) - MAX_FOUND} more" if len(hits) > MAX_FOUND else ""
        return "\n".join(row for _, row in rows) + more

    def _walk(self, bases: list[Path], cancel: threading.Event | None) -> Iterator[tuple[str, bool]]:
        """(path, is it a file) of everything a search may look at. Stops at MAX_WALK entries and when you stop the task."""
        seen = 0
        for base in bases:
            for folder, dirs, names in os.walk(base):
                dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__")]
                for i, n in enumerate(names + dirs):
                    seen += 1
                    if seen > MAX_WALK or (cancel is not None and cancel.is_set()):
                        return
                    if not n.startswith(".") and not _SECRET(os.path.normcase(n.lower())):
                        yield os.path.join(folder, n), i < len(names)

    def read(self, args: dict[str, Any], cancel: Any = None) -> str:
        p = self._where(args.get("path"))
        if p.is_dir():
            return self.list({"path": str(p)})
        text = read_text(p)
        try:
            start = max(0, int(args.get("start") or 0))
        except (TypeError, ValueError):
            start = 0
        part = text[start: start + PAGE_CHARS]
        end = start + len(part)
        tail = f"\n[characters {start}–{end} of {len(text)}; next page: start={end}]" if end < len(text) else ""
        return (part or "(empty)") + tail

    # ---------------------------------------------------------------- changing

    def write(self, args: dict[str, Any], cancel: Any = None) -> str:
        p = self._where(args.get("path"), must_exist=False)
        text = str(args.get("text") if args.get("text") is not None else "")
        if privacy.mark() in text:
            raise ToolError("the text has “[hidden …]” in it, which stands for something kept from you; writing it would destroy the "
                            "original. Ask the user to do this part")
        if len(text) > MAX_WRITE_CHARS:
            raise ToolError(f"too long: at most {MAX_WRITE_CHARS} characters at once; use append for the rest")
        if p.is_dir():
            raise ToolError(f"{self.show(p)} is a folder")
        p.parent.mkdir(parents=True, exist_ok=True)
        if args.get("append") and p.exists():
            self._asked.pop(p, None)
            with open(p, "a", encoding="utf-8", newline="") as f:
                f.write(text)
            return f"Added {len(text)} characters to {p}"
        old = self._still(p)
        tmp = p.with_name(f"{p.name}.{threading.get_ident()}.jester-tmp")
        try:
            tmp.write_text(text, encoding="utf-8", newline="")
            if old:
                self._to_bin(p, copy=True)
                os.replace(tmp, p)
            else:
                publish_new(tmp, p)
        except FileExistsError:
            raise ToolError(self._came(p)) from None
        finally:
            tmp.unlink(missing_ok=True)
        return f"{'Replaced' if old else 'Created'} {p} ({len(text)} characters)"

    # ---------------------------------------------------------------- Word, Excel, PowerPoint, PDF

    def _still(self, p: Path) -> bool:
        """Is there a file to replace? ToolError if it isn't the one that was there when you were (or weren't) asked."""
        now = stamp(p)
        if p in self._asked and (was := self._asked.pop(p)) != now:
            raise ToolError(self._came(p) if was is None else f"{self.show(p)} was changed by another program meanwhile; read it again")
        return now is not None

    def _came(self, p: Path) -> str:
        return f"another program made {self.show(p)} meanwhile; it was left alone. Pick another name, or ask the user to replace it"

    def make_doc(self, args: dict[str, Any], cancel: Any = None) -> str:
        p = self._doc(args.get("path"), must_exist=False)
        old = self._still(p)
        p.parent.mkdir(parents=True, exist_ok=True)
        text = str(args.get("text") or "")
        try:
            said = documents.save(lambda tmp: documents.make(tmp, text), p, lambda x: self._to_bin(x, copy=True), read_text, new=not old)
        except FileExistsError:
            raise ToolError(self._came(p)) from None
        return f"{'Replaced' if old else 'Created'} {p}: {said}"

    def edit_doc(self, args: dict[str, Any], cancel: Any = None) -> str:
        src = self._doc(args.get("path"))
        to = self._doc(args["save_as"], must_exist=False) if args.get("save_as") else src
        if to.suffix.lower() != src.suffix.lower():
            raise ToolError("save_as must keep the same kind of file")
        if src.stat().st_size > MAX_READ_BYTES * 3:
            raise ToolError(f"{src.name} is too big")
        old = self._still(to)
        to.parent.mkdir(parents=True, exist_ok=True)
        try:
            said = documents.save(lambda tmp: documents.edit(src, args.get("changes"), tmp, self._where), to,
                                  lambda x: self._to_bin(x, copy=True), read_text, new=not old)
        except FileExistsError:
            raise ToolError(self._came(to)) from None
        return f"Changed {to}: {said}" + ("" if to != src else f" (the old one is kept for {self.keep_days} days)")

    def _doc(self, raw: Any, must_exist: bool = True) -> Path:
        p = self._where(raw, must_exist)
        if p.is_dir() or p.suffix.lower() not in documents.KINDS:
            raise ToolError("this works with .docx, .xlsx, .pptx and .pdf files")
        return p

    def _note(self, p: Path) -> None:
        if len(self._asked) > 50:
            self._asked.clear()
        self._asked[p] = stamp(p)

    def _check_edit(self, args: dict[str, Any]) -> Ask | None:
        to = self._try(args.get("save_as") or args.get("path"))
        if to is None:
            return None
        self._note(to)
        if self._asked[to] is None:
            return None
        return Ask("other", f"Replace {self.show(to)}?" if args.get("save_as") else f"Change {self.show(to)}?")

    def move(self, args: dict[str, Any], cancel: Any = None) -> str:
        src = self._where(args.get("from"))
        dst = self._where(args.get("to"), must_exist=False)
        if src in self.roots:
            raise ToolError("that is a whole allowed folder; I only move things inside it")
        if dst.is_dir() or str(args.get("to") or "").endswith(("/", "\\")):
            dst = dst / src.name
        if dst.exists() and dst != src:
            raise ToolError(f"{self.show(dst)} already exists; pick another name")
        if dst == src or src in dst.parents:
            raise ToolError("the two places are the same")
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:                                    # a file that comes to that place only now is not written over
            if src.is_dir():
                shutil.copytree(src, dst) if args.get("copy") else shutil.move(str(src), str(dst))
            else:
                tmp = dst.with_name(f"{dst.name}.{threading.get_ident()}.jester-tmp")
                try:
                    shutil.copy2(src, tmp) if args.get("copy") or src.stat().st_dev != dst.parent.stat().st_dev else None
                    publish_new(tmp if tmp.exists() else src, dst)
                    if not args.get("copy"):
                        src.unlink(missing_ok=True)
                finally:
                    tmp.unlink(missing_ok=True)
        except FileExistsError:
            raise ToolError(self._came(dst)) from None
        if args.get("copy"):
            return f"Copied {src} to {dst}"
        return f"Moved {src} to {dst}"

    def delete(self, args: dict[str, Any], cancel: Any = None) -> str:
        p = self._where(args.get("path"))
        if p in self.roots:
            raise ToolError("I never delete a whole allowed folder")
        kept = self._to_bin(p)
        return f"Deleted {p} (kept for {self.keep_days} days in {kept})"

    def open(self, args: dict[str, Any], cancel: Any = None) -> str:
        p = self._where(args.get("path"))
        if p.is_file() and _runs(p):
            raise ToolError("that file is a program or script; I don't start those")
        if sys.platform == "win32":
            os.startfile(str(p))  # type: ignore[attr-defined]  # noqa: S606
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)],  # noqa: S603
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return f"Opened {p}; it appears on the screen in a moment"

    def _to_bin(self, p: Path, copy: bool = False) -> Path:
        self.bin.mkdir(parents=True, exist_ok=True)
        self.empty_old()
        kept = self.bin / time.strftime("%Y%m%d-%H%M%S")
        n = 0
        while kept.exists():
            n += 1
            kept = kept.with_name(kept.name.split("_")[0] + f"_{n}")
        kept.mkdir()
        if copy:
            shutil.copy2(p, kept / p.name)
        else:
            shutil.move(str(p), str(kept / p.name))
        return kept / p.name

    def empty_old(self, now: float | None = None) -> int:
        """Remove what has been in the bin longer than keep_days. Only folders the bin itself named are touched."""
        cutoff = (now if now is not None else time.time()) - self.keep_days * 86400
        gone = 0
        for d in self.bin.iterdir() if self.bin.is_dir() else ():
            if re.fullmatch(r"\d{8}-\d{6}(_\d+)?", d.name) and d.is_dir() and not d.is_symlink():
                when = time.mktime(time.strptime(d.name[:15], "%Y%m%d-%H%M%S"))
                if when < cutoff:
                    shutil.rmtree(d, ignore_errors=True)
                    gone += 1
        return gone

    # ---------------------------------------------------------------- what needs your click

    def _check_write(self, args: dict[str, Any]) -> Ask | None:
        p = self._try(args.get("path"))
        if p is None:
            return None  # the call itself fails with the reason
        self._note(p)
        if _runs(p):
            return Ask("other", f"Write a file that can run: {self.show(p)}?")
        if self._asked[p] is not None and not args.get("append"):
            return Ask("other", f"Replace {self.show(p)}?")
        return None

    def _check_move(self, args: dict[str, Any]) -> Ask | None:
        p = self._try(args.get("to"))
        return Ask("other", f"Make a file that can run: {self.show(p)}?") if p is not None and _runs(p) else None

    def _check_delete(self, args: dict[str, Any]) -> Ask | None:
        p = self._try(args.get("path"))
        if p is None:
            return None
        what = f"the folder {self.show(p)} and everything in it" if p.is_dir() else self.show(p)
        return Ask("delete", f"Delete {what}?")

    def _try(self, raw: Any) -> Path | None:
        try:
            return self._where(raw, must_exist=False)
        except (ToolError, OSError, ValueError):
            return None

    def tools(self) -> list[Tool]:
        if not self.roots:
            return []

        def wrap(fn: Any) -> Any:
            def run(args: dict[str, Any], cancel: Any = None) -> str:
                try:
                    return fn(args, cancel)
                except OSError as e:
                    raise ToolError(f"{type(e).__name__}: {e.strerror or e}") from None
            return run

        def schema(need: list[str], **props: str) -> dict[str, Any]:
            return {"type": "object", "required": need, "additionalProperties": False,
                    "properties": {k: {"type": v} for k, v in props.items()}}

        where = ", ".join(str(r) for r in self.roots[:4])
        return [
            Tool("files.list", f"What is in a folder. Allowed folders: {where}"[:MAX_DOC_ROOTS], schema([], path="string"),
                 wrap(self.list)),
            Tool("files.find", "Find files by part of the name or a pattern like *.pdf, newest first; inside: true also "
                 "searches their text", schema(["query"], query="string", path="string", inside="boolean"), wrap(self.find)),
            Tool("files.read", "Read a text, CSV, code, Word, Excel, PowerPoint or PDF file; long ones come in pages",
                 schema(["path"], path="string", start="integer"), wrap(self.read)),
            Tool("files.write", "Create a file (.txt, .md, .csv, .html…) with this text; append: true adds to the end",
                 schema(["path", "text"], path="string", text="string", append="boolean"), wrap(self.write),
                 self._check_write, writes=True),
            Tool("docs.write", "Create a Word, Excel, PowerPoint or PDF file (.docx .xlsx .pptx .pdf). text is Markdown: # headings, "
                 "- points, 1. points, **bold**, | tables |, --- new page. PowerPoint: each # Title is a slide, Notes: … its notes. "
                 "Excel: CSV or tables, # Name starts a sheet, =SUM(B2:B9) is a formula",
                 schema(["path", "text"], path="string", text="string"), wrap(self.make_doc), self._check_write, writes=True),
            Tool("docs.edit", "Change such a file; files.read it first. changes, done in order: {find, replace} or {append: text as in "
                 "docs.write}; Excel also {cell: \"B2\", value, sheet} {row: [..], sheet}; PowerPoint {delete_slide: 3}; PDF only "
                 "{pages: \"1-3,5\"} {merge: path} {rotate: 90} {fill: {field: value}}. save_as keeps the original",
                 {"type": "object", "required": ["path", "changes"], "additionalProperties": False,
                  "properties": {"path": {"type": "string"}, "changes": {"type": "array"}, "save_as": {"type": "string"}}},
                 wrap(self.edit_doc), self._check_edit, writes=True),
            Tool("files.move", "Move or rename a file or folder; copy: true keeps the original",
                 {"type": "object", "required": ["from", "to"], "additionalProperties": False,
                  "properties": {"from": {"type": "string"}, "to": {"type": "string"}, "copy": {"type": "boolean"}}},
                 wrap(self.move), self._check_move, writes=True),
            Tool("files.delete", "Delete a file or folder (the user is asked)", schema(["path"], path="string"),
                 wrap(self.delete), self._check_delete, writes=True),
            Tool("files.open", "Open a file or folder in its usual app, so it is on the screen",
                 schema(["path"], path="string"), wrap(self.open), writes=True),
        ]


MAX_DOC_ROOTS = 400


def _runs(p: Path) -> bool:
    return any(s.lower() in RUNS for s in p.suffixes[-2:])


def _size(n: float) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _is_file(e: os.DirEntry[str]) -> bool:
    try:
        return e.is_file()
    except OSError:                 # a link in a circle is no file; one into a forbidden folder still fails
        return Path(e).is_file()


def _row(p: Path | os.DirEntry[str], name: str) -> str:
    try:
        st = os.stat(p)             # not DirEntry.stat(): on Windows its size and date can be old
        day = time.strftime("%Y-%m-%d", time.localtime(st.st_mtime))
        return f"{name}/  {day}" if stat.S_ISDIR(st.st_mode) else f"{name}  {_size(st.st_size)}  {day}"
    except OSError:
        return name


def _contains(p: Path, want: str) -> bool:
    try:
        return p.stat().st_size <= 2_000_000 and want in read_text(p).lower()
    except (ToolError, OSError):
        return False


# ------------------------------------------------------------------ text out of files (standard library only)

def read_text(p: Path) -> str:
    size = p.stat().st_size
    if size > MAX_READ_BYTES:
        raise ToolError(f"{p.name} is {_size(size)}, too big to read")
    ext = p.suffix.lower()
    if ext in (".docx", ".xlsx", ".pptx"):
        try:
            return _office(p, ext)
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as e:
            raise ToolError(f"couldn't read {p.name}: {e}") from None
    data = p.read_bytes()
    if ext == ".pdf" or data[:5] == b"%PDF-":
        try:
            return documents.pdf_text(p)
        except (ToolError, OSError):
            raise
        except Exception as e:  # noqa: BLE001 - damaged in one of many ways
            raise ToolError(f"couldn't read {p.name} ({type(e).__name__}); files.open it and read it on the screen") from None
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    if b"\0" in data[:8192]:
        raise ToolError(f"{p.name} is not a text file")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _xml(z: zipfile.ZipFile, name: str) -> ElementTree.Element:
    info = z.getinfo(name)
    if info.file_size > 60_000_000:
        raise ToolError("the document is too big to read")
    raw = z.read(name)
    if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw[:2000]:  # office files never have one; an entity bomb does
        raise ToolError("the document has an unexpected format")
    return ElementTree.fromstring(raw)


def _tag(e: ElementTree.Element) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _paragraphs(root: ElementTree.Element) -> list[str]:
    out = []
    for para in root.iter():
        if _tag(para) == "p":
            bits = [("\t" if _tag(t) == "tab" else t.text or "") for t in para.iter() if _tag(t) in ("t", "tab")]
            out.append("".join(bits))
    return out


def _office(p: Path, ext: str) -> str:
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        if ext == ".docx":
            return "\n".join(_paragraphs(_xml(z, "word/document.xml")))
        if ext == ".pptx":
            slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                            key=lambda n: int(re.findall(r"\d+", n)[-1]))
            return "\n\n".join(f"Slide {i}\n" + "\n".join(t for t in _paragraphs(_xml(z, n)) if t.strip())
                               for i, n in enumerate(slides, 1))
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in _xml(z, "xl/sharedStrings.xml"):
                shared.append("".join(t.text or "" for t in si.iter() if _tag(t) == "t"))
        sheets = sorted((n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        titles = [e.get("name", "") for e in _xml(z, "xl/workbook.xml").iter() if _tag(e) == "sheet"]
        out = []
        for i, n in enumerate(sheets):
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            at = 1
            for row in (e for e in _xml(z, n).iter() if _tag(e) == "row"):
                cells: list[str] = []
                num = int(row.get("r") or at)
                for _ in range(min(num - at, 200)):      # empty rows aren't in the file; line 5 must be row 5
                    buf.write("\n")
                at = num + 1
                for c in (e for e in row if _tag(e) == "c"):
                    col = _column(c.get("r", ""))
                    if col is not None and col < 500:
                        cells += [""] * (col - len(cells))
                    v = next((x.text or "" for x in c if _tag(x) == "v"), "")
                    if c.get("t") == "s" and v.isdigit() and int(v) < len(shared):
                        v = shared[int(v)]
                    elif c.get("t") == "inlineStr":
                        v = "".join(t.text or "" for t in c.iter() if _tag(t) == "t")
                    elif not v and (f := next((x.text for x in c if _tag(x) == "f"), "")):
                        v = "=" + f                      # not worked out yet: Excel does that when it opens the file
                    cells.append(v)
                w.writerow(cells)
            out.append(f"Sheet: {titles[i] if i < len(titles) else i + 1}\n{buf.getvalue()}")
        return "\n".join(out)


def _column(ref: str) -> int | None:
    n = 0
    for ch in ref:
        if ch.isalpha():
            n = n * 26 + ord(ch.upper()) - 64
        else:
            break
    return n - 1 if n else None
