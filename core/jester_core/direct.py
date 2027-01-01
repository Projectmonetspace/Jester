"""Work that needs no model: a sum, a sum shown in a calculator program, a web address, one file operation.

Shared rules: spec/direct.json, fixtures/direct.json. Only a whole request that is exactly one of these. Everything it does still goes
through the safety gate, your approval where one is due, and Stop; loop.Agent runs it."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction
from functools import lru_cache
from typing import Any, NamedTuple

from . import apps, search, spec
from .datatypes import Element, Observation

_S = spec.load_json("direct.json")
DISPLAY_WAIT_S, DISPLAY_START_S = float(_S["display_wait_s"]), float(_S["display_start_s"])
_FILES = frozenset(spec.risk_rules()["injection"]["file_endings"])


class Direct(NamedTuple):
    kind: str                       # sum | calculator | go_to | files | app | window | control
    sum: str = ""                   # "847*36"
    said: str = ""                  # "847 × 36", for people
    value: Fraction | None = None
    app: str = ""                   # the program it happens in; "" if none was named
    url: str = ""
    tool: str = ""                  # files.write …
    args: dict[str, Any] = {}       # noqa: RUF012 - never changed
    steps: tuple[dict[str, Any], ...] = ()      # kind control: what to do with `app` in front
    folder: str = ""                # files: must be there already; a wrong name must not make a new one


# ------------------------------------------------------------------------------------------------ sums

_OPERATORS = [(re.compile(p, re.I), to) for p, to in _S["operators"]]
_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{2,3})*,\d{3}(?![\d,])")
_SPOKEN = [(re.compile(p, re.I), sign, swap) for p, sign, swap in _S["spoken"]]
_BEFORE = [re.compile(p, re.I) for p in _S["sum_before"]]
_AFTER = [re.compile("(?:" + p + ")$", re.I) for p in _S["sum_after"]]
_CALCULATORS = frozenset(_S["calculators"])
_TOKEN = re.compile(r"\d+(?:\.\d+)?|\.\d+|[-+*/^()%]")
_SHOWN = {"*": " × ", "/": " ÷ ", "+": " + ", "-": " − ", "^": "^"}


def _plain(text: str) -> str:
    """One kind of digit and of space; what a program or a speech service wrote differently is the same sum."""
    out = "".join(str(unicodedata.digit(c)) if c.isdigit() and unicodedata.digit(c, None) is not None and not c.isascii()
                  and unicodedata.category(c) == "Nd" else c for c in unicodedata.normalize("NFC", text))
    return " ".join(out.split())


def expression(text: str) -> str:
    """The sum these words are, as plain signs ("847 times 36" is 847*36). "" when they aren't one, or aren't clear."""
    s = _GROUPED.sub(lambda m: m[0].replace(",", ""), _plain(text)).strip(" =?\"'“”‘’`")
    if len(s) > _S["longest_sum"]:
        return ""
    for pattern, sign, swap in _SPOKEN:
        if m := pattern.fullmatch(s):
            s = f"{m[2]}{sign}{m[1]}" if swap else f"{m[1]}{sign}{m[2]}"
    for pattern, to in _OPERATORS:
        s = pattern.sub(to, s)
    s = s.replace(" ", "") if re.fullmatch(r"[-+*/^()%. \d]+", s) and not re.search(r"[\d.)%] +[\d.(]", s) else ""
    return s if s and re.search(r"[\d)%][-+*/^]", s) and value(s) is not None else ""


def value(sum_: str) -> Fraction | None:
    """Exactly, by the usual order. None: not a sum, a division by zero, or far too big."""
    tokens = _TOKEN.findall(sum_)
    if "".join(tokens) != sum_ or any(len(t) > _S["most_digits"] for t in tokens):
        return None
    at = 0

    def peek() -> str:
        return tokens[at] if at < len(tokens) else ""

    def take() -> str:
        nonlocal at
        at += 1
        return tokens[at - 1]

    def one() -> Fraction:
        if peek() == "-":
            take()
            return -power()
        if peek() == "(":
            take()
            got = total()
            if peek() != ")":
                raise ValueError
            take()
        elif peek() and (peek()[0].isdigit() or peek()[0] == "."):
            got = Fraction(take())
        else:
            raise ValueError
        while peek() == "%":
            take()
            got /= 100
        return got

    def power() -> Fraction:
        base = one()
        if peek() != "^":
            return base
        take()
        exp = power()
        if exp.denominator != 1 or abs(exp) > _S["most_power"] or not base and exp < 0:
            raise ValueError
        return base ** int(exp)

    def product() -> Fraction:
        got = power()
        while peek() in ("*", "/"):
            op, other = take(), power()
            if op == "/" and not other:
                raise ValueError
            got = got * other if op == "*" else got / other
        return got

    def total() -> Fraction:
        got = product()
        while peek() in ("+", "-"):
            op, other = take(), product()
            got = got + other if op == "+" else got - other
        return got

    try:
        got = total()
    except (ValueError, RecursionError):
        return None
    return got if at == len(tokens) and len(str(abs(got.numerator))) + len(str(got.denominator)) <= 400 else None


def _places(v: Fraction) -> tuple[str, bool]:
    """(the number, is that all of it?), with at most 12 places behind the point."""
    with localcontext() as c:
        c.prec = 460
        d = Decimal(v.numerator) / Decimal(v.denominator)
        r = d.quantize(Decimal(1).scaleb(-12), ROUND_HALF_EVEN)
        if not r and d:                                 # a very small one
            c.prec = 12
            return f"{+d}", False
    text = f"{r:,f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text), Fraction(r) == v


def number(v: Fraction) -> str:
    return _places(v)[0]


def readable(sum_: str) -> str:
    """"847*36" the way people write it. A minus in front of a number stays with it."""
    out, before = "", ""
    for t in _TOKEN.findall(sum_):
        sign = t == "-" and (not before or before in "+-*/^(")
        out += "−" if sign else _SHOWN.get(t, t)
        before = t
    return out


def answer(d: Direct) -> str:
    assert d.value is not None
    text, whole = _places(d.value)
    return f"{d.said} {'=' if whole else '≈'} {text}"


def keys(sum_: str) -> str:
    """What to type into a calculator, or "" when one could understand it differently: a simple one takes the steps in the order they
    come (2 + 3 × 4 is 20 there), and has no brackets, powers or percent of its own."""
    tokens = _TOKEN.findall(sum_)
    if len(tokens) % 2 == 0 or any(t in "^()%" for t in tokens) or any((t in "+-*/") != bool(i % 2) for i, t in enumerate(tokens)):
        return ""
    got = Fraction(tokens[0])
    for op, t in zip(tokens[1::2], tokens[2::2], strict=True):
        n = Fraction(t)
        if op == "/" and not n:
            return ""
        got = got + n if op == "+" else got - n if op == "-" else got * n if op == "*" else got / n
    return sum_ if got == value(sum_) else ""


_NUMBER = re.compile(r"[-−]?\d[\d.,'’\u00a0\u202f\u2009 ]*")


def shows(text: str, v: Fraction) -> bool:
    """Is this number in what a display says ("Display is 30,492")? Whatever signs it uses for thousands and the point."""
    for m in _NUMBER.finditer(_plain(text)):
        s = re.sub(r"['’\s]", "", m[0]).replace("−", "-").rstrip(".,")
        for point, group in ((".", ","), (",", ".")):
            n = s.replace(group, "")
            if group in s and not re.fullmatch(rf"-?\d{{1,3}}(?:{re.escape(group)}\d{{2,3}})*(?:{re.escape(point)}\d+)?", s):
                continue
            n = n.replace(point, ".")
            if n.count(".") > 1:
                continue
            got = Fraction(n)
            places = len(n.partition(".")[2])
            # A display has room for so many digits: what it shows must be right to its last one, and not just a few.
            if got == v or (places and len(n.replace("-", "").replace(".", "").lstrip("0")) >= 8 and abs(got - v) <= Fraction(1, 10 ** places)):
                return True
    return False


def sum_of(text: str, app: str = "") -> Direct | None:
    """For a sum that came by itself, not in a sentence (an external agent's)."""
    s = expression(text)
    return Direct("calculator" if app else "sum", s, readable(s), value(s), app) if s else None


# ------------------------------------------------------------------------------------------------ what you said

@lru_cache(maxsize=64)
def _patterns(key: str) -> tuple[re.Pattern[str], ...]:
    out = []
    for p in _S[key]:
        for part in ("sum", "calc", "url", "app", "name", "folder", "text"):
            p = p.replace("{" + part + "}", _S[part])
        out.append(re.compile(_S["polite"] + "(?:" + p + ")" + _S["thanks"], re.I))
    return tuple(out)


def _groups(key: str, text: str) -> list[str | None] | None:
    return next((list(m.groups()) for p in _patterns(key) if (m := p.fullmatch(text))), None)


def _pick(groups: Sequence[str | None]) -> str:
    return next((g.strip() for g in groups if g), "")


def address(text: str) -> bool:
    """A web address, not the name of a file ("notes.txt")."""
    if re.match(r"https?://", text, re.I):
        return True
    host = re.split(r"[/?#:]", text, maxsplit=1)[0]
    return host == text and text.rsplit(".", 1)[-1].lower() not in _FILES or host != text and "." in host


def match(command: str, opened: str = "") -> Direct | None:
    """opened: the program that was just opened for the first part of what you said."""
    c = " ".join(unicodedata.normalize("NFC", command).split()).rstrip(" .!?।")
    if not c or len(c) > 2200:
        return None
    return _sum(_plain(c), opened) or _go_to(c) or (None if re.search(r"[\r\n\t]|  ", command.strip()) else _file(c))


def _bare(c: str) -> str:
    """Without what asks for nothing more than happens anyway: "Use Jester to …", "… and tell me the result"."""
    for _ in range(6):
        was = c
        for p in _BEFORE:
            c = c[m.end():] if (m := p.match(c)) else c
        for p in _AFTER:
            c = c[:m.start()].rstrip(" .,;:!?।") if (m := p.search(c)) else c
        if c == was:
            break
    return c


def _sum(c: str, opened: str) -> Direct | None:
    if not any(ch.isdigit() for ch in c):
        return None
    c = _bare(c)
    for key, app_at, sum_at in (("sum_in_app", 0, 1), ("sum_then_app", 1, 0)):
        if (g := _groups(key, c)) and (d := sum_of(str(g[sum_at]), "Calculator")) and g[app_at]:
            return d
    inside = "Calculator" if opened and is_calculator(opened) else ""
    if (g := _groups("ask_sum", c)) and (d := sum_of(str(g[0]), inside)):
        return d
    if (g := _groups("ask_sum_plainly", c)) and not re.fullmatch(_S["no_sum_plainly"], str(g[0]).strip()):   # 9/11, 24/7, 2020-21
        return sum_of(str(g[0]), inside)
    return None


def is_calculator(app: str) -> bool:
    """The name of a calculator program, not of something about one ("calculator.py - Notepad")."""
    w = apps.words(app)
    return bool(w) and (app.strip().lower() in _CALCULATORS or any(x in _CALCULATORS and x != "calc" for x in w)
                       and all(x in _CALCULATORS or x in _S["calculator_words"] for x in w))


def calculator_in_front(o: Observation) -> bool:
    """Is it a calculator that gets the keys? By the program's own name. By the window's title only where the program's says nothing
    (Windows puts its own frame around the Calculator), and then only when the title is nothing but that name."""
    return is_calculator(o.app or "") or (o.app or "").lower() in ("", "applicationframehost") and " ".join(
        (o.window_title or "").lower().split()) in _CALCULATORS


def has_display(o: Observation) -> bool:
    """A calculator whose display is known by name: nothing is typed before it is there, and only it is believed."""
    return (o.app or "").lower() in _S["display_programs"]


def display(o: Observation) -> str | None:
    """What the calculator's own display says now. Never its history, its memory or the line above. None: it isn't there (yet)."""
    ids = _S["displays"].get((o.app or "").lower(), _S["displays"][""])
    found = next((e for e in o.elements if e.native_id in ids), None)
    return None if found is None else found.value.strip() or found.name


def clear_key(o: Observation) -> Element | None:
    """The calculator's own C key."""
    return next((e for e in o.elements if e.native_id in _S["clear_keys"]), None)


def number_keys(o: Observation, press: str) -> list[Element] | None:
    """The calculator's own keys for this sum and "=", one after the other. None: one of them isn't there."""
    have = {e.native_id: e for e in o.elements if e.native_id}
    found = [have.get(_S["number_keys"].get(k, "")) for k in press + "="]
    return None if None in found else found  # type: ignore[return-value]


def is_front(o: Observation, app: str) -> bool:
    """Is this the program? By its own name, or by what it writes behind the last dash of its title. A web page writes its title
    itself, so a browser's never counts."""
    want = set(apps.bare(app))
    last = re.split(r"\s[-–—]\s", o.window_title or "")[-1]
    return bool(want) and any(want <= set(apps.words(n)) for n in (o.app or "", "" if search.is_browser(o.app or "") else last)) or (
        want <= {"browser", "web"} and bool(want) and search.is_browser(o.app or ""))


def _go_to(c: str) -> Direct | None:
    url = app = ""
    if g := _groups("go_to", c):
        url, app = str(g[0]), str(g[1]) if len(g) > 1 else ""
    elif g := _groups("app_go_to", c):
        app, url = str(g[0]), str(g[1])
    if not url or not address(url):
        return None
    return Direct("go_to", url=url, app="" if app.lower() == "browser" else app)


def _file(c: str) -> Direct | None:
    def at(folder: str, name: str) -> str:
        return f"{folder.rstrip('/')}/{name}" if folder else name

    def files(tool: str, folder: str, **args: Any) -> Direct:
        return Direct("files", tool=f"files.{tool}", args=args, folder=folder)

    def document(name: str) -> bool:
        return name.rsplit(".", 1)[-1].lower() in _S["documents"]

    if g := _groups("write", c):
        # with a folder: name ×4, folder ×3, text ×4; without: name ×4, text ×4. The groups of the pattern that fits say which.
        name, rest = _pick(g[:4]), g[4:]
        folder, rest = (_pick(rest[:3]), rest[3:]) if len(rest) == 7 else ("", rest)
        text, free = _pick(rest), bool(rest[3])
        if document(name) or not text or free and re.search(_S["text_goes_on"], text, re.I):
            return None
        return files("write", folder, path=at(folder, name), text=text)
    if g := _groups("write_empty", c):
        name, folder = _pick(g[:4]), _pick(g[4:7])
        return None if document(name) else files("write", folder, path=at(folder, name), text="")
    if g := _groups("rename", c):
        name, folder, new = _pick(g[:4]), _pick(g[4:7]), _pick(g[7:11])
        return files("move", folder, **{"from": at(folder, name), "to": at(folder, new)})
    if g := _groups("move", c):
        name, folder, to = _pick(g[1:5]), _pick(g[5:8]), _pick(g[8:11])
        return files("move", to, **{"from": at(folder, name), "to": at(to, name), **({"copy": True} if str(g[0]).lower() == "copy" else {})})
    if g := _groups("delete", c):
        return files("delete", _pick(g[4:7]), path=at(_pick(g[4:7]), _pick(g[:4])))
    if g := _groups("open_file", c):
        sentence = bool(g[3]) and ", " in str(g[3])             # "Calculator, work it out and save it in notes.txt" is no file's name
        return files("open", _pick(g[4:7]), path=at(_pick(g[4:7]), _pick(g[:4]))) if not sentence and not address(_pick(g[:4])) else None
    if g := _groups("list", c):
        return files("list", _pick(g[:3]), path=_pick(g[:3]))
    return None


def reason(d: Direct) -> str:
    """What the pill shows while it happens."""
    if d.kind == "sum":
        return "Calculating"
    if d.kind == "calculator":
        return f"Calculating {d.said}"[:60]
    if d.kind == "go_to":
        return f"Opening {d.url.split('//')[-1]}"[:60]
    return {"files.write": "Writing a file", "files.move": "Moving a file", "files.delete": "Deleting a file", "files.open": "Opening a file",
            "files.list": "Reading a folder", "files.read": "Reading a file", "files.find": "Looking for a file"}.get(d.tool, "Working")
