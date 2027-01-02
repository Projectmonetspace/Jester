"""Signing in with OpenRouter and with a ChatGPT plan, against a stand-in for their servers (no real account is used)."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import threading
import time
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

import httpx
import pytest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from jester_core import catalogue, config, keys, secrets, sign_in, slots, vault
from jester_core.paths import data_dir
from jester_core.providers.base import AuthError, Image, Message, ProviderError, RateLimited, Request
from jester_core.providers.responses import ResponsesProvider
from jester_core.providers.router import Router

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt(claims, key=KEY, alg="RS256"):
    head = b64(json.dumps({"alg": alg, "kid": "k1"}).encode()) + "." + b64(json.dumps(claims).encode())
    return head + "." + b64(key.sign(head.encode(), padding.PKCS1v15(), hashes.SHA256()))


def direct(url):
    """A browser, not Jester: its requests are none of Jester's log lines."""
    return build_opener(ProxyHandler({})).open(url, timeout=5).status


class OpenAI:
    """Their pages and their API, as developers.openai.com/siwc describes them."""

    def __init__(self):
        self.asked, self.posts, self.seen = [], [], []
        self.scope, self.subject, self.key, self.claims = sign_in.SCOPES, "user-1", KEY, {}
        self.n, self.refresh_error, self.revoke = 0, None, 200
        self.reply = lambda body: self.say("OK")
        self.answer = {}
        self.lists = []                  # what /v1/models answers instead, one after the other

    @staticmethod
    def say(*parts, end="response.completed"):
        ev = [{"type": "response.created"}] + [{"type": "response.output_text.delta", "delta": p} for p in parts]
        if end:
            ev.append({"type": end, "response": {"model": "gpt-x", "usage": {"input_tokens": 9, "output_tokens": 2}}})
        return httpx.Response(200, text="".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in ev))

    def browser(self, url):
        """You sign in and agree: the browser is sent back to Jester."""
        q = dict(parse_qsl(urlsplit(url).query))
        self.asked.append((url, q))
        back = {"code": "c-1", "state": q["state"], "client_id": "app_issued", **self.answer}
        threading.Thread(target=lambda: self.pages.append(direct(q["redirect_uri"] + "?" + urlencode(back))), daemon=True).start()

    pages: list = []

    def __call__(self, req):
        path = req.url.path
        self.seen.append((req.method, req.url.host, path))
        if path == "/.well-known/jwks.json":
            n = KEY.public_key().public_numbers()
            return httpx.Response(200, json={"keys": [{"kid": "k1", "kty": "RSA", "alg": "RS256", "use": "sig",
                                                       "n": b64(n.n.to_bytes(256, "big")), "e": b64(n.e.to_bytes(3, "big"))}]})
        if path.endswith("/oauth/token"):
            f = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            self.posts.append(f)
            if f["grant_type"] == "refresh_token":
                if self.refresh_error:
                    return httpx.Response(400, json={"error": {"code": self.refresh_error, "message": "no"}})
                self.n += 1
                return httpx.Response(200, json={"access_token": f"access-token-{self.n}", "refresh_token": f"refresh-token-{self.n}", "expires_in": 3600})
            q = self.asked[-1][1]
            assert b64(hashlib.sha256(f["code_verifier"].encode()).digest()) == q["code_challenge"] and f["redirect_uri"] == q["redirect_uri"]
            claims = {"iss": sign_in.ISSUER, "aud": f["client_id"], "sub": self.subject, "exp": time.time() + 600, "nonce": q["nonce"],
                      "email": "me@example.com", **self.claims}
            return httpx.Response(200, json={"access_token": "access-token-0", "refresh_token": "refresh-token-0", "expires_in": 3600,
                                             "scope": self.scope, "id_token": jwt(claims, self.key)})
        if path.endswith("/oauth/revoke"):
            self.posts.append({k: v[0] for k, v in parse_qs(req.content.decode()).items()})
            return httpx.Response(self.revoke)
        if path == "/v1/models":
            if self.lists:
                return self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]
            return httpx.Response(200, json={"models": [{"slug": "gpt-x", "display_name": "GPT X", "visibility": "list"},
                                                        {"slug": "gpt-old", "display_name": "Old", "visibility": "hide"}]})
        if path == "/v1/responses":
            body = json.loads(req.content)
            self.posts.append({"auth": req.headers["authorization"], **body})
            return self.reply(body)
        raise AssertionError(path)


@pytest.fixture
def openai(monkeypatch):
    server = OpenAI()
    server.pages = []
    box: dict = {}
    monkeypatch.setattr(vault, "_keychain_get", lambda: box.get("k"))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: box.__setitem__("k", v))
    vault.use(True)
    server.client = httpx.Client(transport=httpx.MockTransport(server))
    return server


def signed_in(server, **kw):
    return sign_in.chatgpt(server.browser, client=server.client, wait_s=10, **kw)


# ------------------------------------------------------------------ ChatGPT

def test_the_first_sign_in_asks_as_openai_wants_and_is_kept_encrypted(openai):
    me = signed_in(openai)
    assert me == sign_in.Account("me@example.com", True)
    url, q = openai.asked[0]
    assert url.startswith("https://auth.openai.com/api/accounts/authorize?")
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Jester" and q["response_type"] == "code"
    assert q["ext_agent_host_id"].startswith("urn:uuid:") and q["resource"] == "https://api.openai.com/v1" and q["code_challenge_method"] == "S256"
    assert "chatgpt.tokens.use.direct" in q["scope"].split() and "id_token_hint" not in q
    assert urlsplit(q["redirect_uri"]).hostname == "127.0.0.1" and urlsplit(q["redirect_uri"]).path == "/auth/callback"
    assert openai.posts[0]["client_id"] == "app_issued" and openai.posts[0]["resource"] == q["resource"]
    on_disk = b"".join(f.read_bytes() for f in data_dir().rglob("*") if f.is_file())
    assert b"token" not in on_disk and b"example.com" not in on_disk
    assert secrets.get_secret(secrets.SIGNED_IN) == "access-token-0" and "access-token-0" not in secrets.redact("x access-token-0")


def test_the_next_one_uses_the_same_registration(openai):
    signed_in(openai)
    signed_in(openai)
    first, again = openai.asked[0][1], openai.asked[1][1]
    assert again["client_id"] == "app_issued" and "agent_name_hint" not in again and again["ext_agent_host_id"] == first["ext_agent_host_id"]
    assert again["login_hint"] == "me@example.com" and again["state"] != first["state"]
    signed_in(openai, another=True)
    other = openai.asked[2][1]
    assert other["client_id"] == "dynamic_agent_client" and "login_hint" not in other and other["ext_agent_host_id"] == first["ext_agent_host_id"]


def test_without_a_keychain_nothing_is_written(openai, monkeypatch):
    vault.use(False)
    me = signed_in(openai)
    assert not me.kept and secrets.get_secret(secrets.SIGNED_IN)
    assert not [f for f in data_dir().rglob("*") if f.is_file() and b"token-0" in f.read_bytes()]
    monkeypatch.setattr(sign_in, "_mem", None)                    # Jester starts again
    assert sign_in.held() is None


@pytest.mark.parametrize("wrong", [{"nonce": "x"}, {"iss": "https://evil.example"}, {"aud": "someone-else"}, {"exp": 1}, {"sub": ""}])
def test_an_answer_that_isnt_for_this_attempt_is_not_used(openai, wrong):
    openai.claims = wrong
    with pytest.raises(sign_in.SignInError, match="couldn't be checked"):
        signed_in(openai)
    assert sign_in.held() is None


def test_a_forged_signature_is_not_used(openai):
    openai.key = OTHER
    with pytest.raises(sign_in.SignInError, match="couldn't be checked"):
        signed_in(openai)
    assert sign_in.held() is None


def test_another_account_doesnt_slip_in(openai):
    signed_in(openai)
    openai.subject = "user-2"
    with pytest.raises(sign_in.SignInError, match="another ChatGPT account"):
        signed_in(openai)
    assert sign_in.held() == "access-token-0"
    assert signed_in(openai, another=True)


def test_signed_in_without_allowing_the_plan_gives_no_token(openai):
    openai.scope = "openid profile email offline_access"
    with pytest.raises(sign_in.Stopped, match="didn't allow"):
        signed_in(openai)
    assert sign_in.held() is None and sign_in.known() == "me@example.com"
    openai.scope = sign_in.SCOPES
    signed_in(openai)
    assert openai.asked[-1][1]["prompt"] == "consent" and sign_in.held()


def test_a_no_or_a_stop_changes_nothing(openai):
    openai.answer = {"error": "access_denied"}
    with pytest.raises(sign_in.Stopped, match="didn't allow it"):
        signed_in(openai)
    stop = threading.Event()
    stop.set()
    with pytest.raises(sign_in.Stopped, match="Stopped"):
        sign_in.chatgpt(lambda url: None, stop, openai.client)
    with pytest.raises(sign_in.Stopped, match="in time"):
        sign_in.chatgpt(lambda url: None, client=openai.client, wait_s=0.1)
    assert not openai.posts and sign_in.account() is None


def test_the_door_opens_only_for_this_attempt(openai):
    door = sign_in.Door("/callback", "right")
    base = f"http://127.0.0.1:{door.port}"
    get = lambda path, **kw: httpx.get(base + path, trust_env=False, **kw).status_code  # noqa: E731
    try:
        assert get("/other?state=right&code=1") == 404 and get("/callback?state=wrong&code=1") == 400
        assert get("/callback?state=right&code=1", headers={"Host": "evil.example"}) == 404 and door.got is None
        assert get("/callback?state=right&code=1") == 200
        get("/callback?state=right&code=2")
        assert door.wait(threading.Event(), 1)["code"] == "1"
    finally:
        door.close()


def test_a_token_is_renewed_before_it_runs_out_and_only_once(openai):
    signed_in(openai)
    late = time.time() + 3600 - 60
    got = []
    ts = [threading.Thread(target=lambda: got.append(sign_in.token(openai.client, now=lambda: late))) for _ in range(6)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    renewals = [p for p in openai.posts if p.get("grant_type") == "refresh_token"]
    assert set(got) == {"access-token-1"} and len(renewals) == 1
    assert renewals[0]["refresh_token"] == "refresh-token-0" and "scope" not in renewals[0]
    sign_in.token(openai.client, now=lambda: late + 3600)
    assert openai.posts[-1]["refresh_token"] == "refresh-token-1"            # each one works once


def test_when_openai_ends_it_you_are_told_to_sign_in_again(openai):
    signed_in(openai)
    openai.refresh_error = "refresh_token_invalidated"
    with pytest.raises(sign_in.SignInError, match="Sign in again"):
        sign_in.token(openai.client, now=lambda: time.time() + 7200)
    assert sign_in.held() is None and sign_in.known() == "me@example.com"


def test_signing_out_ends_it_there_and_here(openai):
    signed_in(openai)
    assert sign_in.sign_out(openai.client) and sign_in.held() is None
    assert openai.posts[-1] == {"token": "refresh-token-0", "token_type_hint": "refresh_token", "client_id": "app_issued"}
    signed_in(openai)
    openai.revoke = 500
    assert not sign_in.sign_out(openai.client) and sign_in.held() is None


def test_no_secret_is_ever_logged(openai, caplog):
    caplog.set_level(logging.DEBUG)
    signed_in(openai)
    sign_in.token(openai.client, now=lambda: time.time() + 7200)
    openai.revoke = 500
    sign_in.sign_out(openai.client)
    said = caplog.text
    assert not any(x in said for x in ("token-0", "token-1", "c-1", "me@example.com"))


# ------------------------------------------------------------------ OpenRouter

def test_openrouter_gives_a_key_to_this_attempt_only():
    seen = {}

    def browser(url):
        q = dict(parse_qsl(urlsplit(url).query))
        seen.update(q, url=url)
        back = q["callback_url"].replace("localhost", "127.0.0.1")
        threading.Thread(target=lambda: httpx.get(f"{back}?code=abc&state={q['state']}", trust_env=False), daemon=True).start()

    def server(req):
        body = json.loads(req.content)
        assert str(req.url) == "https://openrouter.ai/api/v1/auth/keys" and body["code"] == "abc" and body["code_challenge_method"] == "S256"
        assert b64(hashlib.sha256(body["code_verifier"].encode()).digest()) == seen["code_challenge"]
        return httpx.Response(200, json={"key": "sk-or-v1-" + "a" * 40})
    got = sign_in.openrouter(browser, client=httpx.Client(transport=httpx.MockTransport(server)), wait_s=10)
    assert got == "sk-or-v1-" + "a" * 40 and seen["url"].startswith("https://openrouter.ai/auth?") and seen["key_label"] == "Jester"
    assert urlsplit(seen["callback_url"]).hostname == "localhost"


def test_openrouter_refusing_says_so_without_the_code():
    def browser(url):
        q = dict(parse_qsl(urlsplit(url).query))
        threading.Thread(target=lambda: httpx.get(f"{q['callback_url'].replace('localhost', '127.0.0.1')}?code=abc&state={q['state']}", trust_env=False), daemon=True).start()
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, json={"error": {"message": "abc"}})))
    with pytest.raises(sign_in.SignInError) as e:
        sign_in.openrouter(browser, client=client, wait_s=10)
    assert "403" in str(e.value) and "abc" not in str(e.value)


# ------------------------------------------------------------------ the plan as a provider

def ask(server, **kw):
    p = ResponsesProvider("chatgpt", base_url="https://api.openai.com/v1", client=server.client)
    msgs = [Message("system", "rules"), Message("user", "look", images=[Image("/9hqcGVn", "image/jpeg")])]
    return p, Request(messages=msgs, model="gpt-x", max_tokens=300, temperature=0.2, json_mode=True, **kw)


def test_a_request_has_only_what_the_plan_allows(openai):
    signed_in(openai)
    p, req = ask(openai, extra_body={"reasoning": {"effort": "none"}})
    openai.reply = lambda body: openai.say('{"a"', ": 1}")
    gen, got = p.stream(req), []
    try:
        while True:
            got.append(next(gen))
    except StopIteration as done:
        r = done.value
    assert got == ['{"a"', ": 1}"] and r.text == '{"a": 1}' and (r.usage.tokens_in, r.usage.tokens_out, r.usage.cost_usd) == (9, 2, 0)
    body = openai.posts[-1]
    assert body.pop("auth") == "Bearer access-token-0"
    assert body == {"model": "gpt-x", "store": False, "stream": True, "text": {"format": {"type": "json_object"}}, "reasoning": {"effort": "none"},
                    "input": [{"role": "developer", "content": "rules"}, {"role": "user", "content": [
                        {"type": "input_text", "text": "look"},
                        {"type": "input_image", "image_url": "data:image/jpeg;base64,/9hqcGVn"}]}]}


def test_what_a_model_refuses_is_left_out_from_then_on(openai):
    signed_in(openai)

    def picky(body):
        if body.get("reasoning", {}).get("effort") == "none":
            return httpx.Response(400, json={"error": {"code": "unsupported_value", "param": "reasoning.effort", "message": "no"}})
        return openai.say("fine")
    openai.reply = picky
    p, req = ask(openai, extra_body={"reasoning": {"effort": "none"}})
    assert p.complete(req).text == "fine" and p.complete(req).text == "fine"
    assert [b["reasoning"]["effort"] for b in openai.posts if "reasoning" in b] == ["none", "low", "low"]


@pytest.mark.parametrize("answer, kind, text", [
    (httpx.Response(429, json={"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "x"}}), RateLimited, "chatgpt.com/settings/usage"),
    (httpx.Response(403, json={"error": {"code": "subscription_sharing_user_not_eligible", "message": "x"}}), AuthError, "can't be used"),
    (httpx.Response(401, json={"error": {"code": "invalid"}}), AuthError, "authentication"),
    (OpenAI.say("half", end=""), ProviderError, "ended early"),
    (OpenAI.say("half", end="response.incomplete"), ProviderError, "cut off")])
def test_what_goes_wrong_is_named(openai, answer, kind, text):
    signed_in(openai)
    openai.reply = lambda body: answer
    p, req = ask(openai)
    with pytest.raises(kind, match=text):
        p.complete(req)


def test_through_the_router_with_a_token_that_ran_out(openai, monkeypatch):
    signed_in(openai)
    rec = sign_in._load()
    rec["chatgpt"]["expires_at"] = time.time() - 5
    sign_in._save(rec)
    monkeypatch.setattr(sign_in, "_client", lambda client=None: __import__("contextlib").nullcontext(client or openai.client))
    cfg = config.load(overrides={"roles": {"planner": ["chatgpt:gpt-x"]}})
    assert slots.reachable(cfg, "chatgpt:gpt-x")
    r = Router(cfg)
    r.provider("chatgpt")._client = openai.client
    got = r.complete("planner", [Message("user", "hi")])
    assert got.response.text == "OK" and openai.posts[-1]["auth"] == "Bearer access-token-1" and openai.posts[-1]["reasoning"] == {"effort": "none"}


def test_the_providers_list_shows_the_account_and_its_models(openai):
    cfg = config.load()
    row = keys.row(cfg, "chatgpt")
    assert row.signs_in and row.status == "not signed in" and not keys.test(cfg, "chatgpt", openai.client).ok
    signed_in(openai)
    assert keys.row(cfg, "chatgpt").status == "signed in as me@example.com"
    got = keys.test(cfg, "chatgpt", openai.client)
    assert got.ok and got.text == "Signed in: 1 model."
    m, = catalogue.load_provider(cfg, "chatgpt", openai.client)
    assert m.ref == "chatgpt:gpt-x" and m.vision and catalogue.cost_text(m) == "in your ChatGPT plan"
    with pytest.raises(ValueError):
        keys.save(cfg, "chatgpt", "sk-something-long-enough")


def test_signed_out_it_is_like_a_provider_without_a_key(openai):
    cfg = config.load(overrides={"roles": {"planner": ["chatgpt:gpt-x"]}})
    assert not slots.reachable(cfg, "chatgpt:gpt-x")
    from jester_core.providers.base import AllProvidersFailed
    with pytest.raises(AllProvidersFailed):
        Router(cfg).complete("planner", [Message("user", "hi")])
    assert not openai.seen


# ------------------------------------------------------------------ the list of its models

def refused(status, code="", **kw):
    return httpx.Response(status, json={"error": {"code": code, "message": "secret-detail me@example.com"}} if code else kw)


@pytest.fixture
def quick(monkeypatch):
    from jester_core.providers import responses
    slept = []
    monkeypatch.setattr(responses.time, "sleep", slept.append)
    monkeypatch.setattr(catalogue, "load_ollama", lambda cfg, c: [])
    return slept


def rows(pid="openrouter"):
    return [catalogue.Model(pid, "a/b", "AB")]


@pytest.mark.parametrize("answer, words, calls", [
    (refused(403, "subscription_sharing_user_not_eligible"), "doesn't let this ChatGPT account be used in other apps (403, subscription_sharing_user_not_eligible)", 1),
    (refused(403, detail="region"), "refused it for this account (403)", 1),
    (refused(401, "subscription_sharing_invalid_user"), "Sign out and sign in again", 1),
    (refused(429, "subscription_sharing_usage_limit_exceeded"), "limit is reached", 1),
    (refused(503, "subscription_sharing_user_unavailable"), "Try again in a few minutes", 3),
    (httpx.Response(200, json={"models": []}), "looks different", 1),
    (httpx.Response(200, json={"models": [{"slug": "x", "visibility": "hide"}]}), "no models for other apps", 1),
    (httpx.Response(200, json=["odd"]), "looks different", 1),
    (httpx.Response(200, text="<html>"), "looks different", 1)])
def test_no_list_says_why_and_the_other_lists_still_come(openai, quick, monkeypatch, caplog, answer, words, calls):
    monkeypatch.setattr(catalogue, "load_openrouter", lambda c: rows())
    signed_in(openai)
    openai.lists = [answer]
    cfg = config.load()
    cat = catalogue.refresh(cfg, openai.client)
    assert {m.provider for m in cat.models} == {"openrouter"}
    assert words in cat.problems["chatgpt"] and words in catalogue.problem("chatgpt")
    assert sum(p == "/v1/models" for _, _, p in openai.seen) == calls
    from jester_core import one
    assert next(p for p in one.parts(cfg, "chatgpt", cat) if p.job == "plan").why == cat.problems["chatgpt"]
    got = keys.test(cfg, "chatgpt", openai.client)
    assert not got.ok and words in got.text
    assert "secret-detail" not in caplog.text + got.text and "example.com" not in caplog.text + got.text


def test_a_short_failure_is_asked_again(openai, quick):
    signed_in(openai)
    openai.lists = [refused(503), refused(502), httpx.Response(200, json={"models": [{"slug": "gpt-x"}]})]
    assert [m.id for m in catalogue.refresh(config.load(), openai.client).models if m.provider == "chatgpt"] == ["gpt-x"]
    assert quick == [0.7, 2.0] and not catalogue.problem("chatgpt")


def test_testing_it_brings_its_models(openai, quick, monkeypatch):
    """0.14.4: Test counted the models and threw them away, while the window said to press Test."""
    monkeypatch.setattr(catalogue, "load_openrouter", lambda c: rows())
    signed_in(openai)
    openai.lists = [refused(403)]
    cfg = config.load()
    cat = catalogue.refresh(cfg, openai.client)
    assert catalogue.missing(cfg, cat)
    openai.lists = []
    assert keys.test(cfg, "chatgpt", openai.client).ok
    assert {m.ref for m in catalogue.cached().models} == {"openrouter:a/b", "chatgpt:gpt-x"}
    assert not catalogue.problem("chatgpt") and not catalogue.missing(cfg, catalogue.cached())


def test_what_another_provider_does_costs_no_chatgpt_models(openai, quick, monkeypatch):
    signed_in(openai)

    def breaks(c):
        raise AttributeError("their list changed")
    monkeypatch.setattr(catalogue, "load_openrouter", breaks)
    cat = catalogue.refresh(config.load(), openai.client)
    assert [m.ref for m in cat.models] == ["chatgpt:gpt-x"] == [m.ref for m in catalogue.cached().models]
    assert cat.stale() and "openrouter" in cat.problems


def test_a_list_that_cant_be_written_still_counts(openai, quick, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(catalogue, "load_openrouter", lambda c: rows())
    catalogue.refresh(config.load(), openai.client)
    signed_in(openai)

    def busy(self, to):
        raise PermissionError("another program has it open")
    monkeypatch.setattr(Path, "replace", busy)
    catalogue.refresh(config.load(), openai.client)
    assert "chatgpt:gpt-x" in {m.ref for m in catalogue.cached().models}


def test_a_list_that_began_before_doesnt_undo_a_newer_one(openai, quick, monkeypatch):
    signed_in(openai)
    cfg = config.load()
    openai.lists = [refused(403)]

    def slow(c):
        catalogue.keep("chatgpt", [catalogue.Model("chatgpt", "gpt-new", "New")])
        return rows()
    monkeypatch.setattr(catalogue, "load_openrouter", slow)
    cat = catalogue.refresh(cfg, openai.client)
    assert {m.ref for m in cat.models} == {"openrouter:a/b", "chatgpt:gpt-new"} and "chatgpt" not in cat.problems
