"""Downloads Jester loads later: fixed version, https only, checked before use, and nothing kept that fails."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import httpx
import pytest
from jester_core import spec
from jester_core.fetch import BadDownload, fetch, intact

BODY = b"the wake word files" * 1000
SHA = hashlib.sha256(BODY).hexdigest()
URL = "https://files.example/model-1.0.zip"


def get(tmp_path: Path, handler, url: str = URL, sha: str = SHA, size: int = len(BODY), **kw) -> tuple[Path, list[str]]:
    asked: list[str] = []

    def handle(r: httpx.Request) -> httpx.Response:
        asked.append(str(r.url))
        return handler(r)
    dest = tmp_path / "model.zip"
    try:
        fetch(url, dest, sha256=sha, size=size, client=httpx.Client(transport=httpx.MockTransport(handle)), **kw)
    finally:
        get.asked = asked  # type: ignore[attr-defined]
    return dest, asked


def test_the_right_file_is_kept(tmp_path):
    seen: list[float] = []
    dest, asked = get(tmp_path, lambda r: httpx.Response(200, content=BODY), on_progress=seen.append)
    assert dest.read_bytes() == BODY and asked == [URL] and seen[-1] == 1.0


@pytest.mark.parametrize("body", [BODY[:-1] + b"X", BODY[:-1], BODY + b"X", b"", b"<html>Sign in to this Wi-Fi</html>"])
def test_a_changed_short_or_long_file_is_deleted(tmp_path, body):
    with pytest.raises(BadDownload, match="not the one Jester expects"):
        get(tmp_path, lambda r: httpx.Response(200, content=body))
    assert list(tmp_path.iterdir()) == []


def test_a_download_that_breaks_off_leaves_nothing(tmp_path):
    def broken():
        yield BODY[:500]
        raise httpx.ReadError("connection lost")
    with pytest.raises(BadDownload, match="connection lost"):
        get(tmp_path, lambda r: httpx.Response(200, content=broken()))
    assert list(tmp_path.iterdir()) == []


def test_a_plain_http_address_is_never_asked(tmp_path):
    with pytest.raises(BadDownload, match="secure"):
        get(tmp_path, lambda r: httpx.Response(200, content=BODY), url="http://files.example/model-1.0.zip")
    assert get.asked == [] and list(tmp_path.iterdir()) == []


def test_a_redirect_to_http_is_not_followed(tmp_path):
    with pytest.raises(BadDownload, match="secure"):
        get(tmp_path, lambda r: httpx.Response(302, headers={"location": "http://files.example/other.zip"}))
    assert get.asked == [URL]


def test_a_redirect_over_https_is_followed_but_not_for_ever(tmp_path):
    def handler(r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=BODY) if r.url.path == "/b" else httpx.Response(302, headers={"location": "/b"})
    dest, asked = get(tmp_path, handler)
    assert dest.read_bytes() == BODY and asked == [URL, "https://files.example/b"]
    dest.unlink()
    with pytest.raises(BadDownload, match="too many times"):
        get(tmp_path, lambda r: httpx.Response(302, headers={"location": "/again"}))


def test_an_error_page_is_not_a_file(tmp_path):
    with pytest.raises(BadDownload, match="404"):
        get(tmp_path, lambda r: httpx.Response(404, content=BODY))
    assert list(tmp_path.iterdir()) == []


def test_intact(tmp_path):
    (tmp_path / "a").write_bytes(BODY)
    assert intact(tmp_path, {"a": SHA})
    assert not intact(tmp_path, {"a": SHA, "b": SHA})
    (tmp_path / "a").write_bytes(BODY + b" ")
    assert not intact(tmp_path, {"a": SHA})


def test_every_download_jester_makes_is_pinned():
    doc = spec.load_json("wake.json")
    for d in (*doc["models"].values(), doc["android_library"]):
        assert d["url"].startswith("https://") and re.search(r"\d+\.\d+", d["url"].rsplit("/", 1)[-1])
        assert re.fullmatch(r"[0-9a-f]{64}", d["sha256"]) and d["bytes"] > 1_000_000 and d["files"]
        assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in d["files"].values())
