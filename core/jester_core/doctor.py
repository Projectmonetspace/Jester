"""`jester doctor`: checks every configured provider and model without ever printing a key.

For each provider used by a role (or all providers with --all): where the key comes from, whether the
endpoint answers, a tiny text completion, and (for vision models) an image completion. Results are plain
data so the CLI, the desktop settings screen and tests can all use them.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import Config
from .providers.base import AuthError, Image, Message, ProviderError, RateLimited, Request
from .providers.router import Router
from .secrets import redact, secret_source


@dataclass
class Check:
    ref: str
    role: str = ""
    key: str = ""          # "env", "keychain", ".env (path)", "not needed", "missing"
    status: str = "?"      # ok | warn | fail | skip
    detail: str = ""
    latency_ms: float | None = None
    vision: bool | None = None
    extra: dict = field(default_factory=dict)


def _tiny_png() -> Image:
    from PIL import Image as PILImage
    img = PILImage.new("RGB", (64, 32), (255, 255, 255))
    for x in range(8, 56):
        for y in range(8, 24):
            img.putpixel((x, y), (220, 30, 30))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Image(base64.b64encode(buf.getvalue()).decode(), "image/png", 64, 32)


def run(cfg: Config, *, include_all: bool = False, vision: bool = True,
        progress: Callable[[Check], None] | None = None, router: Router | None = None) -> list[Check]:
    router = router or Router(cfg)
    refs: list[tuple[str, str, str]] = []
    for role in ("actor", "planner"):
        for pid, model in cfg.chain(role):
            refs.append((role, pid, model))
    if include_all:
        seen = {p for _, p, _ in refs}
        for pid, p in cfg.providers.items():
            if pid not in seen and pid != "fake" and p.get("models"):
                refs.append(("", pid, p["models"][0]["id"]))
    results: list[Check] = []
    for role, pid, model in refs:
        c = _check(cfg, router, role, pid, model, vision)
        results.append(c)
        if progress:
            progress(c)
    return results


def _check(cfg: Config, router: Router, role: str, pid: str, model: str, vision: bool) -> Check:
    ref = f"{pid}:{model}"
    c = Check(ref, role)
    p = cfg.providers.get(pid)
    if p is None:
        c.status, c.detail = "fail", "unknown provider (add it under [providers] in config.toml)"
        return c
    key_env = p.get("key_env")
    if key_env:
        src = secret_source(key_env)
        c.key = src or "missing"
        if not src:
            c.status, c.detail = "skip", f"no key: set {key_env} (env, .env or `jester keys set {key_env}`)"
            return c
    else:
        c.key = "not needed"
    info = cfg.model_info(pid, model)
    c.vision = info.vision
    try:
        provider = router.provider(pid)
    except ProviderError as e:
        c.status, c.detail = "fail", redact(str(e))
        return c
    t0 = time.monotonic()
    try:
        resp = provider.complete(Request([Message("user", "Reply with the single word: ok")], model,
                                         max_tokens=10, temperature=0, timeout_s=30))
    except RateLimited as e:
        c.status, c.detail = "warn", "rate limited right now" + (f" (retry in {e.retry_after:.0f}s)" if e.retry_after else "")
        return c
    except AuthError as e:
        c.status, c.detail = "fail", "key rejected: " + redact(str(e))[:160]
        return c
    except ProviderError as e:
        local = " Is it running?" if p.get("local") else ""
        c.status, c.detail = "fail", redact(str(e))[:200] + local
        return c
    c.latency_ms = round((time.monotonic() - t0) * 1000)
    c.status, c.detail = "ok", f"replied {resp.text.strip()[:20]!r}"
    if vision and info.vision:
        try:
            r2 = provider.complete(Request([Message("user", "What colour is the rectangle? One word.", [_tiny_png()])],
                                           model, max_tokens=10, temperature=0, timeout_s=45))
            seen = "red" in r2.text.lower()
            c.extra["vision_reply"] = r2.text.strip()[:30]
            if not seen:
                c.status, c.detail = "warn", f"text ok, but the image answer was {r2.text.strip()[:20]!r} (vision may be off)"
            else:
                c.detail += ", sees images"
        except ProviderError as e:
            c.status, c.detail = "warn", "text ok, image request failed: " + redact(str(e))[:120]
    return c
