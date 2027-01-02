"""Your providers and their keys: one key each, kept in the OS keychain under the provider's own name.

Saving one provider's key never touches another's. A key is only ever sent to the provider you saved it for: its
prefix may suggest a provider, but you confirm it. "Test" makes one free request (a list, or a request that is
refused before any work is done), so it costs nothing.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import httpx

from . import catalogue, onboard, picks, sign_in, slots
from .config import Config, expand_url
from .paths import config_dir
from .secrets import SERVICE, SIGNED_IN, _read_dotenv, _write_dotenv, get_secret, redact, secret_source

# Shown in this order; the catalogue's other providers follow under "More".
MAIN = ("openrouter", "chatgpt", "sarvam", "gemini", "groq", "openai", "anthropic", "deepseek", "ollama")
CUSTOM = "custom-"


@dataclass
class Row:
    id: str
    name: str
    key_env: str = ""            # '' when it needs no key
    source: str = ""             # keychain, this session only, environment, or a file; '' when no key is saved
    last4: str = ""
    uses: dict[str, list[str]] = field(default_factory=dict)   # slot -> models it runs there
    custom: bool = False
    note: str = ""
    signs_in: bool = False       # no key to paste: you sign in
    account: str = ""

    @property
    def status(self) -> str:
        if self.signs_in:
            return ("signed in" + (f" as {self.account}" if self.account else "") + ("" if self.source == "kept" else ", only until Jester closes")
                    if self.source else "not signed in")
        if not self.key_env:
            return "no key needed"
        return f"key saved (…{self.last4}, {self.source})" if self.source else "no key"


CLAUDE = "Claude Pro and Max sign-in isn't allowed in other apps by Anthropic, so Claude needs an API key."
NOTES = {"anthropic": CLAUDE, "chatgpt": "Uses the plan you have, within its limits. Speech isn't included.",
         "sarvam": "The key is stored and can be tested. Sarvam's speech and chat models come with a later update.",
         "ollama": "Runs on this computer."}
_session: set[str] = set()       # keys kept in memory only, because there is no keychain


def row(cfg: Config, pid: str) -> Row:
    p = cfg.providers[pid]
    env = str(p.get("key_env") or "")
    if env == SIGNED_IN:
        me = sign_in.account()
        return Row(pid, catalogue.provider_name(pid, p), env, "" if me is None else "kept" if me.kept else "session", uses=slots.uses_of(cfg, pid),
                   note=NOTES.get(pid, ""), signs_in=True, account=me.email if me else "")
    value = get_secret(env) if env else None
    src = ""
    if value:
        src = secret_source(env) or ""
        src = {"environment": "this session only" if env in _session else "environment variable",
               "keychain": "keychain"}.get(src, f"in {src}")
    # Four characters identify a key without giving it away; a very short value is not a key worth hinting at.
    return Row(pid, catalogue.provider_name(pid, p), env, src, value[-4:] if value and len(value) >= 12 else "",
               slots.uses_of(cfg, pid), pid.startswith(CUSTOM), NOTES.get(pid, ""))


def rows(cfg: Config) -> tuple[list[Row], list[Row]]:
    """(the main providers and your own, the others)."""
    ids = [p for p in cfg.providers if p != "fake"]
    mine = [p for p in MAIN if p in ids] + [p for p in ids if p.startswith(CUSTOM)]
    return [row(cfg, p) for p in mine], [row(cfg, p) for p in ids if p not in mine]


def suggest(cfg: Config, value: str) -> str:
    """The provider a pasted key probably belongs to ('' when its prefix doesn't say)."""
    env = onboard.detect_key(value)
    return next((pid for pid, p in cfg.providers.items() if env and p.get("key_env") == env), "")


def save(cfg: Config, pid: str, value: str, store: str = "auto") -> str:
    """Keep a key for one provider; every other provider's key stays as it is. Returns where it went."""
    env = cfg.providers[pid].get("key_env")
    if not env or env == SIGNED_IN:
        raise ValueError(f"{catalogue.provider_name(pid, cfg.providers[pid])} needs no key")
    where = onboard.save_key(env, value, store)
    (_session.add if where == "session" else _session.discard)(env)
    if where != "session" and os.environ.get(env):
        os.environ[env] = value.strip()      # an older value in this process would win over the new key
    return where


def remove(cfg: Config, pid: str) -> str:
    """Delete a provider's key. Returns '' when it is gone, else where a copy remains that isn't Jester's to delete."""
    env = str(cfg.providers[pid].get("key_env") or "")
    if env == SIGNED_IN:
        return "" if sign_in.sign_out() else UNSURE
    session = env in _session
    try:
        import keyring

        if keyring.get_password(SERVICE, env) is not None:
            keyring.delete_password(SERVICE, env)
    except Exception:  # noqa: BLE001 - no keychain here
        pass
    f = config_dir() / ".env"
    if env in _read_dotenv(f):
        _write_dotenv(f, env, None)
    if session:
        os.environ.pop(env, None)
        _session.discard(env)
    left = secret_source(env)
    if left == "environment":
        return f"the environment variable {env}"
    return "the keychain" if left == "keychain" else (left or "")


UNSURE = "OpenAI's side: it didn't confirm, so also remove Jester in ChatGPT's settings"


class Check(NamedTuple):
    ok: bool
    text: str
    refused: bool = False        # the provider says the key is wrong (not just that it couldn't be asked)
    has_credits: bool = True


def test(cfg: Config, pid: str, client: httpx.Client | None = None, value: str = "") -> Check:
    """Ask the provider whether a key works: the one given, else the saved one. Sent to that provider only; free."""
    p = cfg.providers[pid]
    key = value.strip() or get_secret(p.get("key_env"))
    if p.get("key_env") and not key:
        return Check(False, "Not signed in." if p["key_env"] == SIGNED_IN else "No key saved.")
    own = client is None
    from .providers.base import DIRECT_LOCAL
    c = client or httpx.Client(mounts=DIRECT_LOCAL, timeout=15)
    try:
        if pid == "openrouter":
            info = picks.key_info(key or "", c)
            if not info["ok"]:
                return Check(False, info["error"], "rejected" in info["error"])
            left = info.get("limit_remaining")
            return Check(True, "Key works" + (f", ${left:.2f} left on its limit." if left is not None else ".") + (
                "" if info["has_credits"] else " No credits: only free models will run."), False, info["has_credits"])
        if pid == "sarvam":
            # Its model list is public, so it says nothing about the key. This has no audio in it: a good key gets
            # "bad request", a bad one is refused (403), and nothing is transcribed or billed.
            r = c.post(expand_url(p["base_url"]).rstrip("/").removesuffix("/v2") + "/speech-to-text",
                       headers={"api-subscription-key": key or ""})
            if r.status_code in (401, 403):
                return Check(False, "Sarvam refused this key.", True)
            if r.status_code == 402:
                return Check(True, "Key works, but the account has no credits.", False, False)
            return Check(True, "Key works.") if r.status_code in (400, 422) else (
                Check(False, f"Sarvam answered {r.status_code}; try again later."))
        found = (catalogue.load_ollama(cfg, c) if pid == "ollama" else
                 catalogue.load_provider(cfg, pid, c, key=key) if key else catalogue.load_provider(cfg, pid, c))
        if key and not value.strip() and found:          # asked for anyway: from now on they can be chosen
            catalogue.keep(pid, found)
        return Check(True, f"{'Running' if not key else 'Signed in' if p.get('kind') == 'responses' else 'Key works'}: {len(found)} model{'s' if len(found) != 1 else ''}.")
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        bad = code in (401, 403) or (pid == "gemini" and code == 400)      # Gemini says 400 to a wrong key
        return Check(False, "This key was refused." if bad else f"It answered with error {code}.", bad)
    except httpx.HTTPError:
        return Check(False, "Ollama isn't running here." if pid == "ollama" else "Couldn't reach it.")
    except (ValueError, KeyError, TypeError) as e:
        if p.get("kind") == "responses":
            return Check(False, redact(str(e))[:300])
        return Check(False, f"Unexpected reply: {redact(str(e))[:80]}")
    finally:
        if own:
            c.close()


# ---------------------------------------------------------------- your own OpenAI-compatible providers

def check_url(url: str) -> str:
    """The base URL tidied up. Raises ValueError unless it is https, or http on this computer."""
    url = url.strip().rstrip("/").removesuffix("/chat/completions")
    u = urlsplit(url)
    host = u.hostname or ""
    if u.scheme not in ("http", "https") or not host or u.username or u.password or u.query or u.fragment:
        raise ValueError("The base URL must look like https://api.example.com/v1")
    if u.scheme == "http":
        try:
            here = ipaddress.ip_address(host).is_loopback
        except ValueError:
            here = host == "localhost"
        if not here:
            raise ValueError("Use https:// (http is only allowed for a server on this computer): "
                             "the key would travel unprotected.")
    return url


def add_custom(cfg: Config, name: str, url: str, key: str = "") -> tuple[str, Path]:
    """Add a provider of your own. Returns (its id, the config file)."""
    name = " ".join(name.split())[:40]
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        raise ValueError("Give the provider a name.")
    pid = CUSTOM + slug
    if pid in cfg.providers:
        raise ValueError(f"There is already a provider called {name}.")
    url = check_url(url)
    env = f"JESTER_{slug.upper().replace('-', '_')}_API_KEY"
    values: dict[str, Any] = {"label": name, "kind": "openai", "base_url": url}
    if key.strip():
        values["key_env"] = env
        onboard_where = onboard.save_key(env, key)
        if onboard_where == "session":
            _session.add(env)
    path = onboard.save_values(f"providers.{pid}", values, cfg.source or None, "# A provider you added.")
    return pid, path


def remove_custom(cfg: Config, pid: str) -> Path:
    """Forget one of your own providers and its key."""
    if not pid.startswith(CUSTOM):
        raise ValueError("Only providers you added can be removed.")
    if cfg.providers[pid].get("key_env"):
        remove(cfg, pid)
    return onboard.drop_table(f"providers.{pid}", cfg.source or None)
