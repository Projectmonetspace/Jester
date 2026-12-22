import httpx
import pytest
from jester_core import updates


def client(answer, status=200):
    def handle(req):
        assert str(req.url) == updates.API and not req.content          # nothing about you is sent
        return httpx.Response(status, json=answer) if status else (_ for _ in ()).throw(httpx.ConnectError("off"))
    return httpx.Client(transport=httpx.MockTransport(handle))


@pytest.mark.parametrize("tag,have,new", [("v0.6.0", "0.5.0", "0.6.0"), ("v0.10.0", "0.9.9", "0.10.0"), ("v0.6.0", "0.6.0", ""),
                                          ("v0.5.0", "0.6.0", ""), ("0.6.1", "0.6.0-dev", "0.6.1")])
def test_newer(tag, have, new):
    assert updates.newer(client({"tag_name": tag}), have) == new


@pytest.mark.parametrize("answer,status", [({"tag_name": "nightly"}, 200), ([], 200), ({}, 403), (None, 0),
                                           ({"tag_name": "v0.6.0/../../evil"}, 200)])
def test_no_answer_is_told_not_raised(answer, status):
    text, link = updates.check(client(answer, status), "0.5.0")
    assert "Couldn't ask GitHub" in text and link == ""


def test_the_link_is_ours():
    text, link = updates.check(client({"tag_name": "v0.6.0-rc1", "html_url": "https://evil.example"}), "0.5.0")
    assert "0.6.0 is out" in text and link == "https://github.com/Projectmonetspace/Jester/releases/tag/v0.6.0"
