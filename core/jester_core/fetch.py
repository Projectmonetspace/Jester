"""Download one file that Jester will load: a fixed version, over https only, checked against a fixed SHA-256 before
anything opens it. Whatever fails a check is deleted."""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

MAX_HOPS = 5


class BadDownload(RuntimeError):
    """The file couldn't be fetched, or isn't the one Jester expects; the message is for the user."""


def fetch(url: str, dest: Path, *, sha256: str, size: int, on_progress: Callable[[float], None] = lambda part: None,
          client: Any = None) -> Path:
    """Get `url` into `dest`. Raises BadDownload, leaving no file, unless it is exactly `size` bytes with this SHA-256."""
    import httpx

    own = client is None
    c = client or httpx.Client(timeout=30)
    try:
        return _fetch(c, url, dest, sha256, size, on_progress)
    except httpx.HTTPError as e:
        raise BadDownload(f"The download failed: {e or type(e).__name__}. Try again.") from e
    finally:
        if own:
            c.close()


def _fetch(c: Any, url: str, dest: Path, sha256: str, size: int, on_progress: Callable[[float], None]) -> Path:
    for _ in range(MAX_HOPS):
        if urlsplit(url).scheme != "https":                 # also where a redirect points to
            raise BadDownload("The download was not over a secure (https) connection, so Jester stopped it.")
        with c.stream("GET", url, follow_redirects=False) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers.get("location", ""))
                continue
            r.raise_for_status()
            digest, got, ok = hashlib.sha256(), 0, False
            try:
                with open(dest, "wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        got += len(chunk)
                        if got > size:
                            break
                        digest.update(chunk)
                        f.write(chunk)
                        on_progress(got / size)
                ok = got == size and digest.hexdigest() == sha256
            finally:
                if not ok:
                    dest.unlink(missing_ok=True)
            if not ok:
                raise BadDownload("The file that arrived is not the one Jester expects, so it was deleted and not used. Try again.")
            return dest
    raise BadDownload("The download was redirected too many times, so Jester stopped it.")


def intact(folder: Path, files: dict[str, str]) -> bool:
    """Every file is there and unchanged since it was checked in."""
    try:
        for name, sha in files.items():
            with open(folder / name, "rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                    return False
    except OSError:
        return False
    return True
