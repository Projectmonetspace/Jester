"""Signing in instead of pasting a key, only where the provider allows it for an app like this one.

Your browser opens the provider's own page; Jester never sees your password. The answer comes back to an address on this computer
(127.0.0.1) that Jester opens for it and closes again, and only with the secret this attempt began with (PKCE, state).

- OpenRouter gives an ordinary API key of yours. It is kept like one you pasted.
- ChatGPT: OpenAI lets open-source apps that run on your own computer use your ChatGPT plan, if you agree to it on their page
  (developers.openai.com/siwc). It gives tokens that last an hour and are renewed for up to 30 days without use. They are kept encrypted
  (vault.py), or only until Jester closes where there is no keychain.

Not here: a Claude subscription. Anthropic allows its sign-in only in its own apps; Claude works with an API key.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import secrets as _random
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from .paths import data_dir
from .secrets import redact, register

log = logging.getLogger(__name__)
WAIT_S = 300.0                    # so long the browser may take
FILE = "sign-in.json"
APP = "Jester"

ISSUER = "https://auth.openai.com"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
REVOKE = ISSUER + "/api/accounts/oauth/revoke"
KEYS = ISSUER + "/.well-known/jwks.json"
RESOURCE = "https://api.openai.com/v1"
NEW_CLIENT = "dynamic_agent_client"
PLAN = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN}"
USAGE = "https://chatgpt.com/settings/usage"
RENEW_S = 180.0                   # renew this long before it runs out
_ENDED = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"}


class SignInError(Exception):
    """What to tell you; never holds a code, a token or an address with one."""


class Stopped(SignInError):
    """You closed it, said no, or took too long."""


# ---------------------------------------------------------------- the browser comes back

_PAGE = """<!doctype html><meta charset=utf-8><title>Jester</title><meta name=viewport content="width=device-width">
<style>body{font:16px system-ui;background:#111;color:#eee;display:grid;place-items:center;height:90vh;margin:0}p{opacity:.7}</style>
<main><h2>%s</h2><p>%s</p></main>"""


class Door:
    """An address on this computer the browser comes back to, once."""

    def __init__(self, path: str, state: str) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        self.got: dict[str, str] | None = None
        self._came = threading.Event()
        door = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                u = urlsplit(self.path)
                host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
                if u.path != path or host not in ("127.0.0.1", "localhost"):
                    return self._say(404, "Nothing here", "")
                q = {k: v[0] for k, v in parse_qs(u.query).items() if v}
                if not hmac.compare_digest(q.get("state", "").encode(), state.encode()):
                    if "error" not in q or "state" in q:
                        return self._say(400, "This isn't the sign-in Jester is waiting for", "Start again from Jester.")
                    q = {"error": "access_denied"}          # a "no" may come without the state; it can only end the attempt
                if not door._came.is_set():
                    door.got = q
                self._say(200, "Not signed in" if "error" in q else "Done", "You can close this page and go back to Jester.")
                door._came.set()

            def _say(self, code: int, title: str, text: str) -> None:
                body = (_PAGE % (title, text)).encode()
                self.send_response(code)
                for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                             ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")):
                    self.send_header(k, v)
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(body)

            def log_message(self, *args: Any) -> None:       # the address holds the code: never in a log
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, name="jester-sign-in", daemon=True).start()

    def wait(self, cancel: threading.Event, timeout_s: float) -> dict[str, str]:
        end = time.monotonic() + timeout_s
        while not self._came.wait(0.1):
            if cancel.is_set():
                raise Stopped("Stopped. Nothing was changed.")
            if time.monotonic() > end:
                raise Stopped("The browser didn't come back in time. Nothing was changed.")
        got = self.got or {}
        if "error" in got:
            raise Stopped("You didn't allow it. Nothing was changed." if got["error"] == "access_denied" else "The sign-in page reported a problem. Try again.")
        return got

    def close(self) -> None:
        threading.Thread(target=lambda: (self._server.shutdown(), self._server.server_close()), daemon=True).start()


def _pkce() -> tuple[str, str]:
    verifier = _random.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


@contextlib.contextmanager
def _client(client: Any = None) -> Iterator[Any]:
    if client is not None:
        yield client
        return
    import httpx

    with httpx.Client(timeout=30, follow_redirects=False) as c:
        yield c


def _post(client: Any, url: str, what: str, **kw: Any) -> dict[str, Any]:
    """The answer of a sign-in address. What it sent or got never lands in an error text."""
    import httpx
    try:
        r = client.post(url, **kw)
    except httpx.HTTPError as e:
        raise SignInError(f"{what} can't be reached ({type(e).__name__}). Try again.") from None
    try:
        doc = r.json()
    except ValueError:
        doc = None
    if r.status_code >= 400 or not isinstance(doc, dict):
        e = SignInError(f"{what} refused the sign-in ({r.status_code}). Try again.")
        err = doc.get("error") if isinstance(doc, dict) else None
        e.code = str((err.get("code") if isinstance(err, dict) else err) or "")  # type: ignore[attr-defined]
        e.status = r.status_code                                                 # type: ignore[attr-defined]
        raise e
    return doc


# ---------------------------------------------------------------- OpenRouter: gives a key

def openrouter(browse: Callable[[str], Any], cancel: threading.Event | None = None, client: Any = None, wait_s: float = WAIT_S) -> str:
    """Opens OpenRouter's page and returns the key you made there. The page lets you set a spending limit and an end date for it."""
    cancel = cancel or threading.Event()
    verifier, challenge = _pkce()
    state = _random.token_urlsafe(24)
    door = Door("/callback", state)
    try:
        browse("https://openrouter.ai/auth?" + urlencode({"callback_url": f"http://localhost:{door.port}/callback", "code_challenge": challenge,
                                                          "code_challenge_method": "S256", "key_label": APP, "state": state}))
        code = door.wait(cancel, wait_s).get("code")
    finally:
        door.close()
    if not code:
        raise SignInError("OpenRouter's answer had no code in it. Try again.")
    with _client(client) as c:
        doc = _post(c, "https://openrouter.ai/api/v1/auth/keys", "OpenRouter", json={"code": code, "code_verifier": verifier, "code_challenge_method": "S256"})
    key = doc.get("key")
    if not isinstance(key, str) or len(key) < 12 or any(ch.isspace() for ch in key):
        raise SignInError("OpenRouter's answer had no key in it. Try again.")
    register(key)
    return key


# ---------------------------------------------------------------- ChatGPT: gives tokens

@dataclass
class Account:
    email: str = ""
    kept: bool = True             # False: only until Jester closes


_lock = threading.RLock()
_mem: dict[str, Any] | None = None           # what this process knows, and all there is without a keychain
_stamp: float | None = None


def _path() -> Path:
    return data_dir() / FILE


def _load() -> dict[str, Any]:
    global _mem, _stamp
    from . import vault
    with _lock:
        try:
            stamp = vault.where(_path()).stat().st_mtime_ns
        except OSError:
            return _mem or {}
        if _mem is None or stamp != _stamp:
            try:
                doc = json.loads(vault.read(_path()))
                _mem, _stamp = doc if isinstance(doc, dict) else {}, stamp
                for k in ("access_token", "refresh_token", "id_token"):
                    register(str((_mem.get("chatgpt") or {}).get(k) or ""))
            except (OSError, ValueError):
                log.warning("the sign-in can't be read; sign in again")
                return _mem or {}
        return _mem


def _save(doc: dict[str, Any]) -> bool:
    """Encrypted on disk; without a keychain only in memory, never in a plain file. True: it is on disk."""
    global _mem, _stamp
    from . import vault
    with _lock:
        _mem = doc
        for k in ("access_token", "refresh_token", "id_token"):
            register(str((doc.get("chatgpt") or {}).get(k) or ""))
        p = _path()
        if vault.is_on():
            try:
                vault.write(p, json.dumps(doc))
                _stamp = vault.where(p).stat().st_mtime_ns
                return True
            except OSError as e:
                log.warning("couldn't keep the sign-in: %s", type(e).__name__)
        for f in {p, vault.where(p)}:           # an old copy would hold a token that no longer works
            with contextlib.suppress(OSError):
                f.unlink()
        _stamp = None
        return False


@contextlib.contextmanager
def _alone() -> Iterator[None]:
    """One renewal at a time, over all of Jester's processes: each renewal makes the token before it useless."""
    with _lock:
        f = None
        try:
            data_dir().mkdir(parents=True, exist_ok=True)
            f = open(data_dir() / "sign-in.lock", "a+b")  # noqa: SIM115
            end = time.monotonic() + 20
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() > end:
                        break
                    time.sleep(0.1)
        except OSError:
            pass
        try:
            yield
        finally:
            if f is not None:
                f.close()


def _claims(id_token: str, client_id: str, nonce: str, client: Any, now: float) -> dict[str, Any]:
    """Who signed in, checked: OpenAI's signature, made for this app, for this attempt, not run out."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    def part(s: str) -> bytes:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    try:
        head, body, sig = id_token.split(".")
        h, c = json.loads(part(head)), json.loads(part(body))
        if h.get("alg") != "RS256":
            raise ValueError("alg")
        found = client.get(KEYS).json()["keys"]
        jwk = next(k for k in found if k.get("kid") == h.get("kid") and k.get("kty") == "RSA" and k.get("use", "sig") == "sig")
        n, e = (int.from_bytes(part(jwk[x]), "big") for x in "ne")
        rsa.RSAPublicNumbers(e, n).public_key().verify(part(sig), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
        aud = c.get("aud")
        if c.get("iss") != ISSUER or client_id not in (aud if isinstance(aud, list) else [aud]) or float(c["exp"]) < now - 60 or \
                not hmac.compare_digest(str(c.get("nonce") or ""), nonce) or not c.get("sub"):
            raise ValueError("claims")
        return c
    except (ValueError, KeyError, TypeError, StopIteration, InvalidSignature) as e:
        raise SignInError("OpenAI's answer couldn't be checked, so it wasn't used. Try again.") from e
    except Exception as e:  # noqa: BLE001 - the keys couldn't be loaded
        raise SignInError(f"OpenAI can't be reached ({type(e).__name__}). Try again.") from None


def chatgpt(browse: Callable[[str], Any], cancel: threading.Event | None = None, client: Any = None, wait_s: float = WAIT_S, *,
            another: bool = False, now: Callable[[], float] = time.time) -> Account:
    """Opens OpenAI's page, where you sign in and agree that Jester uses your plan. another: a different account than last time."""
    cancel = cancel or threading.Event()
    doc = dict(_load())
    host = doc.setdefault("host_id", f"urn:uuid:{uuid.uuid4()}")
    old = {} if another else dict(doc.get("chatgpt") or {})
    verifier, challenge = _pkce()
    state, nonce = _random.token_urlsafe(24), _random.token_urlsafe(24)
    door = Door("/auth/callback", state)
    back = f"http://127.0.0.1:{door.port}/auth/callback"
    ask = {"client_id": old.get("client_id") or NEW_CLIENT, "response_type": "code", "redirect_uri": back, "scope": SCOPES, "resource": RESOURCE,
           "ext_agent_host_id": host, "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    if not old.get("client_id"):
        ask["agent_name_hint"] = APP
    else:
        ask |= {k: v for k, v in (("id_token_hint", old.get("id_token")), ("login_hint", old.get("email"))) if v}
        if old.get("declined"):
            ask["prompt"] = "consent"
    try:
        browse(f"{AUTHORIZE}?{urlencode(ask)}")
        got = door.wait(cancel, wait_s)
    finally:
        door.close()
    cid = old.get("client_id") or got.get("client_id")
    if got.get("iss", ISSUER) != ISSUER or not got.get("code") or not cid or cid == NEW_CLIENT or got.get("client_id", cid) != cid:
        raise SignInError("OpenAI's answer wasn't complete, so it wasn't used. Try again.")
    with _client(client) as c:
        tok = _post(c, TOKEN, "OpenAI", data={"grant_type": "authorization_code", "client_id": cid, "code": got["code"], "code_verifier": verifier,
                                              "redirect_uri": back, "resource": RESOURCE})
        who = _claims(str(tok.get("id_token") or ""), cid, nonce, c, now())
    if old.get("subject") and old["subject"] != who["sub"]:
        raise SignInError("That is another ChatGPT account than before. Choose “Use another account” for it.")
    base = {"client_id": cid, "subject": who["sub"], "email": str(who.get("email") or "")[:200]}
    if PLAN not in str(tok.get("scope") or "").split() or not tok.get("access_token"):
        doc["chatgpt"] = base | {"declined": True}
        _save(doc)
        raise Stopped("You are signed in, but you didn't allow Jester to use your ChatGPT plan, so it can't. Sign in again if you change your mind.")
    doc["chatgpt"] = base | _tokens(tok, now())
    return Account(base["email"], _save(doc))


def _tokens(tok: dict[str, Any], now: float) -> dict[str, Any]:
    return {k: tok[k] for k in ("id_token", "access_token", "refresh_token") if tok.get(k)} | {
        "expires_at": now + float(tok.get("expires_in") or 3600), "scopes": str(tok.get("scope") or "").split()}


def held() -> str | None:
    """The token there is, also one that has to be renewed first. Never touches the network."""
    rec = _load().get("chatgpt") or {}
    return rec.get("access_token") if rec.get("refresh_token") or float(rec.get("expires_at") or 0) > time.time() else None


def account() -> Account | None:
    rec = _load().get("chatgpt") or {}
    return Account(str(rec.get("email") or ""), _stamp is not None) if held() else None


def known() -> str:
    """The account you used last, signed in or not."""
    return str((_load().get("chatgpt") or {}).get("email") or "")


def token(client: Any = None, now: Callable[[], float] = time.time) -> str:
    """A token that works now; renews it when it is about to run out. Raises SignInError."""
    rec = _load().get("chatgpt") or {}
    if rec.get("access_token") and float(rec.get("expires_at") or 0) - now() > RENEW_S:
        return str(rec["access_token"])
    with _alone():
        doc = dict(_load())                      # another process may have renewed it meanwhile
        rec = dict(doc.get("chatgpt") or {})
        if rec.get("access_token") and float(rec.get("expires_at") or 0) - now() > RENEW_S:
            return str(rec["access_token"])
        if not rec.get("refresh_token"):
            raise SignInError("Sign in with ChatGPT again (Settings, Providers).")
        try:
            with _client(client) as c:
                tok = _post(c, TOKEN, "OpenAI", data={"grant_type": "refresh_token", "client_id": rec["client_id"],
                                                      "refresh_token": rec["refresh_token"], "resource": RESOURCE})
        except SignInError as e:
            if getattr(e, "code", "") in _ENDED:
                doc["chatgpt"] = {k: rec[k] for k in ("client_id", "subject", "email", "id_token") if rec.get(k)}
                _save(doc)
                raise SignInError("Your ChatGPT sign-in has ended. Sign in again (Settings, Providers).") from None
            if rec.get("access_token") and float(rec.get("expires_at") or 0) > now():
                return str(rec["access_token"])  # it still works for a moment
            raise
        doc["chatgpt"] = rec | _tokens(tok, now()) | ({} if tok.get("scope") else {"scopes": rec.get("scopes") or []})
        _save(doc)
        return str(doc["chatgpt"]["access_token"])


def sign_out(client: Any = None) -> bool:
    """Ends it at OpenAI and here. False: OpenAI didn't confirm, so end it in ChatGPT's settings too."""
    with _alone():
        doc = dict(_load())
        rec = dict(doc.get("chatgpt") or {})
        sure = not rec.get("refresh_token")
        for _ in range(0 if sure else 2):
            try:
                with _client(client) as c:
                    r = c.post(REVOKE, data={"token": rec["refresh_token"], "token_type_hint": "refresh_token", "client_id": rec["client_id"]})
                if r.status_code == 200:
                    sure = True
                    break
            except Exception as e:  # noqa: BLE001 - told below
                log.info("couldn't end the sign-in at OpenAI: %s", redact(type(e).__name__))
        doc["chatgpt"] = {k: rec[k] for k in ("client_id", "subject", "email") if rec.get(k)}
        _save(doc)
        return sure
