"""What Jester keeps on this computer, encrypted: memory, the task lists, schedules, skills, logs and the command history.

AES-256-GCM with a key of its own in the system's keychain (Windows Credential Manager, macOS Keychain, Secret Service), so
a copy of the files, a backup or another user of the computer can't read them. Programs that run as you can: they can ask
the keychain too. Without a keychain the files stay as they were, plain, and `problem()` says so.

An encrypted file has ".enc" behind its name, so an older Jester, which can't read it, doesn't overwrite it either.
"""
from __future__ import annotations

import base64
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from .paths import data_dir
from .secrets import SERVICE

log = logging.getLogger(__name__)
NAME = "JESTER_DATA_KEY"
MAGIC = b"JESTER1\0"
LINE = "J1:"
FILES = ("memory.json", "context-reminders.json", "tasks.json", "background.json", "swarm-2.json", "schedules.json", "skills.json",
         "my-voice.json", "history.json")

WAIT_S = 120.0                   # macOS may ask you whether Jester may use the keychain; a question nobody sees must not hang it

_lock = threading.RLock()
_key: bytes | None = None
_left = False                    # leave_alone()
_asked = False                   # the keychain was asked for the key in this process
_on = _off = False              # _off: you turned it off, so what is still encrypted becomes plain
_why = ""


class Locked(OSError):
    """The file is encrypted and can't be read: its key is gone, or the file was changed."""


def _keychain_get() -> str | None:
    import keyring

    return keyring.get_password(SERVICE, NAME)


def _keychain_set(value: str) -> None:
    import keyring

    keyring.set_password(SERVICE, NAME, value)


def _patiently(fn: Any, *args: Any) -> Any:
    """Ask the keychain, but not for ever."""
    out: list[Any] = []

    def run() -> None:
        try:
            out.append((fn(*args), None))
        except Exception as e:  # noqa: BLE001 - told to the caller
            out.append((None, e))
    t = threading.Thread(target=run, name="jester-keychain", daemon=True)
    t.start()
    t.join(WAIT_S)
    if not out:
        raise TimeoutError("the keychain didn't answer")
    if out[0][1] is not None:
        raise out[0][1]
    return out[0][0]


def leave_alone() -> None:
    """For checks of a build: nothing of yours is touched, not even a question from the keychain."""
    global _key, _asked, _why, _left
    _key, _asked, _why, _left = None, True, "This is only a check.", True


def _find(create: bool = False) -> bytes | None:
    global _key, _asked, _why
    with _lock:
        if _left or _key is not None or (_asked and not create):
            return _key
        _asked = True
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            have = _patiently(_keychain_get)
            if not have and create:
                _patiently(_keychain_set, base64.b64encode(AESGCM.generate_key(256)).decode())
                have = _patiently(_keychain_get)               # another Jester may have been first: the stored one counts
            _key = base64.b64decode(have) if have else None
            if _key is not None and len(_key) != 32:
                _key = None
            _why = "" if _key else "The keychain didn't keep the key."
        except ImportError:
            _why = "The part that encrypts isn't installed (pip install cryptography keyring)."
        except Exception as e:  # noqa: BLE001 - no keychain on this computer, or it is locked
            _why = f"This computer has no keychain Jester can use ({type(e).__name__})."
        return _key


def use(on: bool = True) -> bool:
    """Turn encryption on or off for this run, and bring the files that are here into that form. True: it is on."""
    global _on, _off
    with _lock:
        _off = not on
        _on = bool(on) and _find(create=True) is not None
        for name in FILES:
            p = data_dir() / name
            try:
                if (_on and p.exists()) or (not on and _enc(p).exists()):
                    write(p, read(p))
            except OSError:
                log.warning("couldn't change how %s is kept", p.name, exc_info=True)
        return _on


def is_on() -> bool:
    return _on


def problem() -> str:
    """Why the files are not encrypted although they should be. "" if they are."""
    return "" if _on else _why


def _enc(p: Path) -> Path:
    return p.with_name(p.name + ".enc")


def where(p: Path) -> Path:
    """The file that really holds this: encrypted or plain."""
    e = _enc(p)
    return e if e.exists() else p


def _seal(data: bytes, name: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return nonce + AESGCM(_key or b"").encrypt(nonce, data, name.encode())


def _unseal(data: bytes, name: str) -> bytes:
    if _find() is None:
        raise Locked(f"{name} is encrypted, and its key isn't in the keychain")
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        return AESGCM(_key or b"").decrypt(data[:12], data[12:], name.encode())
    except (InvalidTag, ValueError) as e:
        raise Locked(f"{name} can't be decrypted: it was changed, or has another key") from e


def read(p: Path) -> str:
    """The text of a file kept with write(). Raises OSError as open() does; Locked is one of them."""
    return read_bytes(p).decode("utf-8")


def read_bytes(p: Path) -> bytes:
    e = _enc(p)
    if not e.exists():
        return p.read_bytes()
    raw = e.read_bytes()
    if not raw.startswith(MAGIC):
        raise Locked(f"{e.name} isn't one of Jester's files")
    return _unseal(raw[len(MAGIC):], p.name)


def write(p: Path, text: str) -> None:
    """Keep it, encrypted if that is on. In one step: a crash leaves the old contents. Raises OSError."""
    write_bytes(p, text.encode("utf-8"))


def write_bytes(p: Path, content: bytes) -> Path:
    """Return the stored path. Encrypt before creating a temporary file."""
    with _lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        e = _enc(p)
        lock_up = _on
        if e.exists():
            try:
                read_bytes(p)
                lock_up = lock_up or not _off
            except Locked:                           # never destroy what another key could still open
                if _key is None:                     # the keychain doesn't answer now: it may next time, so don't touch it
                    raise
                e.replace(e.with_name(f"{e.name}.locked-{time.strftime('%Y%m%d-%H%M%S')}"))
                log.warning("%s couldn't be read; it is kept beside the new one", e.name)
        to, old = (e, p) if lock_up else (p, e)
        tmp = to.with_name(to.name + ".tmp")
        data = MAGIC + _seal(content, p.name) if lock_up else content
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        tmp.replace(to)
        if old.exists():
            old.unlink()
        return to


def seal_line(text: str, name: str) -> str:
    """One line of a log, or a value kept elsewhere. Unchanged when encryption is off."""
    return LINE + base64.b64encode(_seal(text.encode("utf-8"), name)).decode() if _on else text


def open_line(text: str, name: str) -> str:
    text = text.rstrip("\r\n")
    return _unseal(base64.b64decode(text[len(LINE):]), name).decode("utf-8") if text.startswith(LINE) else text
