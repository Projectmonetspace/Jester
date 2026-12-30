"""Optional role selection from two explicitly authorized models per research role."""
from __future__ import annotations

import math
import time
from dataclasses import replace

from jester_core.config import Config, split_ref

ROLES = (("research", "Readers"), ("coordinator", "Coordinator"))


def alternatives(cfg: Config) -> bool:
    return any(cfg.browser.get(role + "_alternate") for role, _ in ROLES)


def _choice(cfg, primary, alternate, saved, now):
    from jester_core.speedtest import KEEP_S

    if not primary:
        return False, "pin a primary model first"
    provider, name = split_ref(primary)
    other, alt = split_ref(alternate)
    if provider != other or provider not in cfg.providers:
        return False, "use one configured provider for both models"
    if not name or not alt or name == alt or name.startswith("@") or alt.startswith("@"):
        return False, "choose two distinct fixed model names"
    a, b = cfg.model_info(provider, name), cfg.model_info(other, alt)
    if a.decisions or b.decisions or (a.vision and not b.vision) or (a.json_mode and not b.json_mode):
        return False, "capabilities differ"
    if a.hosts or b.hosts or a.routing or b.routing:
        return False, "variable host rates"
    first, second = a.price_for(), b.price_for()
    if not all(type(rate) in (int, float) and math.isfinite(rate) and rate >= 0 for rate in (*first, *second)):
        return False, "unknown price"
    if any(y > x for x, y in zip(first, second)):
        return False, "higher token rate"
    times = []
    for ref in (primary, alternate):
        row = saved.get(ref, {})
        seconds, at = row.get("s"), row.get("at")
        if not (type(seconds) in (float, int) and 0 < seconds <= 600
                and type(at) in (float, int) and 0 <= now - at < KEEP_S):
            return False, "measure both in Settings → Models"
        times.append(seconds)
    if times[1] > times[0] * 0.8:
        return False, "less than 20% time saved in short tests"
    return True, f"short test {times[1]:.2f} s vs {times[0]:.2f} s"


def select(cfg: Config, saved=None) -> tuple[Config, str]:
    """Freeze the choices for the whole job. Leave the caller and ordinary planner chain alone."""
    if not alternatives(cfg):
        return cfg, ""
    if saved is None:
        from jester_core.speedtest import saved as measurements
        saved = measurements()
    browser = cfg.browser.copy()
    notes = []
    now = time.time()
    for role, label in ROLES:
        alternate = browser.pop(role + "_alternate", "")
        if not alternate:
            continue
        key = role + "_model"
        primary = browser.get(key, "").strip()
        try:
            use, reason = _choice(cfg, primary, alternate.strip(), saved, now)
        except (ValueError, KeyError, AttributeError, TypeError, OverflowError, IndexError):
            use, reason = False, "check the alternative model and measurements"
        if use:
            browser[key] = alternate.strip()
        notes.append(f"{label} use {browser.get(key) or 'the planner chain'} ({reason})." if role == "research"
                     else f"Coordinator uses {browser.get(key) or 'the planner chain'} ({reason}).")
    return replace(cfg, browser=browser), " ".join(notes)
