"""Changing one entry in another program's configuration, and nothing else in it.

Comments, order, spacing, line ends, trailing commas and everything you wrote stay as they are. Every change is made in three steps: read and plan
(nothing is written, you see what would change), check (the new text is read again, and all of it but Jester's entry must say what it said before),
write (only if the file is still the one that was read; a copy of it is kept; the new one takes its place in one step).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import stat
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .agent_home import folder

KEEP = 5                    # copies of each program's configuration
LARGEST = 32_000_000        # Claude Code keeps its whole history of projects in there


class Trouble(Exception):
    """Why nothing was changed, in words for you. kind: broken, locked, readonly, changed, unclear, missing."""

    def __init__(self, kind: str, why: str) -> None:
        super().__init__(why)
        self.kind = kind


# ------------------------------------------------------------------------------------------ JSON, JSON with comments, JSON5

@dataclass
class Member:
    key: str
    at: int                 # where the name begins
    value: Node
    comma: int = -1         # where the comma after it is, if there is one


@dataclass
class Node:
    at: int
    end: int
    data: Any = None
    members: list[Member] | None = None     # of an object

    def get(self, key: str) -> Member | None:
        """The one that counts: programs take the last of several."""
        return next((m for m in reversed(self.members or []) if m.key == key), None)


_WORD = re.compile(r"[A-Za-z_$\u0080-\uffff][\w$\u0080-\uffff]*")
_NUMBER = re.compile(r"[+-]?(?:0[xX][0-9a-fA-F]+|Infinity|NaN|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "0": "\0"}


class _Reader:
    """All three at once: what one of them allows is never refused. A program that is stricter says so itself."""

    def __init__(self, text: str) -> None:
        self.text, self.i = text, 0

    def fail(self, what: str) -> Trouble:
        line = self.text.count("\n", 0, self.i) + 1
        return Trouble("broken", f"line {line}: {what}")

    def space(self) -> None:
        t = self.text
        while self.i < len(t):
            if t[self.i] in " \t\r\n\ufeff\u00a0\v\f\u2028\u2029":
                self.i += 1
            elif t.startswith("//", self.i):
                end = t.find("\n", self.i)
                self.i = len(t) if end < 0 else end
            elif t.startswith("/*", self.i):
                end = t.find("*/", self.i + 2)
                if end < 0:
                    raise self.fail("a comment has no end")
                self.i = end + 2
            else:
                return

    def string(self) -> str:
        t, quote, out = self.text, self.text[self.i], []
        self.i += 1
        while self.i < len(t):
            c = t[self.i]
            self.i += 1
            if c == quote:
                return "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
            if c == "\n":
                break
            if c != "\\":
                out.append(c)
                continue
            c = t[self.i:self.i + 1]
            self.i += 1
            if c in ("u", "x"):
                n = 4 if c == "u" else 2
                code = t[self.i:self.i + n]
                if not re.fullmatch(rf"[0-9a-fA-F]{{{n}}}", code):
                    break
                out.append(chr(int(code, 16)))
                self.i += n
            elif c == "\r" and t[self.i:self.i + 1] == "\n":
                self.i += 1
            elif c not in ("\n", "\r"):
                out.append(_ESCAPES.get(c, c))
        raise self.fail("a text has no end")

    def value(self, depth: int = 0) -> Node:
        self.space()
        t, at = self.text, self.i
        if depth > 200:
            raise self.fail("too deep")
        c = t[at:at + 1]
        if c == "{":
            self.i += 1
            members: list[Member] = []
            while True:
                self.space()
                c = t[self.i:self.i + 1]
                if c == "}":
                    self.i += 1
                    return Node(at, self.i, {m.key: m.value.data for m in members}, members)
                if members and members[-1].comma < 0:
                    raise self.fail("a comma is missing")
                start = self.i
                if c in ('"', "'") and c:
                    key = self.string()
                elif word := _WORD.match(t, self.i):
                    key, self.i = word.group(), word.end()
                else:
                    raise self.fail("a name is missing")
                self.space()
                if t[self.i:self.i + 1] != ":":
                    raise self.fail("a colon is missing")
                self.i += 1
                m = Member(key, start, self.value(depth + 1))
                self.space()
                if t[self.i:self.i + 1] == ",":
                    m.comma = self.i
                    self.i += 1
                members.append(m)
        if c == "[":
            self.i += 1
            items: list[Any] = []
            comma = True
            while True:
                self.space()
                if t[self.i:self.i + 1] == "]":
                    self.i += 1
                    return Node(at, self.i, items)
                if not comma:
                    raise self.fail("a comma is missing")
                items.append(self.value(depth + 1).data)
                self.space()
                comma = t[self.i:self.i + 1] == ","
                self.i += comma
        if c in ('"', "'") and c:
            said = self.string()
            return Node(at, self.i, said)
        if number := _NUMBER.match(t, at):
            self.i = number.end()
            return Node(at, self.i, _number(number.group()))
        if (word := _WORD.match(t, at)) and word.group() in ("true", "false", "null"):
            self.i = word.end()
            return Node(at, self.i, {"true": True, "false": False, "null": None}[word.group()])
        raise self.fail("the file ends too early" if at >= len(t) else f"“{t[at]}” doesn't belong here")


def _number(s: str) -> Any:
    bare = s.lstrip("+-")
    sign = -1 if s.startswith("-") else 1
    if bare in ("Infinity", "NaN"):
        return s                                # only compared with itself
    if bare[:2] in ("0x", "0X"):
        return sign * int(bare, 16)
    return sign * (float(bare) if any(c in bare for c in ".eE") else int(bare))


def read_json(text: str) -> Node:
    """The whole document. An empty file counts as an empty object."""
    r = _Reader(text)
    r.space()
    if r.i >= len(text):
        return Node(len(text), len(text), {}, [])
    root = r.value()
    r.space()
    if r.i < len(text):
        raise r.fail("something follows after the end")
    if root.members is None:
        raise Trouble("broken", "it isn't a list of settings")
    return root


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _indent(text: str, at: int) -> str:
    """The spaces the line of this place begins with."""
    line = text.rfind("\n", 0, at) + 1
    return re.match(r"[ \t]*", text[line:]).group()  # type: ignore[union-attr]


def _unit(text: str) -> str:
    """One step to the right, as this file does it."""
    found = re.search(r"^([ \t]+)\S", text, re.M)
    return ("\t" if found.group(1)[0] == "\t" else found.group(1)) if found else "  "


def _render(value: Any, text: str, indent: str) -> str:
    out = json.dumps(value, indent=_unit(text), ensure_ascii=False)
    return out.replace("\n", _eol(text) + indent)


def json_set(text: str, path: tuple[str, ...], value: Any) -> str:
    """The text with this one entry set. Objects on the way to it are made if they are missing."""
    root = read_json(text)
    if not text.strip("\ufeff \t\r\n"):
        for key in reversed(path):
            value = {key: value}
        return text.rstrip() + _render(value, "", "") + "\n"
    node = root
    for n, key in enumerate(path):
        m = node.get(key)
        if m is None:
            for later in reversed(path[n + 1:]):
                value = {later: value}
            return _insert(text, node, key, value)
        if n == len(path) - 1:
            return text[:m.value.at] + _render(value, text, _indent(text, m.at)) + text[m.value.end:]
        if m.value.members is None:
            raise Trouble("unclear", f"“{key}” in it isn't what this program expects there")
        node = m.value
    raise AssertionError


def _insert(text: str, node: Node, key: str, value: Any) -> str:
    eol, name = _eol(text), json.dumps(key, ensure_ascii=False)
    members = node.members or []
    if not members:
        outer = _indent(text, node.at)
        inner = outer + _unit(text)
        rest = text[node.at + 1:node.end - 1]
        made = f"{eol}{inner}{name}: {_render(value, text, inner)}"
        return text[:node.at + 1] + made + (rest if "\n" in rest else eol + outer if not rest.strip() else f" {rest.strip()}{eol}{outer}") + text[node.end - 1:]
    last = members[-1]
    if "\n" not in text[node.at:last.at]:                   # all on one line
        made = f"{name}: {json.dumps(value, ensure_ascii=False)}"
        if last.comma >= 0:
            return text[:last.comma + 1] + " " + made + "," + text[last.comma + 1:]
        return text[:last.value.end] + ", " + made + text[last.value.end:]
    inner = _indent(text, last.at)
    after = last.comma + 1 if last.comma >= 0 else last.value.end
    # A remark behind the last entry belongs to that one: the new entry comes below it.
    line = re.compile(r"(?:[ \t]|/\*(?:(?!\*/)[^\n])*\*/)*(?://[^\r\n]*)?(?=\r?\n)").match(text, after)
    below = line.end() if line else after
    made = f"{eol}{inner}{name}: {_render(value, text, inner)}"
    if last.comma >= 0:
        return text[:below] + made + "," + text[below:]
    return text[:last.value.end] + "," + text[last.value.end:below] + made + text[below:]


def json_drop(text: str, path: tuple[str, ...], which: int = -1) -> str:
    """The text without this entry. which: of several with one name, this one (the last counts for the program)."""
    node = read_json(text)
    for key in path[:-1]:
        m = node.get(key)
        if m is None or m.value.members is None:
            return text
        node = m.value
    members = node.members or []
    same = [i for i, m in enumerate(members) if m.key == path[-1]]
    if not same:
        return text
    i = same[which]
    m = members[i]
    end = m.comma + 1 if m.comma >= 0 else m.value.end
    start = m.at
    line = text.rfind("\n", 0, start) + 1
    if not text[line:start].strip() and re.match(r"[ \t]*\r?\n", text[end:]):       # lines of its own
        start, end = line, text.index("\n", end) + 1
    else:
        end += len(re.match(r"[ \t]*", text[end:]).group())  # type: ignore[union-attr]
    out = text[:start] + text[end:]
    if m.comma < 0 and i and members[i - 1].comma >= 0:     # it was the last: the one before has no comma now
        out = out[:members[i - 1].comma] + out[members[i - 1].comma + 1:]
    return out


# ------------------------------------------------------------------------------------------ TOML

def read_toml(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text.lstrip("\ufeff"))
    except tomllib.TOMLDecodeError as e:
        raise Trouble("broken", str(e)[:200]) from None


_HEAD = re.compile(r"^[ \t]*\[\[?[^\n]*", re.M)


def toml_blocks(text: str, table: str, name: str) -> list[tuple[int, int]]:
    """Where [table.name] and the tables below it stand, as (from, to). Found by their heads alone, so that a file nobody can read for
    having two of them can be put right."""
    own = re.compile(rf"""^[ \t]*\[\s*{table}\s*\.\s*(?:{re.escape(name)}|"{re.escape(name)}"|'{re.escape(name)}')\s*(?:\.[^\]]+)?\]""")
    heads = [m.start() for m in _HEAD.finditer(text)]
    return [(at, next((h for h in heads if h > at), len(text))) for at in heads if own.match(text[at:])]


def toml_set(text: str, table: str, name: str, value: dict[str, Any], drop: tuple[str, ...] = ()) -> str:
    """The entry with these settings. What else you set in it stays, but for the names in drop."""
    import tomlkit
    eol = _eol(text)
    have = read_toml(text).get(table)
    if have is not None and not isinstance(have, dict):
        raise Trouble("unclear", f"“{table}” in it isn't what this program expects there")
    if have is None or name not in have:
        lines = [f"[{table}.{name}]", *(f"{k} = {_toml(v)}" for k, v in value.items())]
        made = eol.join(lines) + eol
        new = text + ("" if not text or text.endswith("\n") else eol) + (eol if text.strip() else "") + made
        try:
            if read_toml(new)[table][name] == value:
                return new
        except (Trouble, KeyError):
            pass                                # the servers are all in one line: { … }
    doc = tomlkit.parse(text)
    servers = doc[table]
    if name not in servers:
        servers[name] = tomlkit.inline_table()
    entry = servers[name]
    for key in drop:
        *way, key = key.split(".")
        at = entry
        for step in way:
            at = at[step] if step in at else {}
        if key in at:
            del at[key]
    for key, v in value.items():
        if key not in entry or entry[key] != v:
            entry[key] = v
    return tomlkit.dumps(doc)


def _toml(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(_toml(x) for x in v) + "]"
    return json.dumps(v, ensure_ascii=False)


def toml_drop(text: str, table: str, name: str) -> str:
    """Without this entry and what belongs to it. Also where it stands twice, which no program reads."""
    out = text
    for at, end in reversed(toml_blocks(text, table, name)):
        block = out[at:end]
        # Remarks and empty lines right above the next head belong to that one.
        tail = re.search(r"(?:^[ \t]*(?:#[^\n]*)?(?:\r?\n|\Z))+\Z", block, re.M)
        keep = block[tail.start():] if tail and end < len(out) else ""
        above = re.search(r"(?:\r?\n)(?:[ \t]*\r?\n)+\Z", out[:at])
        before = out[:at] if not above or keep else out[:above.start()] + _eol(text)
        out = before + keep + out[end:]
    try:
        have = read_toml(out).get(table)
    except Trouble:
        return out
    if isinstance(have, dict) and name in have:             # written in another way: { … } or jester.command = …
        import tomlkit
        doc = tomlkit.parse(out)
        del doc[table][name]
        out = tomlkit.dumps(doc)
    return out


# ------------------------------------------------------------------------------------------ files

@dataclass
class Change:
    """One file, as it was read and as it would be."""
    path: Path
    before: bytes | None            # None: it isn't there yet
    after: bytes
    client: str
    kept: Path | None = field(default=None)

    @property
    def nothing(self) -> bool:
        return self.before == self.after


def load(path: Path) -> bytes | None:
    """What the file says now. None: there is none."""
    try:
        if path.stat().st_size > LARGEST:
            raise Trouble("unclear", "it is far too large for a configuration")
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except IsADirectoryError:
        raise Trouble("unclear", "there is a folder in its place") from None
    except PermissionError as e:
        raise Trouble("locked" if sys.platform == "win32" else "readonly", "it can't be opened now" if sys.platform == "win32"
                      else "your user may not read it") from e
    except OSError as e:
        raise Trouble("locked", e.strerror or "it can't be read") from e


def text_of(raw: bytes | None) -> str:
    try:
        return (raw or b"").decode("utf-8")
    except UnicodeDecodeError:
        raise Trouble("broken", "it isn't written in UTF-8") from None


def writable(path: Path) -> None:
    """Said before anything is tried: a file you protected stays protected, though its folder would let it be replaced."""
    real = Path(os.path.realpath(path))
    if real.exists():
        if not os.access(real, os.W_OK) or not real.stat().st_mode & stat.S_IWUSR:
            raise Trouble("readonly", "it is write-protected")
        return
    place = real.parent
    while not place.exists():
        place = place.parent
    if not os.access(place, os.W_OK):
        raise Trouble("readonly", f"nothing may be written to {place}")


def write(change: Change) -> None:
    """Put it in place. The file must still be the one that was read."""
    if change.nothing:
        return
    writable(change.path)
    real = Path(os.path.realpath(change.path))              # a link to your own collection of settings stays one
    if load(real) != change.before:
        raise Trouble("changed", "another program changed it just now. Try again")
    change.kept = _keep(change)
    made = not real.parent.exists()
    real.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    mode = stat.S_IMODE(real.stat().st_mode) if change.before is not None else 0o600
    tmp = real.with_name(f".{real.name}.jester-{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode)
        with os.fdopen(fd, "wb") as f:
            f.write(change.after)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        for n in range(20):
            if load(real) != change.before:
                raise Trouble("changed", "another program changed it just now. Try again")
            try:
                os.replace(tmp, real)
                break
            except PermissionError as e:
                if n == 19 or sys.platform != "win32":
                    raise Trouble("locked", "another program holds it open. Close that program's settings and try again") from e
                time.sleep(0.1)
    except OSError as e:
        raise Trouble("locked", e.strerror or "it couldn't be written") from e
    finally:
        tmp.unlink(missing_ok=True)
        if made and not real.exists():
            real.parent.rmdir()
    if load(real) != change.after:
        raise Trouble("changed", "another program wrote to it at the same moment. Look at it again")


def copies(client: str) -> list[Path]:
    """What was kept of this program's configuration, the newest first."""
    return sorted((folder() / "backups").glob(f"{client}.*"), key=lambda p: p.name, reverse=True)


def _keep(change: Change) -> Path | None:
    if change.before is None:
        return None
    place = folder() / "backups"
    place.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = place / f"{change.client}.{time.strftime('%Y%m%d')}-{time.time_ns():020}.{change.path.name.lstrip('.')}"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)     # it may hold keys of other servers
    with os.fdopen(fd, "wb") as f:
        f.write(change.before)
    for old in copies(change.client)[KEEP:]:
        old.unlink(missing_ok=True)
    return path


def same_but(before: Any, after: Any, path: tuple[str, ...], names: set[str]) -> bool:
    """Do both say the same, apart from these entries under path? An object that only exists for them doesn't count."""
    def without(doc: Any, way: tuple[str, ...]) -> Any:
        if not isinstance(doc, dict):
            return doc
        if not way:
            return {k: v for k, v in doc.items() if k not in names}
        out = {k: (without(v, way[1:]) if k == way[0] else v) for k, v in doc.items()}
        if out.get(way[0]) == {}:
            del out[way[0]]
        return out
    return without(before, path) == without(after, path)
