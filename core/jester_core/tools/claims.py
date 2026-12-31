"""Two tasks, one file. Several tasks may run side by side, and a file is the thing they can spoil for each other.

- What a task changes is its own until it ends: another task that wants to change it (or the folder it is in) is told so.
- A file that changed after a task read it isn't written over from what that task remembers: it has to read it again.
- A document that is open in Word, Excel, PowerPoint or LibreOffice isn't changed behind that program's back.

Checked at the moment of writing, after your approval, because minutes may lie between.
"""
from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import Tool, ToolError

READS = {"files.read": ("path",)}
WRITES = {"files.write": ("path",), "docs.write": ("path",), "docs.edit": ("save_as", "path"), "files.move": ("from", "to"),
          "files.delete": ("path",), "places.list": ("path",)}
OFFICE = {".docx", ".xlsx", ".pptx"}


def open_elsewhere(p: Path) -> bool:
    """The small lock file that Office and LibreOffice put beside a document while it is open."""
    if p.suffix.lower() not in OFFICE:
        return False
    names = [f"~${p.name}", f".~lock.{p.name}#", *([f"~${p.name[2:]}"] if len(p.name) > 8 else [])]   # Word drops two letters
    return any((p.parent / n).exists() for n in names)


def _stamp(p: Path) -> tuple[int, int] | None:
    try:
        st = p.stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


class Claims:
    """Which task is changing which file. One for all tasks of a running Jester."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owner: dict[Path, View] = {}

    def take(self, view: View, p: Path) -> None:
        with self._lock:
            for other, owner in self._owner.items():
                if owner is not view and (other == p or other in p.parents or p in other.parents):
                    raise ToolError(f"another task is changing {other.name} right now. Leave it, use another file name, or end with what "
                                    "you have")
            self._owner[p] = view

    def release(self, view: View) -> None:
        with self._lock:
            self._owner = {p: o for p, o in self._owner.items() if o is not view}


class View:
    """The file tools as one task has them."""

    def __init__(self, claims: Claims, files: Any) -> None:
        self.claims, self.files = claims, files
        self.seen: dict[Path, tuple[int, int] | None] = {}

    def release(self) -> None:
        self.claims.release(self)
        self.seen.clear()

    def tools(self, tools: Iterable[Tool]) -> list[Tool]:
        return [replace(t, run=self._run(t)) if t.name in READS or t.name in WRITES else t for t in tools]

    def _paths(self, args: dict[str, Any], keys: Iterable[str]) -> list[Path]:
        return [p for k in keys if args.get(k) and (p := self.files._try(args[k])) is not None]

    def _run(self, tool: Tool) -> Any:
        run = tool.run

        def reading(args: dict[str, Any], cancel: Any = None) -> str:
            before = [(p, _stamp(p)) for p in self._paths(args, READS[tool.name])]
            out = run(args, cancel)
            self.seen.update(before)            # taken before reading: a change half-way counts as one
            return out

        def writing(args: dict[str, Any], cancel: Any = None) -> str:
            keys = WRITES[tool.name]
            if tool.name == "docs.edit" and args.get("save_as"):
                keys = ("save_as",)
            paths = self._paths(args, keys)
            for p in paths:
                if open_elsewhere(p):
                    raise ToolError(f"{p.name} is open in another program. Ask the user to close it there, or write to another name")
                self.claims.take(self, p)
            read = [*paths, *(self._paths(args, ("path",)) if tool.name == "docs.edit" else [])]
            for p in read:
                if p in self.seen and self.seen[p] != _stamp(p):
                    raise ToolError(f"{p.name} was changed by someone else after you read it. Read it again first")
            out = run(args, cancel)
            self.seen.update((p, _stamp(p)) for p in paths if p.exists())
            return out

        return reading if tool.name in READS else writing
