"""A list of local businesses in Excel, each checked on its own website.

"Put 100 dental clinics in Pune with phone and website into clinics.xlsx": the map gives the names, the business's own
website confirms them and gives the contacts it publishes there, doubles are joined, and the workbook says for every row
where it comes from. What is missing is said, never filled in.

- Map data: OpenStreetMap (Nominatim finds the city, Overpass the businesses). They get the kind of business and the city.
- Websites: plain page requests, nothing else. robots.txt is followed, and at most three pages of a site are read.
  Addresses in the map can be entered by anyone, so none may point into your own network.
- The rows go into the file. The model that asked is told only how many there are and what is missing.
"""
from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import socket
import threading
import time
import unicodedata
import urllib.request
import urllib.robotparser
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from ..safefile import free_name
from . import Ask, Tool, ToolError

AGENT = "Jester"
CITY_URL = "https://nominatim.openstreetmap.org/search"
MAP_URLS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter")
KEYS = ("amenity", "shop", "healthcare", "office", "craft", "tourism", "leisure")
KIND = re.compile(rf"(?:{'|'.join(KEYS)})=[a-z][a-z0-9_]{{1,40}}")
MAP_WAITS_S = (0, 5, 15, 30)  # the public servers are often busy for a moment
CITY_WAITS_S = (0, 2, 6)      # the same for finding the city
MAX_ROWS = 200
MAX_FOUND = 1500             # of the map, before the choice
MAX_DEGREES = 1.2            # how wide a "city" may be
SITES_AT_ONCE = 8            # at most; Lists.workers says how many this computer should do
SITES_PER_ROW = 2            # so many more are tried than rows asked for, because not every website can be read
SITE_S = 8.0                 # one page
ALL_SITES_S = 150.0          # then the rest is written as not checked
PAGE_BYTES = 1_500_000
MAX_HOPS = 4
PAGES = 3                    # of one site: the first, and two that sound like "contact"
COLUMNS = ("Business", "Address", "Phone", "E-mail", "Website", "Checked", "Source of the contacts", "Source of the entry")
CONFIRMED, OTHER_NAME, NO_SITE, NO_TIME = "Confirmed on its website", "Website doesn't name it", "No website known", "Not checked (no time left)"
# One sign alone can be a namesake in another city, or a number that several businesses share. Its contacts are not taken over.
ONLY_NAME = "Tentative: the website has this name, but not its place or phone"
ONLY_PHONE = "Tentative: the website has this phone number, but not its name"
CREDIT = "Map data © OpenStreetMap contributors, Open Database License: https://www.openstreetmap.org/copyright"


@dataclass
class Place:
    name: str
    address: str = ""
    phones: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    website: str = ""
    lat: float | None = None
    lon: float | None = None
    source: str = ""                 # where the entry comes from
    checked: str = ""
    contacts: str = ""               # where the contacts come from
    origin: dict[str, str] = field(default_factory=dict)     # a contact -> its page, for one that isn't from `contacts`

    def _from(self, contact: str) -> str:
        return self.origin.get(digits(contact) if "@" not in contact else contact.casefold(), self.contacts)

    def row(self) -> tuple[str, ...]:
        phones, mails = self.phones[:3], self.emails[:2]
        pages = [self._from(c) for c in (*phones, *mails)]
        one = len(set(pages)) < 2
        where = (pages[0] if pages else self.contacts) if one else "\n".join(f"{c}: {p}" for c, p in zip((*phones, *mails), pages, strict=True) if p)
        return self.name, self.address, "; ".join(phones), "; ".join(mails), self.website, self.checked, where, self.source


# ------------------------------------------------------------------------------ fetching

class Refused(Exception):
    """Why a page wasn't read, for the workbook."""


def _public(host: str, resolve: Callable[..., Any], proxied: bool) -> bool:
    """Every address this name stands for is on the internet, not in your own network."""
    if host == "localhost" or "." not in host.strip(".") or host.endswith((".local", ".internal", ".lan", ".home", ".arpa")):
        return False
    try:
        return ipaddress.ip_address(host.strip("[]")).is_global
    except ValueError:
        pass
    try:
        found = {r[4][0].partition("%")[0] for r in resolve(host, None, type=socket.SOCK_STREAM)}
    except OSError:
        return proxied               # only the proxy can look names up, and it decides where they lead
    return bool(found) and all(ipaddress.ip_address(a).is_global for a in found)


class Web:
    """Reads public pages. No cookies, no forms, nothing but GET."""

    def __init__(self, client: Any = None, resolve: Callable[..., Any] = socket.getaddrinfo) -> None:
        import httpx
        self._own = client is None
        self.client = client or httpx.Client(timeout=SITE_S, headers={"User-Agent": AGENT, "Accept": "text/html,*/*;q=0.5"})
        self.resolve = resolve
        self.proxied = bool(urllib.request.getproxies().get("https"))
        self._robots: dict[str, Any] = {}

    def close(self) -> None:
        if self._own:
            self.client.close()

    def _get(self, url: str, kinds: tuple[str, ...], stop: Callable[[], bool]) -> tuple[int, str, str]:
        for _ in range(MAX_HOPS):
            u = urlsplit(url)
            if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.port not in (None, 80, 443):
                raise Refused("not an ordinary web address")
            if not _public(u.hostname.lower(), self.resolve, self.proxied):
                raise Refused("the address is not on the public internet")
            with self.client.stream("GET", url, follow_redirects=False) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    self.client.cookies.clear()
                    continue
                if r.status_code != 200:
                    return r.status_code, url, ""
                if not r.headers.get("content-type", "text/html").lower().startswith(kinds):
                    raise Refused("not a web page")
                data, end = bytearray(), time.monotonic() + SITE_S
                for chunk in r.iter_bytes(1 << 15):
                    data += chunk
                    if len(data) > PAGE_BYTES or time.monotonic() > end or stop():
                        break
                self.client.cookies.clear()
                return 200, url, bytes(data[:PAGE_BYTES]).decode(r.charset_encoding or "utf-8", "replace")
        raise Refused("too many redirects")

    def _may(self, url: str, stop: Callable[[], bool]) -> bool:
        u = urlsplit(url)
        site = f"{u.scheme}://{u.netloc}"
        if site not in self._robots:
            rules = urllib.robotparser.RobotFileParser()
            status, _, text = self._get(site + "/robots.txt", ("text/", "application/octet-stream"), stop)
            if status == 200:
                rules.parse(text.splitlines())
            elif status >= 500 or status == 429:
                rules.disallow_all = True
            else:
                rules.allow_all = True
            self._robots[site] = rules
        return self._robots[site].can_fetch(AGENT, url)

    def page(self, url: str, stop: Callable[[], bool] = lambda: False) -> tuple[str, str]:
        """(the address it ended at, its HTML)."""
        import httpx
        try:
            if not self._may(url, stop):
                raise Refused("the website asks programs not to read it")
            status, at, html = self._get(url, ("text/html", "application/xhtml"), stop)
        except (httpx.HTTPError, httpx.InvalidURL, UnicodeError, ValueError, LookupError) as e:
            raise Refused(f"no answer ({type(e).__name__})") from None
        if status != 200:
            raise Refused(f"the website answered {status}")
        return at, html


# ------------------------------------------------------------------------------ what a page says

_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9][\w.+-]{0,63}@[A-Za-z0-9](?:[A-Za-z0-9-]*\.)+[A-Za-z]{2,24}(?![\w-])")
_PHONE = re.compile(r"(?<![\w/.-])(?:\+|\(|\d)(?:[\d()/ .-]{7,20})\d(?![\w/-])")
_NOT_MAIL = re.compile(r"\.(?:png|jpe?g|gif|svg|webp|css|js)$|@(?:example|sentry|wixpress|domain|email)\b|^(?:no-?reply|donotreply)@", re.I)
_CONTACT = re.compile(r"contact|kontakt|contacto|contatti|impressum|about|locat|reach-us|find-us|visit|संपर्क", re.I)


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.data: list[str] = []            # JSON-LD blocks
        self._skip = 0
        self._json = False
        self._link: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "template"):
            self._skip += 1
            self._json = tag == "script" and (a.get("type") or "").lower().startswith("application/ld+json")
            if self._json:
                self.data.append("")
        elif tag == "a" and a.get("href"):
            self._link = [str(a["href"]), ""]
        elif tag == "meta" and (a.get("property") or a.get("name") or "").lower() in ("og:site_name", "og:title", "description"):
            self.text.append(a.get("content") or "")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "template"):
            self._skip, self._json = max(0, self._skip - 1), False
        elif tag == "a" and self._link is not None:
            self.links.append((self._link[0], self._link[1]))
            self._link = None
        elif tag in ("p", "div", "li", "td", "br", "h1", "h2", "h3", "h4", "span", "title", "th", "address", "footer", "section"):
            self.text.append("\n")

    def handle_data(self, data: str) -> None:
        if self._json:
            self.data[-1] += data
        elif not self._skip:
            self.text.append(data)
            if self._link is not None:
                self._link[1] += data


def _nodes(value: Any, depth: int = 0) -> Iterable[dict[str, Any]]:
    if depth > 6:
        return
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from _nodes(v, depth + 1)
    elif isinstance(value, list):
        for v in value[:50]:
            yield from _nodes(v, depth + 1)


def digits(phone: str) -> str:
    """What two spellings of one number have in common: its last nine digits."""
    return re.sub(r"\D", "", phone)[-9:]


def _phone(text: str) -> str:
    text = " ".join(unquote(text).split()).strip(" .-/")
    n = len(re.sub(r"\D", "", text))
    if not 8 <= n <= 15 or text.count("(") != text.count(")") or re.fullmatch(r"(?:19|20)\d\d\s*[-/]\s*(?:19|20)\d\d", text):
        return ""
    return text if re.fullmatch(r"[+\d][\d()/ .-]*|\(\+?\d+\)[\d()/ .-]*", text) else ""


def _merge(into: list[str], new: Iterable[str], key: Callable[[str], str]) -> None:
    have = {key(x) for x in into}
    for x in new:
        if x and key(x) not in have:
            have.add(key(x))
            into.append(x)


def read(html: str) -> tuple[str, list[str], list[str], list[tuple[str, str]]]:
    """(its words, phones, e-mail addresses, links) of one page. Contacts that are marked as such come first."""
    page = _Page()
    try:
        page.feed(html)
        page.close()
    except (AssertionError, ValueError):       # broken markup: what was read so far counts
        pass
    phones: list[str] = []
    emails: list[str] = []
    names: list[str] = []
    for block in page.data[:20]:
        try:
            found = list(_nodes(json.loads(block)))
        except (ValueError, RecursionError):
            continue
        for node in found[:200]:
            for key, into in (("telephone", phones), ("email", emails), ("name", names)):
                for v in node.get(key) if isinstance(node.get(key), list) else [node.get(key)]:
                    if isinstance(v, str) and len(v) < 200:
                        into.append(v.removeprefix("mailto:").removeprefix("tel:"))
    for href, _ in page.links:
        low = href.lower()
        if low.startswith("tel:"):
            phones.append(href[4:])
        elif low.startswith("mailto:"):
            emails.append(unquote(href[7:]).partition("?")[0])
    text = re.sub(r"[ \t\xa0]+", " ", "".join(page.text))
    clear: list[str] = []
    _merge(clear, (_phone(p) for p in phones), digits)
    if not clear:                                # numbers in running text are a guess, so only without marked ones
        _merge(clear, (_phone(m[0]) for m in _PHONE.finditer(text)), digits)
    mails: list[str] = []
    _merge(mails, (e for raw in (*emails, *_EMAIL.findall(text)) if (e := raw.strip().strip(".")) and _EMAIL.fullmatch(e)
                   and not _NOT_MAIL.search(e)), str.casefold)
    return " ".join([*names, text]), clear, mails, page.links


@lru_cache(maxsize=4096)
def _short_plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"\w+", "".join(c for c in text if not unicodedata.combining(c))))


def _plain(text: str) -> str:
    return _short_plain(text) if len(text) <= 200 else _short_plain.__wrapped__(text)       # names again and again, a page once


_COMMON = set("the and of a an dr doctor clinic clinics centre center shop store hospital restaurant cafe hotel studio services service "
              "ltd pvt private limited inc gmbh co company dental dentist dentistry care salon school office".split())


def names_it(text: str, name: str) -> bool:
    """The page is about this business: its name, or most of the words that set it apart, are there."""
    page, name = _plain(text), _plain(name)
    if not name:
        return False
    if f" {name} " in f" {page} ":
        return True
    words = [w for w in name.split() if w not in _COMMON and len(w) > 1]
    have = set(page.split())
    return bool(words) and sum(w in have for w in words) / len(words) >= 0.75


def is_there(text: str, place: Place, city: str) -> bool:
    """The page names the place too: the city you asked for, or the street or postcode of the entry."""
    page = f" {_plain(text)} "
    town = _plain(city.partition(",")[0])
    if town and f" {town} " in page:
        return True
    parts = [_plain(x) for x in place.address.split(",")]
    return any(f" {x} " in page for x in parts if len(x) >= 5 and any(c.isdigit() for c in x))


def check_site(web: Web, place: Place, stop: Callable[[], bool] = lambda: False, city: str = "") -> None:
    """Read the business's own website and keep what it says about itself."""
    if not place.website:
        place.checked = NO_SITE
        return
    origin: dict[str, str] = {}

    def found(page: str, phones: list[str], emails: list[str]) -> None:
        for c in phones:
            origin.setdefault(digits(c), page)
        for c in emails:
            origin.setdefault(c.casefold(), page)

    def signs() -> tuple[bool, bool, bool]:
        return (names_it(text, place.name), bool({digits(p) for p in place.phones} & {digits(p) for p in phones}), is_there(text, place, city))

    def sure() -> bool:
        name, phone, there = signs()
        return name and (phone or there)
    try:
        at, html = web.page(place.website, stop)
        text, phones, emails, links = read(html)
        found(at, phones, emails)
        host = urlsplit(at).hostname or ""
        more = []
        for href, words in links:
            to = urljoin(at, href).partition("#")[0]
            if _CONTACT.search(f"{urlsplit(to).path} {words}") and urlsplit(to).hostname == host and to not in (at, *more) \
                    and to.startswith(("http://", "https://")):
                more.append(to)
        for to in more[:PAGES - 1]:
            if (phones and emails and sure()) or stop():
                break
            try:
                page, html = web.page(to, stop)
                t, p, e, _ = read(html)
            except Refused:
                continue
            text += " " + t
            found(page, p, e)
            _merge(phones, p, digits)
            _merge(emails, e, str.casefold)
    except Refused as e:
        place.checked = f"Website not read: {e}"
        return
    name, phone, there = signs()
    if not (name and (phone or there)):
        place.checked = ONLY_NAME if name else ONLY_PHONE if phone else OTHER_NAME     # its contacts may be somebody else's
        return
    place.checked = CONFIRMED
    if phones or emails:
        kept, before = place.phones, place.contacts
        mine = [*kept, *place.emails]
        place.phones = []
        _merge(place.phones, [*phones[:3], *kept], digits)
        _merge(emails, place.emails, str.casefold)
        place.emails = emails
        place.origin = {(digits(c) if "@" not in c else c.casefold()): before for c in mine} | origin
        place.contacts = at
    place.website = at


# ------------------------------------------------------------------------------ the map

class Busy(ToolError):
    """The map service can't answer at this moment; asking again may help."""


def _wait(seconds: float, stop: Callable[[], bool]) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not stop():
        time.sleep(0.1)


def _json(web: Web, method: str, url: str, **kw: Any) -> Any:
    import httpx
    try:
        r = web.client.request(method, url, **{"timeout": 60, **kw})
    except httpx.HTTPError as e:
        raise Busy(f"the map service didn't answer ({type(e).__name__})") from None
    if r.status_code != 200:
        raise (Busy if r.status_code >= 429 else ToolError)(f"the map service answered {r.status_code}")
    try:
        return r.json()
    except ValueError:
        raise ToolError("the map service sent something unreadable") from None


def city_box(web: Web, city: str, stop: Callable[[], bool] = lambda: False) -> tuple[float, float, float, float, str]:
    found = None
    for n, wait in enumerate(CITY_WAITS_S, 1):
        _wait(wait, stop)
        if stop():
            raise ToolError("stopped; no file was made")
        try:
            found = _json(web, "GET", CITY_URL, params={"q": city, "format": "jsonv2", "limit": 5})
            break
        except Busy:
            if n == len(CITY_WAITS_S):
                raise
    for hit in found if isinstance(found, list) else []:
        try:
            south, north, west, east = (float(x) for x in hit["boundingbox"])
        except (KeyError, TypeError, ValueError):
            continue
        if hit.get("category") in ("place", "boundary") and 0 < north - south <= MAX_DEGREES and 0 < east - west <= MAX_DEGREES:
            return south, west, north, east, str(hit.get("display_name") or city)
    raise ToolError(f"no town or district called {city!r} was found on the map; add its region or country, or name a smaller area")


def find(web: Web, kinds: list[str], box: tuple[float, float, float, float], stop: Callable[[], bool]) -> list[Place]:
    area = ",".join(f"{x:.6f}" for x in box)
    parts = "".join('nwr["{}"="{}"]({});'.format(*k.split("="), area) for k in kinds)
    query = f"[out:json][timeout:50];({parts});out center tags {MAX_FOUND};"
    last: ToolError | None = None
    for wait in MAP_WAITS_S:
        _wait(wait, stop)
        for url in MAP_URLS:
            if stop():
                raise ToolError("stopped; no file was made")
            try:
                got = _json(web, "POST", url, data={"data": query})
                if isinstance(got, dict) and isinstance(got.get("elements"), list) and "error" not in str(got.get("remark", "")).lower():
                    return [p for e in got["elements"] if (p := _place(e)) is not None]
                last = ToolError("the map service couldn't finish the search")
            except ToolError as e:
                last = e
    raise ToolError(f"{last}. The free map servers are busy; try again in a few minutes. No file was made")


def _clean(text: Any, limit: int = 200) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())[:limit]


def _site(raw: Any) -> str:
    url = _clean(raw, 400).partition(";")[0].strip()
    if url and "://" not in url:
        url = "https://" + url
    return url if url.startswith(("http://", "https://")) and " " not in url else ""


def _place(e: Any) -> Place | None:
    tags = e.get("tags") if isinstance(e, dict) else None
    if not isinstance(tags, dict):
        return None
    name = _clean(tags.get("name") or tags.get("name:en"))
    if not name or any(k.startswith(("disused:", "abandoned:")) for k in tags):
        return None
    street = " ".join(filter(None, (_clean(tags.get("addr:housenumber")), _clean(tags.get("addr:street") or tags.get("addr:place")))))
    address = _clean(tags.get("addr:full")) or ", ".join(filter(None, (
        street, _clean(tags.get("addr:suburb")), _clean(tags.get("addr:city")), _clean(tags.get("addr:postcode")))))
    phones: list[str] = []
    _merge(phones, (_phone(p) for k in ("contact:phone", "phone", "contact:mobile", "mobile")
                    for p in re.split(r"[;,]| / ", _clean(tags.get(k)))), digits)
    where = e.get("center") if isinstance(e.get("center"), dict) else e
    link = f"https://www.openstreetmap.org/{e['type']}/{e['id']}" if e.get("type") in ("node", "way", "relation") \
        and isinstance(e.get("id"), int) else "OpenStreetMap"
    mail = _clean(tags.get("contact:email") or tags.get("email"))
    return Place(name, address, phones, [mail] if _EMAIL.fullmatch(mail) else [],
                 _site(tags.get("contact:website") or tags.get("website") or tags.get("url")),
                 where.get("lat"), where.get("lon"), link, contacts=link if phones or mail else "")


def _metres(a: Place, b: Place) -> float:
    if None in (a.lat, a.lon, b.lat, b.lon):
        return math.inf
    dy = math.radians(b.lat - a.lat)                                                        # type: ignore[operator]
    dx = math.radians(b.lon - a.lon) * math.cos(math.radians((a.lat + b.lat) / 2))          # type: ignore[operator]
    return 6_371_000 * math.hypot(dx, dy)


def _same(a: Place, b: Place) -> bool:
    """One business entered twice. A chain's branches share a name or a website, but not the place."""
    names = _plain(a.name) == _plain(b.name)
    phones = bool({digits(p) for p in a.phones} & {digits(p) for p in b.phones})
    near = _metres(a, b)
    if math.isinf(near):
        street = bool(a.address) and _plain(a.address) == _plain(b.address)
        return (names and (street or phones or not a.address or not b.address)) or (street and phones)
    return near < 150 and (names or phones or bool(a.website and a.website.rstrip("/") == b.website.rstrip("/")))


def join(places: Iterable[Place]) -> tuple[list[Place], int]:
    """Without doubles, and how many there were. The first keeps its place and gets what only the other knew."""
    out: list[Place] = []
    by: dict[tuple[str, str], set[int]] = {}     # two that are the same share a name, a number or a website: only those are compared
    twice = 0

    def signs(p: Place) -> list[tuple[str, str]]:
        return [("name", _plain(p.name)), *(("phone", digits(x)) for x in p.phones), *([("site", p.website.rstrip("/"))] if p.website else [])]

    def enter(i: int) -> None:
        for k in signs(out[i]):
            by.setdefault(k, set()).add(i)
    for p in places:
        near = sorted({i for k in signs(p) for i in by.get(k, ())})
        at = next((i for i in near if _same(out[i], p)), None)
        if at is None:
            out.append(p)
            enter(len(out) - 1)
            continue
        old = out[at]
        twice += 1
        old.origin = {**{(digits(c) if "@" not in c else c.casefold()): p._from(c) for c in (*p.phones, *p.emails)},
                      **{(digits(c) if "@" not in c else c.casefold()): old._from(c) for c in (*old.phones, *old.emails)}}
        _merge(old.phones, p.phones, digits)
        _merge(old.emails, p.emails, str.casefold)
        old.address, old.website = old.address or p.address, old.website or p.website
        old.contacts = old.contacts or p.contacts
        if p.checked == CONFIRMED and old.checked != CONFIRMED:
            old.checked, old.website, old.contacts = p.checked, p.website, p.contacts
        enter(at)
    return out, twice


# ------------------------------------------------------------------------------ the workbook

def workbook(path: Path, places: list[Place], notes: list[str]) -> str:
    from . import documents
    xl = documents._need("openpyxl")
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    book = xl.Workbook()
    sheet = book.active
    sheet.title = "Businesses"
    rows = [COLUMNS, *(p.row() for p in places)]
    for i, row in enumerate(rows, 1):
        for j, value in enumerate(row, 1):
            cell = sheet.cell(i, j, value or None)
            if value:
                cell.data_type = "s"             # a name that starts with "=" is a name, not a formula
            cell.font = Font(bold=i == 1)
            cell.alignment = Alignment(vertical="top", wrap_text=j in (1, 2))
    for j, width in enumerate((38, 48, 32, 32, 38, 30, 38, 44), 1):
        sheet.column_dimensions[get_column_letter(j)].width = width
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = sheet.dimensions
    info = book.create_sheet("About this list")
    info.column_dimensions["A"].width = 110
    for i, note in enumerate(notes, 1):
        cell = info.cell(i, 1, note)
        cell.data_type = "s"
        cell.alignment = Alignment(wrap_text=True)
    book.save(path)
    book.close()
    again = xl.load_workbook(path, read_only=True)
    try:
        if [tuple(c.value or "" for c in r) for r in again["Businesses"].iter_rows()] != rows:
            raise ToolError("the workbook didn't read back as written")
    finally:
        again.close()
    return f"{len(places)} rows"


# ------------------------------------------------------------------------------ the tool

def _args(args: dict[str, Any]) -> tuple[list[str], str, int]:
    kinds = [k.strip().lower() for k in re.split(r"[,;|]", str(args.get("kinds") or "")) if k.strip()]
    if not kinds or len(kinds) > 4 or not all(KIND.fullmatch(k) for k in kinds):
        raise ToolError("kinds: one to four OpenStreetMap tags, like amenity=dentist,healthcare=dentist. Keys: " + ", ".join(KEYS))
    city = _clean(args.get("city"), 100)
    if len(city) < 2:
        raise ToolError("which city? Add the country if the name is common")
    try:
        count = int(args.get("count") or 50)
    except (TypeError, ValueError):
        raise ToolError("count must be a number") from None
    if not 1 <= count <= MAX_ROWS:
        raise ToolError(f"count: 1 to {MAX_ROWS}")
    return kinds, city, count


def _found_elsewhere(raw: Any) -> list[Place]:
    """Rows the planner read on pages, each with the page it read them on."""
    out = []
    for r in raw if isinstance(raw, list) else []:
        source = _site(r.get("source")) if isinstance(r, dict) else ""
        name = _clean(r.get("name")) if isinstance(r, dict) else ""
        if not name or not source:
            raise ToolError("add: every row needs a name and source, the address of the page you read it on")
        phone, mail = _phone(_clean(r.get("phone"))), _clean(r.get("email"))
        out.append(Place(name, _clean(r.get("address")), [phone] if phone else [], [mail] if _EMAIL.fullmatch(mail) else [],
                         _site(r.get("website")), source=source, contacts=source if phone or mail else ""))
    return out[:MAX_ROWS]


def _sites(count: int) -> int:
    """How many websites may be read for a list of this length. The question you answer says this number."""
    return count * SITES_PER_ROW


def _rank(p: Place) -> tuple[int, int, int]:
    return (p.checked != CONFIRMED, not p.phones, not p.address)


class Lists:
    """The tool, with the folders of `files` to write in."""

    def __init__(self, files: Any, web: Callable[[], Web] = Web) -> None:
        self.files, self.web = files, web
        # How many websites are read at once. Asked again before each one, so a computer that gets busy meanwhile reads fewer.
        self.workers: Callable[[], int] = lambda: min(SITES_AT_ONCE, max(2, os.cpu_count() or 2))

    def _to(self, args: dict[str, Any]) -> Path:
        p = self.files._where(args.get("path"), must_exist=False)
        if p.suffix.lower() != ".xlsx":
            raise ToolError("path must end in .xlsx")
        if p.exists():
            raise ToolError(f"{self.files.show(p)} already exists; pick another name")
        return p

    def check(self, args: dict[str, Any]) -> Ask | None:
        try:
            kinds, city, count = _args(args)
            to = self._to(args)
        except ToolError:
            return None              # run() says what is wrong, and does nothing
        what = ", ".join(sorted({k.partition("=")[2].replace("_", " ") for k in kinds}))
        return Ask("other", f"Look up {what} in {city} on OpenStreetMap, read up to {_sites(count)} of their own websites, and make {self.files.show(to)}?")

    def run(self, args: dict[str, Any], cancel: threading.Event | None = None) -> str:
        kinds, city, count = _args(args)
        to = self._to(args)
        more = _found_elsewhere(args.get("add"))
        web, end = self.web(), time.monotonic() + ALL_SITES_S

        def stop() -> bool:
            return cancel is not None and cancel.is_set()

        try:
            box = city_box(web, city, stop)
            found = find(web, kinds, box[:4], stop)
            places, twice = join([*found, *more])
            # Those that can be checked come first; the rest fills the list up.
            places.sort(key=lambda p: (not p.website, not p.phones, not p.address))
            looked = places[: _sites(count)]

            def one(p: Place) -> None:
                if stop() or time.monotonic() > end:
                    p.checked = p.checked or NO_TIME
                else:
                    check_site(web, p, lambda: stop() or time.monotonic() > end, city)

            self._side_by_side(one, looked, lambda: stop() or time.monotonic() > end)
            if stop():
                raise ToolError("stopped; no file was made")
            looked, again = join(looked)         # two entries may lead to one website
            twice += again
            rows = sorted(looked, key=_rank)[:count]
        finally:
            web.close()
        if not rows:
            raise ToolError(f"the map has no such businesses with a name in {box[4]}. Other tags may fit better; no file was made")
        checked = sum(p.checked == CONFIRMED for p in rows)
        phones, mails = sum(bool(p.phones) for p in rows), sum(bool(p.emails) for p in rows)
        short = count - len(rows)
        notes = [f"{len(rows)} of {count} businesses" + (f": {short} fewer than you asked for, because no more were found" if short else ""),
                 f"Place: {box[4]}. Map tags: {', '.join(kinds)}. Made on {time.strftime('%Y-%m-%d')}",
                 f"{checked} confirmed on their own website, {len(rows) - checked} not. {phones} have a phone number, {mails} an e-mail address",
                 f"{twice} double entries were joined",
                 "“Confirmed” means that the website names the business and its place or its phone number. It doesn't mean that it is open or good. "
                 "“Tentative” means that only one of these fits: it may be another business, so nothing was taken from that website.",
                 "Empty fields were not found. Nothing was guessed. Contacts are the ones the business publishes itself, or those in the map",
                 CREDIT]
        from . import documents
        to.parent.mkdir(parents=True, exist_ok=True)
        wanted = to
        while True:                              # what was looked up is never lost, and no file that came there meanwhile is written over
            try:
                documents.save(lambda tmp: workbook(tmp, rows, notes), to, lambda x: None, lambda tmp: "", new=True)
                break
            except FileExistsError:
                to = free_name(wanted)
        other = f" ({wanted.name} was made by another program meanwhile and was left alone)" if to != wanted else ""
        return (f"Made {to}{other}. " + ". ".join(notes[:1] + notes[2:4]) + ". Not confirmed: " +
                (", ".join(f"{p.name} ({p.checked})" for p in rows if p.checked != CONFIRMED)[:900] or "none") +
                (". To fill the gap, find others on web pages and run this again with a new path and "
                 "add: [{name, address, phone, website, source: the page}]" if short else ""))

    def _side_by_side(self, work: Callable[[Place], None], items: Sequence[Place], stop: Callable[[], bool]) -> None:
        """Each item once, with as many at work as the computer should do now."""
        turn, busy = threading.Condition(), 0

        def one(p: Place) -> None:
            nonlocal busy
            with turn:
                while busy and busy >= self._room() and not stop():
                    turn.wait(1)
                busy += 1
            try:
                work(p)
            finally:
                with turn:
                    busy -= 1
                    turn.notify_all()

        with ThreadPoolExecutor(min(SITES_AT_ONCE, max(1, len(items))), thread_name_prefix="jester-places") as pool:
            list(pool.map(one, items))

    def _room(self) -> int:
        return max(1, min(SITES_AT_ONCE, int(self.workers())))

    def tools(self) -> list[Tool]:
        if not self.files.roots:
            return []
        return [Tool("places.list", "Make an Excel list of businesses in a city: finds them, checks each on its own website, adds phone, e-mail "
                     "and sources. kinds: OSM tags, amenity=dentist",
                     {"type": "object", "required": ["kinds", "city", "path"], "additionalProperties": False,
                      "properties": {"kinds": {"type": "string"}, "city": {"type": "string"}, "count": {"type": "integer"},
                                     "path": {"type": "string"}, "add": {"type": "array"}}},
                     self.run, self.check, writes=True)]
