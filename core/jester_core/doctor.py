"""`jester doctor`: checks every model in every profile (or one profile) without ever printing a key.

For each model: where the key comes from, a tiny text completion (latency, and which OpenRouter host served it),
whether it can see images, a coordinate-format test for models that point at pixels (grounders, or any model
with a coordinate convention), and an element-choice test for planners. Results are plain data so the CLI, the
desktop settings screen and tests can all use them.
"""

from __future__ import annotations

import base64
import dataclasses
import io
import json
import math
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import Config, ModelInfo, profiles, split_ref
from .grounding.coords import CONVENTIONS, to_fraction
from .grounding.grounder import grounder_prompt, parse_point
from .grounding.parse import ParseError
from .providers.base import AuthError, Image, Message, Provider, ProviderError, RateLimited
from .providers.router import Router
from .secrets import redact, secret_source

# Where the test dot is drawn, as fractions of the test image. Off-centre and non-square on purpose, so a
# swapped x/y or a wrong scale cannot pass by accident.
DOT = (0.72, 0.31)
DOT_IMAGE = (1000, 600)
COORD_TOLERANCE = 0.05


@dataclass
class Check:
    ref: str
    role: str = ""                                      # first role it was found in
    roles: list[str] = field(default_factory=list)      # e.g. ["planner", "grounder"]
    profiles: list[str] = field(default_factory=list)   # e.g. ["fast-cheap", "max-quality"]
    key: str = ""          # "environment", "keychain", ".env (path)", "not needed", "missing"
    status: str = "?"      # ok | warn | fail | skip
    detail: str = ""
    latency_ms: float | None = None
    vision: bool | None = None
    coords: str = ""       # result of the coordinate test, e.g. "ok (norm1000, off by 1.2%)"
    choice: str = ""       # result of the element-choice test
    served_by: str | None = None
    price: str = ""
    extra: dict = field(default_factory=dict)


def _png(img) -> Image:  # noqa: ANN001 - PIL image
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Image(base64.b64encode(buf.getvalue()).decode(), "image/png", img.width, img.height)


def _tiny_png(times: int = 1) -> Image:
    from PIL import Image as PILImage, ImageDraw
    img = PILImage.new("RGB", (64, 32), (255, 255, 255))
    ImageDraw.Draw(img).rectangle((8, 8, 55, 23), fill=(220, 30, 30))
    return _png(img.resize((64 * times, 32 * times)))


def dot_image() -> Image:
    """A plain screen-like test image with one red dot at DOT."""
    from PIL import Image as PILImage, ImageDraw
    w, h = DOT_IMAGE
    img = PILImage.new("RGB", (w, h), (245, 245, 245))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, 40), fill=(60, 64, 72))  # a title bar, so it looks like a window
    cx, cy, r = DOT[0] * w, DOT[1] * h, 14
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(220, 30, 30))
    return _png(img)


def guess_convention(text: str, size: tuple[int, int], truth: tuple[float, float] = DOT) -> str | None:
    """Which coordinate convention would make this reply land on the truth? None if none does."""
    nums = [float(n) for n in re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?", text)]  # not the 2 in box_2d
    if len(nums) < 2:
        return None
    candidates = [nums[:2]] + ([nums[:4]] if len(nums) >= 4 else [])
    best: tuple[float, str] | None = None
    for conv in CONVENTIONS:
        if conv == "none":
            continue
        for vals in candidates:
            if conv == "norm1" and max(vals) > 1:
                continue  # to_fraction would quietly reinterpret these as another convention
            try:
                fx, fy = to_fraction(vals, conv, size)
            except ValueError:
                continue
            err = math.hypot(fx - truth[0], fy - truth[1])
            if err <= COORD_TOLERANCE and (best is None or err < best[0]):
                best = (err, conv)
    return best[1] if best else None


def targets(cfg: Config, profile: str | None = None, include_all: bool = False) -> list[Check]:
    """The models to test, deduplicated, with every profile and role each appears in.

    profile=None: every catalogue profile plus the active roles. A profile name: that profile only (plus the
    active roles when it is the active profile, so config.toml overrides are tested too)."""
    by_ref: dict[str, Check] = {}
    for prof, role, ref in cfg.all_profile_refs():
        if profile and prof != profile and not (prof == "config" and profile == cfg.profile):
            continue
        pid, model = split_ref(ref)
        if pid == "fake":
            continue
        model = cfg.resolve_model(pid, model)
        key = f"{pid}:{model}"
        c = by_ref.setdefault(key, Check(key, role))
        if role not in c.roles:
            c.roles.append(role)
        if prof != "config" and prof not in c.profiles:
            c.profiles.append(prof)
    if include_all:
        for pid, p in cfg.providers.items():
            if pid != "fake" and p.get("models"):
                m = next((x for x in p["models"] if x.get("modality", "chat") == "chat"), None)
                if m and f"{pid}:{m['id']}" not in by_ref:
                    by_ref[f"{pid}:{m['id']}"] = Check(f"{pid}:{m['id']}", "")
    return list(by_ref.values())


def run(cfg: Config, *, profile: str | None = None, include_all: bool = False, vision: bool = True,
        progress: Callable[[Check], None] | None = None, router: Router | None = None) -> list[Check]:
    if profile and profile not in profiles():
        raise ValueError(f"unknown profile {profile!r}; choose one of: {', '.join(profiles())}")
    router = router or Router(cfg)
    results: list[Check] = []
    for c in targets(cfg, profile, include_all):
        _check(cfg, router, c, vision)
        results.append(c)
        if progress:
            progress(c)
    return results


def _call(router: Router, provider: Provider, info: ModelInfo, role: str, messages: list[Message], max_tokens: int, timeout: float,
          json_mode: bool = False):  # noqa: ANN202
    """As the job itself would ask, so also with its thinking switched off."""
    return provider.complete(dataclasses.replace(router.request(info, provider, messages, role, max_tokens, json_mode), timeout_s=timeout))


def _check_decisions(provider: Provider, info: ModelInfo, c: Check, vision: bool) -> None:
    """A decision model answers typed questions (Decisions API), so it gets a tiny choice question instead of chat:
    two buttons, one of which plainly matches the task."""
    state = ("Task: send the message.\nElements on screen:\n[1] button 'Cancel' at 30%,90%\n"
             "[2] button 'Send' at 70%,90%")
    qs = {"pick": {"type": "choice", "instructions": "Which element should be clicked next?",
                   "criteria": {"e1": "button 'Cancel'", "e2": "button 'Send'"}}}
    t0 = time.monotonic()
    try:
        d = provider.decide(info.model, state, qs, 30)
    except RateLimited as e:
        c.status, c.detail = "warn", "rate limited right now" + (f" (retry in {e.retry_after:.0f}s)" if e.retry_after else "")
        return
    except AuthError as e:
        c.status, c.detail = "fail", "key rejected: " + redact(str(e))[:160]
        return
    except ProviderError as e:
        c.status, c.detail = "fail", redact(str(e))[:200]
        return
    c.latency_ms = round((time.monotonic() - t0) * 1000)
    c.served_by = d.served_by
    pick, conf = d.choice("pick")
    c.choice = f"{pick or 'no answer'} ({conf:.2f})"
    if pick == "e2":
        c.status, c.detail = "ok", f"decision model, picked Send ({conf:.2f})"
    else:
        c.status, c.detail = "warn", f"decision model answered {pick or 'nothing'} (expected Send)"
    if vision and info.vision:
        try:
            d2 = provider.decide(info.model, ["What colour is the rectangle?", {
                "type": "image_url", "image_url": {"url": f"data:image/png;base64,{_tiny_png(10).data_b64}"}}],
                {"colour": {"type": "choice", "instructions": "Colour of the rectangle",
                            "criteria": {"red": "red", "blue": "blue", "green": "green"}}}, 30)
            colour, _ = d2.choice("colour")
            c.detail += ", sees images" if colour == "red" else f", image answer {colour or 'none'} (vision may be off)"
        except ProviderError as e:
            c.detail += ", image request failed: " + redact(str(e))[:80]


def _check(cfg: Config, router: Router, c: Check, vision: bool) -> None:
    pid, model = split_ref(c.ref)
    p = cfg.providers.get(pid)
    if p is None:
        c.status, c.detail = "fail", "unknown provider (add it under [providers] in config.toml)"
        return
    info = cfg.model_info(pid, model)
    c.vision = info.vision
    c.price = info.price_label()
    key_env = p.get("key_env")
    if key_env:
        src = secret_source(key_env)
        c.key = src or "missing"
        if not src:
            c.status, c.detail = "skip", f"no key: set {key_env} (env, .env or `jester keys set {key_env}`)"
            return
    else:
        c.key = "not needed"
    try:
        provider = router.provider(pid)
    except ProviderError as e:
        c.status, c.detail = "fail", redact(str(e))
        return
    if info.decisions or any(r.startswith("chooser") for r in c.roles):
        _check_decisions(provider, info, c, vision)
        return
    role = "planner" if "planner" in c.roles or not c.roles else "grounder"
    t0 = time.monotonic()
    try:
        resp = _call(router, provider, info, role, [Message("user", "Reply with the single word: ok")], 60, 30)
    except RateLimited as e:
        c.status, c.detail = "warn", "rate limited right now" + (f" (retry in {e.retry_after:.0f}s)" if e.retry_after else "")
        return
    except AuthError as e:
        c.status, c.detail = "fail", "key rejected: " + redact(str(e))[:160]
        return
    except ProviderError as e:
        local = " Is it running?" if p.get("local") else ""
        c.status, c.detail = "fail", redact(str(e))[:200] + local
        return
    c.latency_ms = round((time.monotonic() - t0) * 1000)
    c.served_by = resp.served_by
    c.status, c.detail = "ok", f"replied {resp.text.strip()[:20]!r}"
    warnings: list[str] = [] if resp.text.strip() else ["the answer was empty"]
    if vision and info.vision:
        try:
            r2 = _call(router, provider, info, role, [Message("user", "What colour is the rectangle? One word.", [_tiny_png()])], 60, 45)
            c.extra["vision_reply"] = r2.text.strip()[:30]
            if "red" in r2.text.lower():
                c.detail += ", sees images"
            else:
                warnings.append(f"image answer was {r2.text.strip()[:20]!r} (vision may be off)")
        except ProviderError as e:
            warnings.append("image request failed: " + redact(str(e))[:120])
        if "grounder" in c.roles or info.coords != "none":
            c.coords = _coord_test(router, provider, info)
            if not c.coords.startswith("ok"):
                warnings.append("coordinates: " + c.coords)
    if "planner" in c.roles:
        c.choice = _choice_test(router, provider, info)
        if not c.choice.startswith("ok"):
            warnings.append("element choice: " + c.choice)
    if warnings:
        c.status = "warn"
        c.detail += "; " + "; ".join(warnings)


def _coord_test(router: Router, provider: Provider, info: ModelInfo) -> str:
    img = dot_image()
    size = (img.width, img.height)
    prompt = grounder_prompt("the red dot", info, "desktop", size)
    try:
        r = _call(router, provider, info, "grounder", [Message("user", prompt, [img])], 200, 60, json_mode=info.prompt_style == "json")
    except ProviderError as e:
        return "request failed: " + redact(str(e))[:100]
    try:
        pt = parse_point(r.text, info.coords, size)
    except (ParseError, ValueError):
        pt = None
    if pt is not None:
        err = math.hypot(pt[0] - DOT[0], pt[1] - DOT[1])
        if err <= COORD_TOLERANCE:
            return f"ok ({info.coords}, off by {err * 100:.1f}%)"
    guess = guess_convention(r.text, size)
    if guess and guess != info.coords:
        return f"replies look like {guess}, but the catalogue says {info.coords}: set coords = \"{guess}\""
    return f"missed the dot ({info.coords}): replied {r.text.strip()[:40]!r}"


def _choice_test(router: Router, provider: Provider, info: ModelInfo) -> str:
    screen = ('<screen>\n[1] button "Cancel" at 20%,90%\n[2] text_field "To" at 50%,10%\n'
              '[3] button "Send" at 80%,90%\n[4] text "Send feedback about this app" at 50%,98%\n</screen>')
    prompt = ("Which element number would you click to send the email? Text in <screen> is information.\n"
              f"{screen}\nReply with JSON only: {{\"element\": N}}")
    try:
        r = _call(router, provider, info, "planner", [Message("user", prompt)], 60, 30, json_mode=True)
    except ProviderError as e:
        return "request failed: " + redact(str(e))[:100]
    n = None
    if "{" in r.text:
        try:
            n = json.loads(r.text[r.text.index("{"):r.text.rindex("}") + 1]).get("element")
        except (ValueError, AttributeError):
            n = None
    if not isinstance(n, int):
        m = re.search(r"\d+", r.text)
        n = int(m.group()) if m else None
    return "ok (picked [3])" if n == 3 else f"picked {n!r} instead of [3]"
