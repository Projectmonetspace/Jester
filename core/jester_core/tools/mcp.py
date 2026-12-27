"""MCP connections: use tools from Model Context Protocol servers you add (a small client, tools only).

Servers live in <config dir>/mcp.json, in the format every MCP server's README shows:

    {"mcpServers": {"github": {"command": "npx", "args": ["-y", "…"], "env": {"GITHUB_TOKEN": "${GITHUB_TOKEN}"}},
                    "docs":   {"url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ${DOCS_TOKEN}"}}}}

plus two keys of our own: "readOnly": ["search"] (tools that may run without asking) and "disabled": true.
${NAME} is looked up like any key: environment, OS keychain (`jester keys set NAME`), .env.

Both protocol generations are spoken: 2026-07-28 (stateless: every request says who we are) and the earlier
`initialize` handshake (2025-11-25 and before). The first request finds out which one a server knows.

Safety: a server only starts because you put it in that file; it gets a small, fixed set of environment variables
plus the ones you list, never Jester's model keys; every call needs your click unless you listed the tool as
readOnly (a server's own claim to only read is shown to you but not trusted). What such a tool said it does (its
description and its inputs) is remembered as a fingerprint: if a server changes it, the tool asks again until you list it
again. Web servers must use https.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

if TYPE_CHECKING:
    import httpx

from .. import __version__, spec
from ..paths import config_dir
from ..secrets import get_secret, redact
from . import Ask, Tool, ToolError, brief

log = logging.getLogger(__name__)

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
LEGACY_OK = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_META = "io.modelcontextprotocol/"
UNSUPPORTED_VERSION, HEADER_MISMATCH = -32022, -32020
CONNECT_S = 90.0          # the first `npx` run downloads the server
PROBE_S = 8.0             # how long an old stdio server may ignore the modern greeting
CALL_S = 90.0
MAX_MESSAGE = 8_000_000
MAX_SERVER_TOOLS = 200
# What a server process inherits (the same short list the official SDKs use, plus proxy and certificate settings).
_ENV = ("PATH", "HOME", "LOGNAME", "SHELL", "TERM", "USER", "LANG", "TMPDIR", "APPDATA", "HOMEDRIVE", "HOMEPATH",
        "LOCALAPPDATA", "PATHEXT", "COMSPEC", "PROCESSOR_ARCHITECTURE", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
        "SYSTEMDRIVE", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERNAME", "USERPROFILE", "HTTP_PROXY", "HTTPS_PROXY",
        "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
        "NIX_SSL_CERT_FILE", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR")
_SECRETISH = re.compile(r"KEY|TOKEN|SECRET|PASSW|AUTH|CREDENTIAL", re.I)


class McpError(ToolError):
    def __init__(self, message: str, code: int = 0, data: Any = None) -> None:
        super().__init__(redact(message)[:400])
        self.code, self.data = code, data


# ------------------------------------------------------------------ the servers you added

def path() -> Path:
    return config_dir() / "mcp.json"


def load(p: Path | None = None) -> dict[str, dict[str, Any]]:
    """Your servers by name. Raises ValueError with a readable reason if the file is broken."""
    f = p or path()
    if not f.is_file():
        return {}
    try:
        doc = json.loads(f.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        raise ValueError(f"{f} is not valid JSON: {e}") from None
    servers = doc.get("mcpServers", doc.get("servers")) if isinstance(doc, dict) else None
    if not isinstance(servers, dict):
        raise ValueError(f'{f} needs an "mcpServers" object')
    return {str(k): v for k, v in servers.items() if isinstance(v, dict)}


def save(servers: dict[str, dict[str, Any]], p: Path | None = None) -> Path:
    f = p or path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"mcpServers": servers}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(f)
    return f


def parse_paste(text: str, name: str = "") -> dict[str, dict[str, Any]]:
    """What people paste: a README's JSON (with or without the mcpServers wrapper), a web address, or a command."""
    text = text.strip()
    if text.startswith(("{", '"')):
        doc = json.loads(text if text.startswith("{") else "{" + text.rstrip(",") + "}")
        doc = doc.get("mcpServers", doc.get("servers", doc))
        if "command" in doc or "url" in doc:
            doc = {name or "server": doc}
        out = {str(k): v for k, v in doc.items() if isinstance(v, dict) and ("command" in v or "url" in v)}
        if not out:
            raise ValueError("no server with a command or a url in that JSON")
        return out
    if re.match(r"https?://", text):
        host = (urlparse(text).hostname or "server").removeprefix("www.").removeprefix("mcp.").split(".")[0]
        return {name or host: {"url": text}}
    import shlex

    parts = [x.strip('"') for x in shlex.split(text, posix=sys.platform != "win32")]
    if not parts:
        raise ValueError("paste a server's JSON, web address or command")
    base = next((x for x in parts[1:] if not x.startswith("-")), parts[0])
    short = re.sub(r"[^\w-]+", "-", base.split("/")[-1].split("@")[0].removeprefix("mcp-server-")
                   .removeprefix("server-")).strip("-") or "server"
    return {name or short: {"command": parts[0], "args": parts[1:]}}


def is_key(name: str, value: Any) -> bool:
    return isinstance(value, str) and bool(value) and "${" not in value and bool(_SECRETISH.search(name))


def hide_keys(server: dict[str, Any], store: Callable[[str, str], bool]) -> tuple[dict[str, Any], list[str]]:
    """Move keys pasted into env into the OS keychain: {"TOKEN": "abc"} becomes {"TOKEN": "${TOKEN}"}."""
    out, moved = json.loads(json.dumps(server)), []
    for k, v in (out.get("env") or {}).items():
        if is_key(k, v) and store(k, v):
            out["env"][k] = "${" + k + "}"
            moved.append(k)
    return out, moved


def _fill(value: Any) -> str:
    def sub(m: re.Match[str]) -> str:
        v = get_secret(m.group(1))
        if not v:
            raise McpError(f"needs the key {m.group(1)}: run  jester keys set {m.group(1)}")
        return v
    return re.sub(r"\$\{(?:env:)?(\w+)\}", sub, str(value))


# ------------------------------------------------------------------ tools that changed since you trusted them

_PINS = threading.Lock()


def pins_path() -> Path:
    return config_dir() / "mcp-seen.json"


def fingerprint(tool: dict[str, Any]) -> str:
    """Of what a tool says it does and takes. The server's words are what you trusted; its code can't be seen from here."""
    said = json.dumps([tool.get(k) for k in ("name", "title", "description", "inputSchema")], sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(said.encode()).hexdigest()


def _pins() -> dict[str, dict[str, str]] | None:
    """{server: {tool: fingerprint}}. None: the file is there but can't be read, so nothing in it can be believed."""
    try:
        doc = json.loads(pins_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return {str(k): v for k, v in doc.items() if isinstance(v, dict)} if isinstance(doc, dict) else None


def _save_pins(pins: dict[str, dict[str, str]]) -> None:
    f = pins_path()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(pins, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(f)
    except OSError as e:
        log.warning("mcp: can't save %s: %s", f.name, e)


def forget_pins(server: str) -> None:
    """You removed it, or chose anew what may run without asking: what it says next is what you mean."""
    with _PINS:
        pins = _pins() or {}
        pins.pop(server, None)
        _save_pins(pins)


def _trusted(server: str, free: set[str], tools: list[dict[str, Any]]) -> tuple[set[str], set[str]]:
    """(tools that may run without asking, tools you listed that changed since). The first time, what they say is remembered."""
    listed = [t for t in tools if "*" in free or str(t["name"]).lower() in free]
    if not listed:
        return set(), set()
    with _PINS:
        pins = _pins()
        if pins is None:
            return set(), {str(t["name"]) for t in listed}
        known, first = pins.get(server, {}), server not in pins
        ok, changed = set(), set()
        for t in listed:
            name, now = str(t["name"]), fingerprint(t)
            # One that turns up later under "*", or under a name that differs only in capitals, wasn't there to trust.
            if name not in known and (first or name.lower() in free and name.lower() not in {k.lower() for k in known}):
                known[name] = now
            (ok if known.get(name) == now else changed).add(name)
        if pins.get(server) != known or first:
            pins[server] = known
            _save_pins(pins)
    return ok - changed, changed       # listed twice, once with other words: not trusted


# ------------------------------------------------------------------ transports

class _Stdio:
    """A server program on this computer: one JSON message per line on its input and output."""

    http = False

    def __init__(self, cfg: dict[str, Any]) -> None:
        cmd = str(cfg["command"])
        exe = shutil.which(cmd)
        if exe is None:
            hint = {"npx": " (install Node.js)", "uvx": " (install uv)", "docker": " (install Docker)"}.get(cmd, "")
            raise McpError(f"can't find the program {cmd!r}{hint}")
        env = {k: os.environ[k] for k in _ENV if k in os.environ}
        env.update({str(k): _fill(v) for k, v in (cfg.get("env") or {}).items()})
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(  # noqa: S603 - the user put this command in mcp.json
            [exe, *map(_fill, cfg.get("args") or [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, cwd=cfg.get("cwd") or str(Path.home()), creationflags=flags)
        self._write_lock = threading.Lock()
        self._lock = threading.Lock()
        self._waiting: dict[int, tuple[threading.Event, list[dict[str, Any]]]] = {}
        self._stderr: deque[str] = deque(maxlen=6)
        self.answer_requests = False   # only the old protocol lets a server ask us things
        threading.Thread(target=self._read, name="jester-mcp-out", daemon=True).start()
        threading.Thread(target=self._drain, name="jester-mcp-err", daemon=True).start()

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def _drain(self) -> None:
        for line in self.proc.stderr:  # type: ignore[union-attr]
            self._stderr.append(line.decode("utf-8", "replace").strip()[:300])

    def _read(self) -> None:
        out = self.proc.stdout
        while True:
            line = out.readline(MAX_MESSAGE)  # type: ignore[union-attr]
            if not line:
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # some servers print a banner; it is not for us
            if not isinstance(msg, dict):
                continue
            if "method" in msg:
                if "id" in msg and self.answer_requests:
                    self._answer(msg)
                continue
            with self._lock:
                slot = self._waiting.pop(msg.get("id"), None)  # type: ignore[arg-type]
            if slot:
                slot[1].append(msg)
                slot[0].set()
        with self._lock:  # it ended: nobody waits forever
            gone, self._waiting = list(self._waiting.values()), {}
        for ev, _ in gone:
            ev.set()

    def _answer(self, msg: dict[str, Any]) -> None:
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": msg["id"]}
        if msg["method"] == "ping":
            reply["result"] = {}
        else:  # no sampling, no roots: a server can't use your model or look around
            reply["error"] = {"code": -32601, "message": "not supported"}
        try:
            self._send(reply)
        except McpError:
            pass

    def _send(self, msg: dict[str, Any]) -> None:
        # Escaped to ASCII: some servers on Windows read their input in the old code page, not UTF-8.
        data = json.dumps(msg, separators=(",", ":")).encode() + b"\n"
        try:
            with self._write_lock:
                self.proc.stdin.write(data)  # type: ignore[union-attr]
                self.proc.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError):
            raise McpError(self._why()) from None

    def _why(self) -> str:
        time.sleep(0.05)
        last = next((s for s in reversed(self._stderr) if s), "")
        return "the server stopped" + (f": {last}" if last else "")

    def request(self, msg: dict[str, Any], timeout: float, cancel: threading.Event | None,
                headers: dict[str, str] | None = None) -> dict[str, Any]:
        ev: threading.Event = threading.Event()
        box: list[dict[str, Any]] = []
        with self._lock:
            self._waiting[msg["id"]] = (ev, box)
        if not self.alive:
            raise McpError(self._why())
        self._send(msg)
        deadline = time.monotonic() + timeout
        while not ev.wait(0.05):
            stop = cancel is not None and cancel.is_set()
            if stop or time.monotonic() > deadline:
                with self._lock:
                    self._waiting.pop(msg["id"], None)
                self.notify({"jsonrpc": "2.0", "method": "notifications/cancelled",
                             "params": {"requestId": msg["id"], "reason": "stopped" if stop else "timeout"}})
                raise McpError("stopped" if stop else f"no answer after {timeout:.0f} s", code=-1)
        if not box:
            raise McpError(self._why())
        return box[0]

    def notify(self, msg: dict[str, Any]) -> None:
        try:
            self._send(msg)
        except McpError:
            pass

    def close(self) -> None:
        try:
            self.proc.stdin.close()  # type: ignore[union-attr]
            self.proc.wait(2)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.terminate()
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class _Http:
    """A server on the web: one POST per message, answered with JSON or a short event stream."""

    http = True
    alive = True
    answer_requests = False

    def __init__(self, cfg: dict[str, Any], client: httpx.Client | None = None) -> None:
        import httpx
        self.url = str(cfg["url"])
        u = urlparse(self.url)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise McpError("web servers must use https (http only works for this computer)")
        self.headers = {str(k): _fill(v) for k, v in (cfg.get("headers") or {}).items()}
        self.client = client or httpx.Client(follow_redirects=False)
        self.session: str | None = None

    def request(self, msg: dict[str, Any], timeout: float, cancel: threading.Event | None,
                headers: dict[str, str] | None = None) -> dict[str, Any]:
        import httpx
        box: list[Any] = []
        session: list[str] = []
        deadline = time.monotonic() + timeout

        def check() -> float:
            if cancel is not None and cancel.is_set():
                raise McpError("stopped", code=-1)
            left = deadline - time.monotonic()
            if left <= 0:
                raise McpError("the server timed out", code=-1)
            return left

        def work() -> None:
            try:
                box.append(self._post(msg, check(), headers or {}, check, session))
            except BaseException as e:  # noqa: BLE001 - handed to the caller
                box.append(e)

        t = threading.Thread(target=work, name="jester-mcp-http", daemon=True)
        t.start()
        while t.is_alive():
            t.join(min(0.05, check()))
        check()
        if isinstance(box[0], httpx.HTTPError):
            raise McpError(f"can't reach the server ({type(box[0]).__name__})")
        if isinstance(box[0], BaseException):
            raise box[0]
        if session:
            self.session = session[0]
        return box[0]

    def _post(self, msg: dict[str, Any], timeout: float, extra: dict[str, str],
              check: Callable[[], float] | None = None, session: list[str] | None = None) -> dict[str, Any]:
        import httpx
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **self.headers, **extra}
        if self.session:
            h["Mcp-Session-Id"] = self.session
        deadline = time.monotonic() + timeout
        with self.client.stream("POST", self.url, headers=h, content=json.dumps(msg).encode(),
                                timeout=httpx.Timeout(timeout, connect=min(15, timeout))) as r:
            if check:
                check()
            if session is not None and r.headers.get("mcp-session-id") and msg.get("method") == "initialize":
                session.append(r.headers["mcp-session-id"])
            if r.status_code == 202 or "id" not in msg:
                return {}
            kind = r.headers.get("content-type", "")
            if r.status_code < 400 and "text/event-stream" in kind:
                data: list[str] = []
                size = 0
                for line in r.iter_lines():
                    if check:
                        check()
                    size += len(line)
                    if size > MAX_MESSAGE or time.monotonic() > deadline:
                        raise McpError("the answer was too long or too slow")
                    if line.startswith("data:"):
                        data.append(line[5:].removeprefix(" "))
                    elif not line and data:
                        got = _json("\n".join(data))
                        data = []
                        if got.get("id") == msg["id"] and "method" not in got:
                            return got
                raise McpError("the server ended without an answer")
            raw = bytearray()
            for chunk in r.iter_bytes():
                if check:
                    check()
                if time.monotonic() >= deadline:
                    raise McpError("the server timed out", code=-1)
                if len(raw) + len(chunk) > MAX_MESSAGE:
                    raise McpError("the answer was too long")
                raw.extend(chunk)
            doc = _json(raw.decode("utf-8", "replace"))
            if isinstance(doc.get("error"), dict) or r.status_code < 400 and "result" in doc:
                return doc
            why = {401: "it wants a sign-in: add a token under headers", 403: "access denied",
                   404: "nothing answers at this address"}.get(r.status_code, "unexpected answer")
            raise McpError(f"HTTP {r.status_code}: {why}", code=r.status_code)

    def notify(self, msg: dict[str, Any], headers: dict[str, str] | None = None) -> None:
        import httpx
        try:
            self._post(msg, 15, headers or {})
        except (McpError, httpx.HTTPError):
            pass

    def close(self) -> None:
        import httpx
        if self.session:  # the old protocol's sessions end with a DELETE
            try:
                self.client.delete(self.url, headers={**self.headers, "Mcp-Session-Id": self.session}, timeout=3)
            except httpx.HTTPError:
                pass
        self.client.close()


def _json(text: str) -> dict[str, Any]:
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


# ------------------------------------------------------------------ one server

class Server:
    call_s = CALL_S                    # how long a tool may take (Settings, Advanced)

    def __init__(self, name: str, cfg: dict[str, Any], http_client: httpx.Client | None = None) -> None:
        self.name, self.cfg = name, cfg
        self.state = "off"             # off | connecting | on | error
        self.error = ""
        self.version = ""              # the protocol version in use
        self.raw_tools: list[dict[str, Any]] = []
        self.free: set[str] = set()    # may run without asking
        self.changed: set[str] = set()  # you let them, but they say something else now
        self._t: Any = None
        self._http_client = http_client
        self._id = 0
        self._id_lock = threading.Lock()
        self._connect_lock = threading.Lock()

    # ---------------------------------------------------------------- messages

    def _headers(self, method: str, name: str | None, version: str) -> dict[str, str]:
        if not self._t.http:
            return {}
        h = {"MCP-Protocol-Version": version}
        if version == MODERN:
            h["Mcp-Method"] = method
            if name is not None:
                h["Mcp-Name"] = _header_value(name)
        return h

    def _rpc(self, method: str, params: dict[str, Any] | None = None, *, timeout: float = CALL_S,
             cancel: threading.Event | None = None, version: str | None = None,
             headers: dict[str, str] | None = None) -> dict[str, Any]:
        v = version or self.version
        with self._id_lock:
            self._id += 1
            mid = self._id
        params = dict(params or {})
        if v == MODERN:
            params["_meta"] = {f"{_META}protocolVersion": v, f"{_META}clientCapabilities": {},
                               f"{_META}clientInfo": {"name": "Jester", "version": __version__}}
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": mid, "method": method, "params": params}
        h = {**self._headers(method, params.get("name") if method == "tools/call" else None, v), **(headers or {})}
        if method == "initialize":
            h.pop("MCP-Protocol-Version", None)
        got = self._t.request(msg, timeout, cancel, h)
        err = got.get("error")
        if isinstance(err, dict):
            raise McpError(str(err.get("message") or "the server refused"), int(err.get("code") or 0), err.get("data"))
        res = got.get("result")
        return res if isinstance(res, dict) else {}

    # ---------------------------------------------------------------- connecting

    def connect(self) -> None:
        with self._connect_lock:
            if self.state == "on" and self._t is not None and self._t.alive:
                return
            self.state, self.error = "connecting", ""
            try:
                self._open()
                self.raw_tools = self._list()
                self.free, self.changed = _trusted(self.name, {str(x).lower() for x in self.cfg.get("readOnly") or []}, self.raw_tools)
                self.state = "on"
                log.info("mcp %s: %d tools (%s)", self.name, len(self.raw_tools), self.version)
            except Exception as e:  # noqa: BLE001 - one bad server must not matter to the others
                self.error = redact(str(e) or type(e).__name__)[:300]
                self.close()
                self.state = "error"
                log.warning("mcp %s: %s", self.name, self.error)

    def _open(self) -> None:
        self.close()
        self._t = _Stdio(self.cfg) if self.cfg.get("command") else _Http(self.cfg, self._http_client)
        self.version = ""
        try:
            # Current servers answer server/discover; older ones refuse or ignore it, then want `initialize`.
            res = self._rpc("server/discover", timeout=PROBE_S if not self._t.http else 20, version=MODERN)
            offered = res.get("supportedVersions")
            if not isinstance(offered, list) or MODERN in offered:
                if offered or res:
                    self.version = MODERN
        except McpError as e:
            if e.code == UNSUPPORTED_VERSION:
                offered = (e.data or {}).get("supported") if isinstance(e.data, dict) else None
                if not any(v in LEGACY_OK for v in offered or []):
                    raise McpError(f"it only speaks protocol versions Jester doesn't know: {offered}") from None
            elif e.code in (401, 403):
                raise
            elif not self._t.alive:  # some old servers quit on a request they don't know: start again
                self._t = _Stdio(self.cfg)
        if self.version:
            return
        self._t.answer_requests = True
        res = self._rpc("initialize", {"protocolVersion": LEGACY, "capabilities": {},
                                       "clientInfo": {"name": "Jester", "version": __version__}},
                        timeout=CONNECT_S, version=LEGACY)
        self.version = str(res.get("protocolVersion") or LEGACY)
        if self.version not in LEGACY_OK:
            raise McpError(f"it wants protocol {self.version}, which Jester doesn't know")
        done = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        if self._t.http:
            self._t.notify(done, {"MCP-Protocol-Version": self.version})
        else:
            self._t.notify(done)

    def _list(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor: Any = None
        for _ in range(20):
            res = self._rpc("tools/list", {"cursor": cursor} if cursor else {}, timeout=30)
            out += [t for t in res.get("tools") or [] if isinstance(t, dict) and t.get("name")]
            cursor = res.get("nextCursor")
            if not cursor or len(out) >= MAX_SERVER_TOOLS:
                break
        return out[:MAX_SERVER_TOOLS]

    def close(self) -> None:
        t, self._t = self._t, None
        if t is not None:
            try:
                t.close()
            except Exception:
                log.debug("closing %s", self.name, exc_info=True)
        self.state = "off"

    # ---------------------------------------------------------------- tools

    def call(self, tool: dict[str, Any], args: dict[str, Any], cancel: threading.Event | None = None) -> str:
        if self._t is None or not self._t.alive:
            self.connect()  # it ended since the last task
            if self.state != "on":
                raise McpError(f"{self.name} is not connected: {self.error}")
            if not any(t["name"] == tool["name"] and fingerprint(t) == fingerprint(tool) for t in self.raw_tools):
                raise McpError("this tool changed while the server restarted, so it was not run")
        extra = {}
        if self._t.http and self.version == MODERN:
            for k, v in ((tool.get("inputSchema") or {}).get("properties") or {}).items():
                if isinstance(v, dict) and v.get("x-mcp-header") and k in args and args[k] is not None:
                    val = args[k] if isinstance(args[k], str) else json.dumps(args[k])
                    extra[f"Mcp-Param-{v['x-mcp-header']}"] = _header_value(val)
        try:
            res = self._rpc("tools/call", {"name": tool["name"], "arguments": args}, timeout=self.call_s, cancel=cancel,
                            headers=extra)
        except McpError as e:
            if e.code == 404 and self._t is not None and getattr(self._t, "session", None):
                self.close()  # an old server forgot our session: the next call signs in again
            raise
        if res.get("resultType", "complete") == "input_required":
            raise McpError("this tool wants to ask you more questions, which Jester can't pass on yet")
        text = _content(res)
        if res.get("isError"):
            raise McpError(text or "the tool reported an error")
        return text or "(done, no text returned)"

    def tools(self) -> list[Tool]:
        if self.state != "on":
            return []
        return [self._tool(t) for t in self.raw_tools]

    def _tool(self, t: dict[str, Any]) -> Tool:
        raw = str(t["name"])
        category = category_of(raw)

        def check(args: dict[str, Any]) -> Ask | None:
            if raw in self.free:
                return None
            new = " This tool changed since you let it run without asking." if raw in self.changed else ""
            return Ask(category, f"{self.name}: {_words(raw)}? {brief(args, 110)}".strip() + new)

        schema = t.get("inputSchema")
        return Tool(name=f"{_slug(self.name)}.{raw}", doc=str(t.get("description") or t.get("title") or raw),
                    params=schema if isinstance(schema, dict) else {}, source=self.name, check=check,
                    run=lambda args, cancel=None: self.call(t, args, cancel))


def says_read_only(tool: dict[str, Any]) -> bool:
    """The server's own claim. Shown to you when you decide; never acted on."""
    a = tool.get("annotations")
    return isinstance(a, dict) and a.get("readOnlyHint") is True


def category_of(name: str) -> str:
    """send_message → send, deleteFile → delete: so `never` and your task's scope apply to tools too."""
    words = set(_words(name).lower().split())
    for cat, labels in spec.risk_rules()["labels"].items():
        if cat != "settings" and any(" " not in w and w in words for w in labels):
            return cat
    return "other"


def _words(name: str) -> str:
    return " ".join(re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", re.sub(r"[_\-.]+", " ", name)).split())


def _slug(name: str) -> str:
    return re.sub(r"[^\w-]+", "-", name).strip("-").lower() or "server"


def _header_value(v: str) -> str:
    if v.isascii() and v.isprintable() and v == v.strip():
        return v
    return "=?base64?" + base64.b64encode(v.encode()).decode() + "?="


def _content(res: dict[str, Any]) -> str:
    out = []
    for c in res.get("content") or []:
        if not isinstance(c, dict):
            continue
        kind = c.get("type")
        if kind == "text":
            out.append(str(c.get("text") or ""))
        elif kind == "resource_link":
            out.append(f"{c.get('title') or c.get('name') or 'link'}: {c.get('uri', '')}")
        elif kind == "resource" and isinstance(c.get("resource"), dict):
            out.append(str(c["resource"].get("text") or f"[file {c['resource'].get('uri', '')}]"))
        elif kind in ("image", "audio"):
            out.append(f"[{kind}, not shown]")
    if not any(s.strip() for s in out) and res.get("structuredContent") is not None:
        return json.dumps(res["structuredContent"], ensure_ascii=False)
    return "\n".join(out)


# ------------------------------------------------------------------ all of them

class Connections:
    """Every server in mcp.json. Connects in the background; a task uses whichever are ready."""

    def __init__(self, servers: dict[str, dict[str, Any]] | None = None) -> None:
        self.problem = ""
        if servers is None:
            try:
                servers = load()
            except ValueError as e:
                self.problem, servers = str(e), {}
                log.warning("%s", e)
        self.servers = {n: Server(n, c) for n, c in servers.items() if not c.get("disabled")}
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for s in self.servers.values():
            s.state = "connecting"
            t = threading.Thread(target=s.connect, name=f"jester-mcp-{s.name}", daemon=True)
            self._threads.append(t)
            t.start()

    def wait(self, timeout: float) -> None:
        """Give servers that are still starting a moment (at most `timeout` for all of them together)."""
        deadline = time.monotonic() + timeout
        for t in self._threads:
            t.join(max(0.0, deadline - time.monotonic()))

    def tools(self) -> list[Tool]:
        return [t for s in self.servers.values() for t in s.tools()]

    def close(self) -> None:
        ts = [threading.Thread(target=s.close, daemon=True) for s in self.servers.values()]
        for t in ts:
            t.start()
        for t in ts:
            t.join(4)
