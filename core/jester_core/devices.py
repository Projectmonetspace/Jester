"""Your computer and your phone together: what both sides must agree on. No sockets here (see desktop/peer.py).

How the two trust each other:
- the computer has a certificate of its own, made on it, and the link is TLS 1.3 straight between the two devices;
- to pair, the computer shows a one-time code and you type it on the phone. Each side then proves that it knows the
  code *and which certificate it saw*, so somebody in the middle, who can only show their own certificate, fails.
  What goes over the wire is useless for guessing: the code has 50 random bits, is stretched, and lasts 5 minutes;
- the phone remembers the certificate and gets a random key. From then on it talks to that certificate only, and the
  computer keeps just a hash of the key.

The rules and phrases are in spec/devices.json, shared with the Android app and checked by the same cases.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import struct
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from . import spec

JSON, CHUNK = 0, 1        # what a frame holds
HEAD = struct.Struct(">IB")
ID = 16                   # characters of a file's id in front of every chunk


@lru_cache(maxsize=1)
def rules() -> dict[str, Any]:
    return spec.load_json("devices.json")


# ------------------------------------------------------------------------------ pairing

def new_code() -> str:
    r = rules()
    return "".join(secrets.choice(r["code_alphabet"]) for _ in range(r["code_length"]))


def show_code(code: str) -> str:
    """K7QF2-M9XRT: two halves are easier to read and type."""
    half = len(code) // 2
    return f"{code[:half]}-{code[half:]}"


def clean_code(typed: str) -> str:
    """What you typed, however you typed it: O is 0, I and L are 1, and spaces and dashes don't matter."""
    s = typed.upper().translate(str.maketrans("OIL", "011"))
    return "".join(c for c in s if c in rules()["code_alphabet"])


def code_key(code: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", clean_code(code).encode(), bytes.fromhex(salt), rules()["code_iterations"]).hex()


def proof(key: str, *parts: str) -> str:
    """Shows that you know the key, bound to all of `parts`."""
    return hmac.new(bytes.fromhex(key), "\n".join(parts).encode(), hashlib.sha256).hexdigest()


def same(a: Any, b: str) -> bool:
    return isinstance(a, str) and hmac.compare_digest(a.encode("utf-8", "replace"), b.encode())


def token_key(token: str) -> str:
    """What the computer keeps instead of the phone's key."""
    return hashlib.sha256(token.encode()).hexdigest()


def fingerprint(cert_der: bytes) -> str:
    return hashlib.sha256(cert_der).hexdigest()


def clean_name(name: Any, other: str) -> str:
    """A device's name: one short line, whatever the other side sent."""
    t = " ".join(re.sub(r"[\x00-\x1f\x7f<>{}`]", " ", str(name or "")).split())
    return t[: rules()["name_length"]].strip() or other


# ------------------------------------------------------------------------------ frames: length, kind, body

class BadFrame(Exception):
    """The other side sent something that isn't ours: hang up."""


def frame(msg: dict[str, Any]) -> bytes:
    body = json.dumps(msg, ensure_ascii=False).encode()
    return HEAD.pack(len(body), JSON) + body


def chunk(file_id: str, data: bytes) -> bytes:
    return HEAD.pack(ID + len(data), CHUNK) + file_id.encode() + data


class Frames:
    """Bytes in, whole messages out: a dict, or (file id, bytes)."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.trusted = False     # before hello only something tiny is read

    def feed(self, data: bytes) -> list[dict[str, Any] | tuple[str, bytes]]:
        self.buf += data
        r, out, at = rules(), [], 0
        while len(self.buf) - at >= HEAD.size:
            n, kind = HEAD.unpack_from(self.buf, at)
            limit = r["max_before_hello"] if not self.trusted else r["max_json"] if kind == JSON else r["chunk"] + ID
            if kind not in (JSON, CHUNK) or n > limit or (kind == CHUNK and (n < ID or not self.trusted)):
                raise BadFrame(f"kind {kind}, {n} bytes")
            if len(self.buf) - at < HEAD.size + n:
                break
            body = bytes(self.buf[at + HEAD.size: at + HEAD.size + n])
            at += HEAD.size + n
            if kind == CHUNK:
                out.append((body[:ID].decode("ascii", "replace"), body[ID:]))
                continue
            try:
                msg = json.loads(body)
            except ValueError:
                raise BadFrame("not JSON") from None
            if not isinstance(msg, dict) or not isinstance(msg.get("t"), str):
                raise BadFrame("not a message")
            out.append(msg)
        del self.buf[:at]
        return out


# ------------------------------------------------------------------------------ what you say

@dataclass
class There:
    """ "On my phone, …": what to do, and on which device ("" = the one you have)."""

    intent: str          # do | continue | send | stop
    text: str = ""       # the task, or the file
    where: str = ""      # the name you used, if you used one
    leading: bool = field(default=False, compare=False)   # it began with the device, so it can mean nothing else


def parse(sentence: str, side: str, names: list[str]) -> There | None:
    """side: which kind of device the other one is ("phone" or "computer"); names: what yours are called."""
    s = " ".join(sentence.split())
    r = rules()
    known = [re.escape(n) for n in sorted(names, key=len, reverse=True)]
    device = "(?:" + "|".join([r[side], *(f"(?:my )?{n}" for n in known)]) + ")"
    hindi = "(?:" + "|".join([r[f"{side}_hi"], *known]) + ")"
    for intent in ("stop", "continue", "send", "do"):
        for p in r[f"{intent}_there"]:
            p = p.replace("{device}", device).replace("{device_hi}", hindi).replace("(?<", "(?P<")
            m = re.match(p, s, re.IGNORECASE)
            if m is None:
                continue
            got = m.groupdict()
            text = (got.get("task") or got.get("file") or "").strip(" ,")
            if intent in ("do", "send") and (not text or text.lower() in r["not_a_task"]):
                continue
            said = re.sub(r"^my ", "", got["where"], flags=re.IGNORECASE).lower()
            return There(intent, text, next((n for n in names if n.lower() == said), ""),
                         m.start("where") < 24 and m.start("where") <= max(0, m.start("task") if "task" in got else 0))
    return None
