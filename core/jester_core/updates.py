"""Is there a newer Jester? Asks GitHub only when you do: nothing is checked, sent or installed by itself."""
from __future__ import annotations

import re

import httpx

from . import __version__

REPO = "Projectmonetspace/Jester"
API = f"https://api.github.com/repos/{REPO}/releases/latest"


def parts(version: str) -> tuple[int, ...]:
    """(0, 6, 0) for "v0.6.0" and "0.6.0-dev"; () for anything else."""
    m = re.match(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:$|[-+.])", version)
    return tuple(int(x) for x in m.groups()) if m else ()


def page(version: str) -> str:
    return f"https://github.com/{REPO}/releases/tag/v{version}"


def newer(client: httpx.Client | None = None, have: str = __version__) -> str:
    """The newest released version if it is newer than this one, else "". Raises httpx.HTTPError or ValueError."""
    c = client or httpx.Client(timeout=10, headers={"User-Agent": "jester", "Accept": "application/vnd.github+json"})
    with c:
        r = c.get(API)
        r.raise_for_status()
        doc = r.json()
    found = parts(str(doc.get("tag_name") if isinstance(doc, dict) else ""))
    if not found:
        raise ValueError("GitHub didn't name a version")
    return ".".join(map(str, found)) if found > parts(have) else ""   # built from numbers only: safe in a link


def check(client: httpx.Client | None = None, have: str = __version__) -> tuple[str, str]:
    """What to tell you, and the page to open (or "")."""
    try:
        new = newer(client, have)
    except (httpx.HTTPError, ValueError) as e:
        return f"Couldn't ask GitHub for the newest version ({type(e).__name__}).", ""
    return (f"Jester {new} is out. You have {have}.", page(new)) if new else (f"You have the newest version ({have}).", "")
