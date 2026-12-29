"""Offline checks for a single public GGUF. The body is synthetic and never loaded."""
import hashlib

import httpx
import pytest

from jester_desktop import cli, model_download as download

BODY = b"GGUF" + bytes(130_000)
SHA = hashlib.sha256(BODY).hexdigest()
REV = "a" * 40


def invoke(tmp_path, reply, **changes):
    target = tmp_path / "test.gguf"
    args = dict(repo="publisher/model", revision=REV, filename="test.gguf",
                size=len(BODY), digest=SHA, dest=target)
    args.update(changes)
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        return download.obtain(**args, client=client)


def test_download_then_verify_offline(tmp_path):
    def answer(request):
        assert str(request.url) == f"https://huggingface.co/publisher/model/resolve/{REV}/test.gguf"
        assert "authorization" not in request.headers
        return httpx.Response(200, content=BODY)
    assert invoke(tmp_path, answer) == "downloaded"
    assert (tmp_path / "test.gguf").read_bytes() == BODY
    assert invoke(tmp_path, lambda _: pytest.fail("network")) == "present"


@pytest.mark.parametrize("invalid", [
    {"filename": "../../outside.gguf"}, {"repo": "other.invalid:80/a"}, {"revision": "main"},
    {"digest": "invalid"}, {"size": 0}, {"filename": "bad.exe"}, {"filename": "x.gguf?key=x"},
])
def test_reject_before_network(tmp_path, invalid):
    with pytest.raises(download.BadDownload):
        invoke(tmp_path, lambda _: pytest.fail("network"), **invalid)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("body", [BODY[:-1], BODY + b"x", b"GGUF" + b"a" * 130_000, b"HTML" + BODY[4:]])
def test_damaged_copy_never_published_and_retry_works(tmp_path, body):
    digest = hashlib.sha256(body).hexdigest() if body.startswith(b"HTML") else SHA
    with pytest.raises(download.BadDownload):
        invoke(tmp_path, lambda _: httpx.Response(200, content=body), digest=digest)
    assert not list(tmp_path.iterdir())
    assert invoke(tmp_path, lambda _: httpx.Response(200, content=BODY)) == "downloaded"


def test_refuse_cleartext_redirect(tmp_path):
    with pytest.raises(download.BadDownload):
        invoke(tmp_path, lambda _: httpx.Response(302, headers={"Location": "http://invalid.test"}))
    assert not list(tmp_path.iterdir())


def test_racing_destination_never_replaced(tmp_path):
    dest = tmp_path / "test.gguf"
    def reply(_):
        dest.write_bytes(b"existing")
        return httpx.Response(200, content=BODY)
    with pytest.raises(FileExistsError):
        invoke(tmp_path, reply)
    with pytest.raises(FileExistsError):
        invoke(tmp_path, lambda _: pytest.fail("network"))
    assert dest.read_bytes() == b"existing" and list(tmp_path.iterdir()) == [dest]


def test_insufficient_space_or_interrupted(tmp_path):
    with pytest.raises(download.BadDownload):
        invoke(tmp_path, lambda _: pytest.fail("network"), size=10**18)
    def aborted(_):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        invoke(tmp_path, aborted)
    assert not list(tmp_path.iterdir())


def test_no_implicit_consent(tmp_path, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "")
    monkeypatch.setattr(download, "obtain", lambda **kwargs: pytest.fail("download"))
    assert cli.main(["fetch-model", "publisher/model", "model.gguf", "--revision", REV, "--sha256", SHA,
                     "--bytes", str(len(BODY)), "--out", str(tmp_path / "test.gguf")]) != 0
    assert not list(tmp_path.iterdir())


def test_confirmed_valid_file_needs_no_config_or_remote_request(tmp_path, monkeypatch):
    dest = tmp_path / "saved.gguf"
    dest.write_bytes(BODY)
    monkeypatch.setattr("builtins.input", lambda _: "download")
    assert cli.main(["fetch-model", "publisher/model", "model.gguf", "--revision", REV, "--sha256", SHA,
                     "--bytes", str(len(BODY)), "--out", str(dest)]) == 0
    assert list(tmp_path.iterdir()) == [dest]
