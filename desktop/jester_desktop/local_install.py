"""Explicit, pinned Ollama installs. No discovery or network access at import time."""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from jester_core import onboard
from jester_core.config import Config, expand_url

from . import capacity

_LOCK = threading.Lock()
_BASE = "http://127.0.0.1:11434"
_REGISTRY = "https://registry.ollama.ai/v2/library/qwen3/manifests/"


@dataclass(frozen=True)
class Model:
    tag: str
    digest: str
    size: int
    ram: int

    @property
    def name(self):
        return f"qwen3:{self.tag}"


# SHA-256 of the exact registry manifest, also returned by Ollama's /api/tags.
SMALL = Model("1.7b", "8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7", 1_360_000_000, 4)
LARGE = Model("4b", "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7", 2_500_000_000, 8)


class SetupError(Exception):
    """Safe for display. Never include service response bodies or user URLs."""


def _standard(cfg: Config) -> bool:
    p = cfg.providers.get("ollama", {})
    url = expand_url(str(p.get("base_url", ""))).rstrip("/")
    return (url in (_BASE + "/v1", "http://localhost:11434/v1")
            and not p.get("key_env") and p.get("kind") == "openai")


def recommend(cfg: Config, requested: Model | None = None) -> Model:
    if not _standard(cfg):
        raise SetupError("Automatic setup needs the standard Ollama address on this computer, port 11434.")
    try:
        total, free = capacity.memory()
        tier = capacity.profile(capacity.processor(), capacity.logical_processors(), total,
                                cfg.browser.get("capacity", "auto"))
    except (OSError, ValueError, AttributeError, ImportError, KeyError):
        raise SetupError("Could not check CPU and memory. Automatic download is off.") from None
    if tier == "economy":
        raise SetupError("Economy keeps automatic model downloads off to protect responsiveness. You can still browse installed models.")
    large = tier in ("performance", "workstation") and free >= LARGE.ram * capacity.GIB
    selected = requested or (LARGE if large else SMALL)
    if selected not in (SMALL, LARGE) or (selected == LARGE and not large) or free < selected.ram * capacity.GIB:
        raise SetupError("Not enough available memory for this model. Close other apps and check again.")
    battery = capacity.battery_percent()
    if battery is not None and battery < 20:
        raise SetupError("Charge this computer before downloading or testing the model.")
    return selected


def _read(response: httpx.Response, limit: int = 1_000_000) -> dict:
    if response.status_code != 200:
        raise SetupError("The service refused this step. Check Ollama and try again.")
    data = bytearray()
    for block in response.iter_bytes(16384):
        data.extend(block)
        if len(data) > limit:
            raise SetupError("The service sent too much data.")
    body = json.loads(data)
    if not isinstance(body, dict):
        raise SetupError("Unexpected response from Ollama.")
    return body


def _present(client: httpx.Client, model: Model) -> bool:
    with client.stream("GET", _BASE + "/api/tags") as response:
        models = _read(response).get("models")
    if not isinstance(models, list) or any(not isinstance(m, dict) or not (m.get("name") or m.get("model")) for m in models):
        raise SetupError("Could not check installed models.")
    found = [m for m in models if model.name in (m.get("name"), m.get("model"))]
    if not found:
        return False
    if len(found) != 1 or found[0].get("digest") != model.digest:
        raise SetupError("A different model has this name. No further action taken. Review it in Ollama.")
    return True


def _pull(client: httpx.Client, model: Model, check: Callable, report: Callable) -> None:
    try:
        available = shutil.disk_usage(Path.home()).free
    except OSError:
        raise SetupError("Could not check the home drive's free space.") from None
    if available < model.size + capacity.GIB:
        raise SetupError("Free up space on the home drive for this model plus 1 GiB of working space.")
    report("Checking the release on registry.ollama.ai…")
    with httpx.stream("GET", _REGISTRY + model.tag, timeout=20, follow_redirects=False) as response:
        digest = hashlib.sha256()
        size = 0
        for block in response.iter_bytes(16384):
            size += len(block)
            if size > 65536:
                raise SetupError("Unexpected registry response.")
            digest.update(block)
        if response.status_code != 200 or digest.hexdigest() != model.digest:
            raise SetupError("Could not confirm the expected model release. No download started.")
    check()
    if _present(client, model):
        return
    report("Downloading through Ollama…")
    last = -1
    with client.stream("POST", _BASE + "/api/pull", json={"model": model.name, "stream": True}) as r:
        if r.status_code != 200:
            raise SetupError("Ollama refused the download. Check your installation and disk space.")
        buffer = bytearray()
        for data in r.iter_bytes():
            check()
            buffer.extend(data)
            while b"\n" in buffer:
                line, _, buffer = buffer.partition(b"\n")
                if not line.strip():
                    continue
                item = json.loads(line)
                if not isinstance(item, dict) or "error" in item:
                    raise SetupError("Ollama could not finish the download. Retry to resume available parts.")
                if item.get("status") == "success":
                    return
                done = item.get("completed")
                if type(done) is int and 0 <= done <= model.size:
                    percent = int(100 * done / model.size)
                    if percent > last:
                        report(f"Downloading {model.name} · {percent}%")
                        last = percent
            if len(buffer) > 65536:
                raise SetupError("Unexpected download response.")
    raise SetupError("Download interrupted. Retry to resume available parts.")


def install(cfg: Config, model: Model, cancel: threading.Event, report: Callable[[str], None]) -> float:
    """Check for a local copy first. Return seconds for the fixed local inference probe."""
    deadline = time.monotonic() + 3600

    def check():
        if cancel.is_set():
            raise SetupError("Stopped. Ollama may retain downloaded parts. Your settings are unchanged.")
        if time.monotonic() > deadline:
            raise SetupError("Setup timed out. Check Ollama before retrying.")

    if not _LOCK.acquire(blocking=False):
        raise SetupError("Another model is being installed.")
    try:
        check()
        recommend(cfg, model)
        report("Checking local Ollama…")
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(45, connect=5)) as client:
            if not _present(client, model):
                check()
                _pull(client, model, check, report)
            check()
            if not _present(client, model):
                raise SetupError("Ollama did not report the expected model after downloading.")
            recommend(cfg, model)
            check()
            report("Checking a short local reply…")
            started = time.monotonic()
            with client.stream("POST", _BASE + "/api/generate", json={
                "model": model.name, "prompt": "Reply only with OK.", "stream": False, "think": False,
                "keep_alive": 0, "options": {"temperature": 0, "num_predict": 8, "num_ctx": 2048},
            }) as response:
                reply = _read(response, 65536)
            elapsed = time.monotonic() - started
            check()
            if (reply.get("done") is not True or reply.get("model") != model.name
                    or str(reply.get("response", "")).strip().rstrip(".").upper() != "OK"):
                raise SetupError("The model did not pass the local reply test. Your settings are unchanged.")
            return elapsed
    except (ValueError, OSError, httpx.HTTPError):
        raise SetupError("Could not finish setup. Check that Ollama is running, then retry.") from None
    finally:
        _LOCK.release()


def use_for_screen(cfg: Config, model: Model):
    """A separate user action. Disable cloud screen fallbacks, keep voice choices unchanged."""
    recommend(cfg, model)
    return onboard.save_roles({"planner": ["ollama:" + model.name], "chooser": [], "chooser_vision": [],
                               "grounder": []}, cfg.source or None)
