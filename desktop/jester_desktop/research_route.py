"""Conservative offline routing. A decision alone never grants a tool or permission."""
from __future__ import annotations

import re

from jester_core.budget import worst_case
from jester_core.config import Config, limit, split_ref

# Bare names could be people, documents or private projects. Only known public
# products get an implicit "compare features" interpretation without a fact word.
_PRODUCTS = frozenset("""jester|openultron|opensky|openskydive|deskdive|skyfall|freefall|skydive|chrome|firefox|edge|safari|brave|opera|vivaldi|chromium|python|rust|kotlin|swift|java|javascript|typescript|go|libreoffice|onlyoffice|microsoft office|google docs|visual studio code|visual studio|android studio|intellij idea|android|ios|macos|windows|linux|ubuntu|debian""".split("|"))
_PAIR = re.compile(r"(?:please |can you |could you )?compare (?:the )?([\w+ -]{1,60}?) (?:and|vs\.?|versus) (?:the )?([\w+ -]{1,60})[.?!]?", re.I)
_PLACES = r"([a-z]+(?: [a-z]+){0,2})"
_LISTINGS = re.compile(r"(?:please )?find (?:me )?(?:(\d{1,3}) )?(?:public )?(?:business listings|leads) on google maps in "
                       + _PLACES + " and " + _PLACES + r"[.?!]?", re.I)
_WEATHER = re.compile(r"(?:([a-z]+) aur ([a-z]+) ka mausam batao|([\u0900-\u097f]+) और ([\u0900-\u097f]+) का मौसम बताओ)[.!?।]?", re.I)
_EXCLUDE = re.compile(r"\b(?:append|add|message|mail|export|share|print|copy|forward|text|call|log in|sign in|intranet|payroll|"
                      r"credentials?|contacts?|customers?|history|address book|personal|again|here|there|those|these|that|them|"
                      r"cancel|stop|wait|actually|forget|except|ignore|only one|after|before|depending|based on|if|using|"
                      r"flights and hotels|hours and tickets|tickets and hours|and do|and make|and create|and run)\b|@|[\r\n]", re.I)


def independent(text: str) -> list[str] | None:
    """Build two read-only lookups locally. Keep global quotas for the final merge."""
    if len(text) > 400 or _EXCLUDE.search(text):
        return None
    if match := _PAIR.fullmatch(text):
        a, b = match.groups()
        if a.casefold() != b.casefold() and {a.casefold(), b.casefold()} <= _PRODUCTS:
            return [f"Find the main features and supported platforms of {name} from public documentation." for name in (a, b)]
    if match := _WEATHER.fullmatch(text):
        a, b = match.groups()[:2] if match[1] else match.groups()[2:]
        if a.casefold() != b.casefold():
            return [f"Check the current weather in {place}." for place in (a, b)]
    if match := _LISTINGS.fullmatch(text):
        count, a, b = match.groups()
        if a.casefold() == b.casefold() or (count and not 2 <= int(count) <= 100):
            return None
        if re.search(r"\b(?:and|or|then|save|send|write|open|skip|delete|my|without|private|not|no|instead)\b", a + " " + b, re.I):
            return None
        total = int(count) if count else 0
        tasks = []
        for i, place in enumerate((a, b)):
            number = str((total + 1 - i) // 2) if count else "some"
            tasks.append(f"Look up {number} public business listings on Google Maps in {place}. "
                         "Report only names and public business locations supported by visible results. "
                         "If the map or results are inaccessible or incomplete, report the gap and mark success false.")
        return tasks
    return None


def unsuitable(text: str) -> bool:
    return bool(_EXCLUDE.search(text))


def affordable(cfg: Config, text: str) -> bool:
    """Admission estimate only. The shared budget still reserves each actual request."""
    ceilings = [limit(cfg.limits, key) for key in ("max_cost_usd", "max_daily_usd")]
    cap = min((c for c in ceilings if c is not None), default=None)
    if cap is None:
        return True
    try:
        unknown = tuple(cfg.limits.get("unknown_price_per_m", [5.0, 15.0]))
        estimate = 0.0
        # Two reads, reports and a merge. A nonlocal split also needs planning.
        for role, calls in (("research", 4), ("coordinator", 1 if independent(text) else 2)):
            ref = cfg.browser.get(role + "_model") or cfg.roles["planner"][0]
            price = cfg.model_info(*split_ref(ref)).price_for()
            estimate += calls * worst_case(800, 200, *price, unknown=unknown)
        return estimate <= cap
    except (KeyError, IndexError, TypeError, ValueError):
        return False
