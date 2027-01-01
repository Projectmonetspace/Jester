"""Put a finished file in its place without ever writing over one that came there meanwhile."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def publish_new(tmp: Path, target: Path) -> None:
    """Move tmp to target in one step. FileExistsError, and tmp is still there, if something has that name by now."""
    if sys.platform == "win32":
        os.rename(tmp, target)              # never replaces there
        return
    try:
        os.link(tmp, target)
    except FileExistsError:
        raise
    except OSError:                         # a disk without hard links (FAT, some network folders): the name is taken first, then filled
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            with os.fdopen(fd, "wb") as out, open(tmp, "rb") as src:
                shutil.copyfileobj(src, out)
        except OSError:
            target.unlink(missing_ok=True)  # ours, half full
            raise
    os.unlink(tmp)


def stamp(p: Path) -> tuple[int, int, int] | None:
    """Which version of a file this is. None: there is none."""
    try:
        s = os.stat(p)
    except OSError:
        return None
    return s.st_ino, s.st_size, s.st_mtime_ns


def free_name(target: Path) -> Path:
    """"Clinics.xlsx" is taken: "Clinics (2).xlsx"."""
    n = 2
    while (p := target.with_name(f"{target.stem} ({n}){target.suffix}")).exists():
        n += 1
    return p
