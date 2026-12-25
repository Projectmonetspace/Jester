"""Attach files to a GitHub release and keep its notes true: they only name files that are really there.

    python packaging/release_notes.py v1.2.3 dist        attach everything in dist/, then update the notes
    python packaging/release_notes.py v1.2.3             only update the notes

RELEASE_NOTES.md marks the parts that speak about files: <!-- files:NAME --> … <!-- /files:NAME -->. In such a part, a table
row stays only if the first file it names in `backticks` is attached, and a bullet that ends in <!-- needs: FILE --> only if
that file is. The rest of the notes is never touched, so what you changed on GitHub stays. A release published on
GitHub without any text gets all of it.

The Android, desktop and Mac workflows run this at the same time, each when its own files are ready.
"""
from __future__ import annotations

import fnmatch
import json
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

TEMPLATE = Path(__file__).with_name("RELEASE_NOTES.md")
PART = re.compile(r"<!-- files:(\w+) -->\n(.*?)<!-- /files:\1 -->", re.S)
NEEDS = re.compile(r"\s*<!-- needs: (\S+) -->")


def _there(name: str, version: str, assets: list[str]) -> bool:
    return bool(fnmatch.filter(assets, name.replace("<version>", version)))


def _part(text: str, version: str, assets: list[str]) -> str:
    out = []
    for block in re.split(r"(?m)^(?=[|-] ?)", text):              # a table row, or a bullet with the lines that belong to it
        if need := NEEDS.search(block):
            if not _there(need[1], version, assets):
                continue
            block = NEEDS.sub("", block)
        elif block.startswith("|") and (name := re.search(r"`([^`]+)`", block)) and not _there(name[1], version, assets):
            continue
        out.append(block)
    return "".join(out)


def render(body: str, version: str, assets: list[str], template: str | None = None) -> str:
    """The notes with their marked parts written again for these files."""
    parts = {m[1]: m[2] for m in PART.finditer(template or TEMPLATE.read_text(encoding="utf-8"))}
    return PART.sub(lambda m: f"<!-- files:{m[1]} -->\n{_part(parts.get(m[1], m[2]), version, assets)}<!-- /files:{m[1]} -->",
                    body.replace("\r\n", "\n"))


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def _edit(tag: str, notes: str, run: Callable[..., str]) -> None:
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "notes.md"
        f.write_text(notes, encoding="utf-8")
        run("release", "edit", tag, "--notes-file", str(f))


def _look(tag: str, run: Callable[..., str]) -> tuple[str, list[str]]:
    r = json.loads(run("release", "view", tag, "--json", "body,assets"))
    return r["body"].replace("\r\n", "\n"), sorted(a["name"] for a in r["assets"])


def update(tag: str, run: Callable[..., str] = gh, wait: Callable[[float], None] = time.sleep) -> None:
    """Another workflow may attach files or write the notes at the same moment, so look again until nothing is left to change."""
    for i in range(10):
        body, assets = _look(tag, run)
        notes = render(body if body.strip() else TEMPLATE.read_text(encoding="utf-8"), tag.removeprefix("v"), assets)
        if notes.strip() == body.strip():
            return
        _edit(tag, notes, run)
        wait(1 + i)
    raise SystemExit("The release notes kept changing. Run this job again.")


def publish(tag: str, files: list[str], run: Callable[..., str] = gh, wait: Callable[[float], None] = time.sleep) -> None:
    with tempfile.TemporaryDirectory() as d:
        first = Path(d) / "notes.md"
        first.write_text(render(TEMPLATE.read_text(encoding="utf-8"), tag.removeprefix("v"), []), encoding="utf-8")
        try:                                                     # another workflow may make it at the same moment
            run("release", "create", tag, "--title", f"Jester {tag}", "--notes-file", str(first))
        except subprocess.CalledProcessError:
            run("release", "view", tag)
    run("release", "upload", tag, *files, "--clobber")
    update(tag, run, wait)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        publish(sys.argv[1], sorted(str(p) for p in Path(sys.argv[2]).iterdir()))
    else:
        update(sys.argv[1])
