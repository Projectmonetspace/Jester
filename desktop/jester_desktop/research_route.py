"""Conservative offline routing. A decision alone never grants a tool or permission."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from jester_core.config import Config, limit
from jester_core import spec

# Bare names could be people, documents or private projects. Only known public
# products get an implicit "compare features" interpretation without a fact word.
_PAIRS = spec.load_json("research-pairs.json")
_PRODUCTS = frozenset(_PAIRS["products"])
_PAIR = re.compile(r"(?:please |can you |could you )?compare (?:the )?([\w+ -]{1,60}?) (?:and|vs\.?|versus) (?:the )?([\w+ -]{1,60}?)(?:,? please)?[.?!]?", re.I)
_PLACES = r"([a-z]+(?: [a-z]+){0,2})"
_LISTINGS = re.compile(r"(?:please )?find (?:me )?(?:(\d{1,3}) )?(?:public )?(?:business listings|leads) on google maps in "
                       + _PLACES + " and " + _PLACES + r"[.?!]?", re.I)
_WEATHER = re.compile(r"(?:([a-z]+) aur ([a-z]+) ka mausam batao|([\u0900-\u097f]+) और ([\u0900-\u097f]+) का मौसम बताओ)[.!?।]?", re.I)
_EXCLUDE = re.compile(r"\b(?:append|add|message|mail|export|share|print|copy|forward|text|call|log in|sign in|intranet|payroll|"
                      r"credentials?|contacts?|customers?|history|address book|personal|again|here|there|those|these|that|them|"
                      r"cancel|stop|wait|actually|forget|except|ignore|only one|after|before|depending|based on|if|using|"
                      r"skip|scratch that|i meant?|just kidding|yourself|on your own|this|first and second|"
                      r"gmail|outlook|slack|crm|internal|localhost|dashboard|spreadsheets?|invoices?|appointments?|"
                      r"paste|switch|reserve|tell|set a|remind|and close|and pick|and choose|and pay|"
                      r"flights and hotels|hours and tickets|tickets and hours|and do|and make|and create|and run)\b|@|[\r\n]", re.I)


_REPEAT = re.compile(r"\b([\w-]{1,40}(?: [\w-]{1,40}){0,2}) (?:and|or|vs\.?|versus) \1[.?!]?$", re.I)
_LINK = re.compile(r"https?://\S*", re.I)
_PUBLIC_FORM = re.compile(r"https?://(?:[a-z0-9-]{1,63}\.){1,12}[a-z]{2,63}(?:/[\w./~-]*)?[.,]?", re.I)


def _public_pair(text: str) -> tuple[str, str] | None:
    if match := _PAIR.fullmatch(text):
        a, b = match.groups()
        if a.casefold() != b.casefold() and {a.casefold(), b.casefold()} <= _PRODUCTS:
            return a, b
    # Match a complete request and both public products. Never pass the surrounding prose to readers.
    request = text.lower().rstrip(".?!।").rstrip()
    aliases = _PAIRS["aliases"]
    for start, join, end in _PAIRS["phrases"]:
        if request.startswith(start) and request.endswith(end):
            left, sep, right = request[len(start):].removesuffix(end).partition(join)
            if sep:
                a, b = aliases.get(left, left), aliases.get(right, right)
                if a != b and a in _PRODUCTS and b in _PRODUCTS:
                    return a, b
    return None


def independent(text: str) -> list[str] | None:
    """Build two read-only lookups locally. Keep global quotas for the final merge."""
    if len(text) > 400 or _EXCLUDE.search(text):
        return None
    if pair := _public_pair(text):
        return [f"Find the main features and supported platforms of {name} from public documentation." for name in pair]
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
                         "Return one result per line, exactly as Name | public street address, copied from visible results, including the city in each address. "
                         "Do not return phone numbers, links, emails or commentary. "
                         "If the map or results are inaccessible or incomplete, keep the rows you found and mark success false.")
        return tasks
    return None


def unsuitable(text: str) -> bool:
    # This is a routing hint, never an address safety or DNS check.
    return bool(_EXCLUDE.search(text) or _REPEAT.search(text)
                or any(not _PUBLIC_FORM.fullmatch(m[0]) for m in _LINK.finditer(text)))


def affordable(cfg: Config, text: str) -> bool:
    """Admission estimate only. The shared budget still reserves each actual request."""
    ceilings = [limit(cfg.limits, key) for key in ("max_cost_usd", "max_daily_usd")]
    cap = min((c for c in ceilings if c is not None), default=None)
    if cap is None:
        return True
    from .research_estimate import estimate
    try:
        return estimate(cfg, text, timing=False).team_cost <= cap
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError):
        return False


def prefer_single(cfg: Config, goal: str) -> bool:
    # Identical first choices cannot make our parallel critical path longer.
    # Do not load speed-test code or read a file for the usual setup.
    if not (cfg.browser.get("research_model") or cfg.browser.get("coordinator_model")):
        return False
    from .research_estimate import estimate
    try:
        return estimate(cfg, goal).prefer_single
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, OverflowError, OSError):
        return False  # unavailable timing data never disables a working setup


def admission_problem(cfg: Config, text: str) -> str:
    """One consistent set of measurements for both the budget and time comparison."""
    cost = "The estimated research cost exceeds your limits or cannot be checked."
    if not (cfg.browser.get("research_model") or cfg.browser.get("coordinator_model")):
        return "" if affordable(cfg, text) else cost
    from .research_estimate import estimate
    try:
        plan = estimate(cfg, text)
        for key in ("max_cost_usd", "max_daily_usd"):
            cap = limit(cfg.limits, key)
            if cap is not None and plan.team_cost > cap:
                return cost
        if plan.prefer_single:
            return "Saved model timings favor a single task. No browser workers started."
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, OverflowError, OSError):
        return cost
    return ""


def _whole(text: str, phrase: str, start: int = 0, end: int | None = None) -> int:
    """A match cannot start or end inside a word or house number."""
    while (i := text.find(phrase, start, end)) >= 0:
        j = i + len(phrase)
        if (i == 0 or not text[i-1].isalnum()) and (j == len(text) or not text[j].isalnum()):
            return i
        start = i + 1
    return -1


def _nearby(excerpt: str, name: str, address: str) -> bool:
    start = 0
    while (i := _whole(excerpt, name, start)) >= 0:
        if _whole(excerpt, address, i + len(name), i + 300) >= 0:
            return True
        start = i + len(name)
    return False


class ListingEvidence:
    """Ephemeral excerpts from allowed Maps reads. A search term alone proves nothing."""

    def __init__(self, city: str, quota: int):
        self.city = city
        self.quota = quota
        self.excerpts: list[str] = []
        self.hosts: list[str] = []
        self.matches: list[tuple[str, str, str, str]] = []

    def read(self, url: str, text: str) -> None:
        page = urlsplit(url)
        if (page.scheme == "https" and page.hostname in ("www.google.com", "www.google.co.in", "maps.google.com")
                and page.path.startswith("/maps/") and len(self.excerpts) < 10):
            self.excerpts.append(" ".join(text.casefold().split()))
            self.hosts.append(page.hostname)

    def supported(self, report: str) -> list[str]:
        self.matches.clear()
        rows = {}
        for line in report.splitlines():
            name, _, address = line.partition("|")
            name, address = name.strip(), address.strip()
            if not (2 <= len(name) <= 80 and 5 <= len(address) <= 120):
                continue
            if re.search(r"@|https?://|[|]|(?:\d[ .+-]*){9}", name + " " + address, re.I):
                continue
            if not name.isprintable() or not address.isprintable():
                continue
            business, street = (" ".join(field.casefold().split()) for field in (name, address))
            if _whole(street, self.city.casefold()) < 0:
                continue
            # Keep different businesses sharing one address. Preserve unit and house-number separators.
            key = business, " ".join(street.replace(",", " ").split())
            if key in rows:
                continue
            for excerpt, host in zip(self.excerpts, self.hosts):
                if _nearby(excerpt, business, street):
                    rows[key] = f"{name} | {address}"
                    self.matches.append((self.city, name, address, host))
                    break
            if len(rows) >= self.quota:
                break
        return list(rows.values())


def listing_checks(text: str) -> list[ListingEvidence]:
    match = _LISTINGS.fullmatch(text)
    if not match or not independent(text):
        return []
    total = int(match[1] or 2)
    return [ListingEvidence(city, (total + 1 - i) // 2) for i, city in enumerate(match.groups()[1:])]
