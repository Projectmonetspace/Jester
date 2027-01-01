"""What Jester keeps about the programs you connected (Codex, Claude Code, …): which ones, a key for each, and where a running Jester is reached.

Used by the desktop and by the bridge a program starts (agent_bridge.py), so nothing here needs Qt.

    external-agents/programs.json   the programs, what you chose for each, and where its key is kept. No key.
    external-agents/desktop.json    only while Jester runs: the name of its local pipe, new at every start
    external-agents/key-<program>   only without a keychain: that program's key, readable by your user alone
    external-agents/app             the packaged app only: a link to the folder Jester runs from
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from jester_core.paths import config_dir, data_dir

log = logging.getLogger(__name__)
SERVICE = "jester"
ID = re.compile(r"[a-z][a-z0-9-]{1,30}")
KEY = re.compile(r"[a-f0-9]{64}")
AT = "--at"                 # names this folder in a program's configuration, when it isn't where the bridge would look
PROTOCOL = 2


def folder() -> Path:
    return config_dir() / "external-agents"


def _usual() -> Path:
    """Where the bridge looks when a program starts it with an environment of its own choosing."""
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "jester" / "external-agents"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "jester" / "external-agents"
    return Path.home() / ".config" / "jester" / "external-agents"


def write(path: Path, text: str) -> None:
    """A whole private file, in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        for n in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:             # Windows: somebody reads it right now
                if sys.platform != "win32" or n == 19:
                    raise
                time.sleep(0.05)
    finally:
        tmp.unlink(missing_ok=True)


def _json(path: Path) -> dict[str, Any]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------------------------------ the programs

def programs(at: Path | None = None) -> dict[str, dict[str, Any]]:
    got = _json((at or folder()) / "programs.json").get("programs")
    return {k: v for k, v in got.items() if ID.fullmatch(k) and isinstance(v, dict)} if isinstance(got, dict) else {}


def remember(client: str, **what: Any) -> dict[str, Any]:
    """Keep something about a program. None takes it out."""
    if not ID.fullmatch(client):
        raise ValueError(client)
    have = programs()
    one = {k: v for k, v in {**have.get(client, {}), **what}.items() if v is not None}
    have[client] = one
    write(folder() / "programs.json", json.dumps({"programs": have}, indent=1, ensure_ascii=False))
    return one


def forget(client: str) -> None:
    """This program is no longer yours: its key goes, here and in the keychain."""
    have = programs()
    _drop_key(client, have.pop(client, {}))
    if have:
        write(folder() / "programs.json", json.dumps({"programs": have}, indent=1, ensure_ascii=False))
    else:
        (folder() / "programs.json").unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------ their keys

def _bus() -> None:
    """A program may start the bridge without the address of the Linux desktop's bus, and the keychain is reached over it."""
    if sys.platform.startswith("linux") and not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        bus = Path(f"/run/user/{os.getuid()}/bus")
        if bus.exists():
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"


def _keychain() -> Any:
    from jester_core import vault
    if vault._left:                 # a check of a build: the keychain isn't touched
        raise RuntimeError("only a check")
    import keyring
    return keyring


def _twice() -> bool:
    """macOS lets a program read only what it put into the keychain itself, and the bridge is another program than the app."""
    return sys.platform == "darwin" and bool(getattr(sys, "frozen", False))


def make_key(client: str) -> dict[str, Any]:
    """A new key for this program; the one before is worth nothing from now on."""
    have = programs().get(client, {})
    _drop_key(client, have)
    key, ref = secrets.token_hex(32), f"JESTER_AGENT_{client.upper()}_{secrets.token_hex(4)}"
    kept = "keychain"
    try:
        k = _keychain()
        k.set_password(SERVICE, ref, key)
        if k.get_password(SERVICE, ref) != key:
            raise RuntimeError("it didn't keep it")
        if _twice():
            subprocess.run([str(Path(sys.executable).with_name("jester-cli")), "mcp-stdio", "--keep-key", ref], input=key.encode(),
                           check=True, capture_output=True, timeout=60)
    except Exception as e:  # noqa: BLE001 - no keychain here, or it is locked
        log.info("no keychain for a program's key (%s)", type(e).__name__)
        kept = "file"
        write(folder() / f"key-{client}", key)
    return remember(client, ref=ref, kept=kept)


def keep_key(ref: str, key: str) -> int:
    """The bridge's own copy, on a Mac."""
    if not re.fullmatch(r"JESTER_AGENT_[A-Z0-9_-]{2,48}", ref) or not KEY.fullmatch(key):
        return 2
    _keychain().set_password(SERVICE, ref + "_BRIDGE", key)
    return 0


def key_of(client: str, at: Path | None = None, bridge: bool = False) -> str:
    """This program's key, or "". Can take a while: the system may ask you first."""
    have = programs(at).get(client, {})
    key = ""
    if have.get("kept") == "keychain":
        try:
            _bus()
            key = _keychain().get_password(SERVICE, str(have.get("ref")) + ("_BRIDGE" if bridge and _twice() else "")) or ""
        except Exception:  # noqa: BLE001 - told to you as "no key"
            log.debug("the keychain didn't answer", exc_info=True)
    elif have:
        try:
            key = ((at or folder()) / f"key-{client}").read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            pass
    return key if KEY.fullmatch(key) else ""


def _drop_key(client: str, have: dict[str, Any]) -> None:
    (folder() / f"key-{client}").unlink(missing_ok=True)
    if have.get("kept") == "keychain" and have.get("ref"):
        for ref in (have["ref"], *((have["ref"] + "_BRIDGE",) if _twice() else ())):
            try:
                _keychain().delete_password(SERVICE, ref)
            except Exception:  # noqa: BLE001 - it isn't there, or a Mac refuses: nobody accepts it any more
                log.debug("a key stays in the keychain", exc_info=True)


# ------------------------------------------------------------------------------------------ where a running Jester is

def clear_out() -> None:
    """The bridges run from Jester's folder, and its files are about to be replaced or taken away: they end."""
    if folder().is_dir():
        write(folder() / "leaving", "")


def leave() -> None:
    """Jester is being uninstalled. Its bridges end, and the link to its folder goes."""
    clear_out()
    try:
        link = _link()
        if sys.platform == "win32":
            os.rmdir(link)                  # a junction goes, never what it shows; a real folder with something in it refuses
        elif link.is_symlink():
            link.unlink()
    except OSError:
        pass


def leaving(at: Path, seconds: float = float("inf")) -> bool:
    """Has that been said, in the last so many seconds?"""
    try:
        return time.time() - (at / "leaving").stat().st_mtime < seconds
    except OSError:
        return False


def here(server: str) -> None:
    (folder() / "leaving").unlink(missing_ok=True)
    write(folder() / "desktop.json", json.dumps({"pipe": server, "pid": os.getpid()}))


def gone(server: str) -> None:
    """Only our own address: another Jester may have written its own since."""
    if desktop() == server:
        (folder() / "desktop.json").unlink(missing_ok=True)


def desktop(at: Path | None = None) -> str:
    pipe = _json((at or folder()) / "desktop.json").get("pipe")
    return pipe if isinstance(pipe, str) and len(pipe) < 400 else ""


# ------------------------------------------------------------------------------------------ the command in a program's configuration

def _packaged() -> Path | None:
    """The folder with jester-cli in it, of the packaged app."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def _link() -> Path:
    # Not in the roaming profile on Windows: it points at a folder of this computer.
    if sys.platform == "win32" and not os.environ.get("JESTER_HOME") and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "jester" / "app"
    return data_dir() / "app"


def point() -> str:
    """Let the link show at the folder this Jester runs from. "new", "moved", "" (as it was), or "no": links don't work here."""
    place = _packaged()
    if place is None or "AppTranslocation" in str(place):
        return "" if place is None else "no"
    link = _link()
    try:
        if os.path.samefile(link, place):
            return ""
    except OSError:
        pass
    try:
        was = os.path.lexists(link)
        link.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            import _winapi
            if was:
                os.rmdir(link)              # a junction goes, never what it shows; a real folder with something in it refuses
            _winapi.CreateJunction(str(place), str(link))
        else:
            if was and not link.is_symlink():
                return "no"
            tmp = link.with_name(f"app.{secrets.token_hex(4)}")
            os.symlink(place, tmp)
            os.replace(tmp, link)
        return "moved" if was else "new"
    except (OSError, AttributeError):
        log.info("no link to the program", exc_info=True)
        return "no"


def command(client: str) -> list[str]:
    """What a program starts to reach Jester. The same for as long as it is connected, and nothing secret."""
    place = _packaged()
    if place is not None:
        name = "jester-cli" + (".exe" if sys.platform == "win32" else "")
        try:
            linked = os.path.samefile(_link(), place)
        except OSError:
            linked = False
        first = [str((_link() if linked else place) / name)]
    else:
        exe = Path(sys.executable)
        first = [str(exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe), "-m", "jester_desktop.cli"]
    return [*first, "mcp-stdio", "--client", client, *([] if folder() == _usual() else [AT, str(folder())])]
