"""Provider-neutral request/response types and errors."""

from __future__ import annotations

import collections
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Generator, Literal

Role = Literal["system", "user", "assistant"]


@dataclass
class Image:
    data_b64: str
    mime: str = "image/jpeg"
    width: int = 0
    height: int = 0


@dataclass
class Message:
    role: Role
    text: str = ""
    images: list[Image] = field(default_factory=list)
    cache: bool = False  # static prefix worth marking for provider-side prompt caching


@dataclass
class Request:
    messages: list[Message]
    model: str
    max_tokens: int = 600
    temperature: float = 0.2
    json_mode: bool = False
    timeout_s: float = 60.0
    routing: dict[str, Any] | None = None     # OpenRouter provider routing ({order, allow_fallbacks, ...})
    cache_control: bool = False               # send explicit cache_control on messages marked cache=True
    extra_body: dict[str, Any] | None = None  # extra provider-specific fields from the catalogue/config


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float | None = None  # set when the provider reports it
    cache_read: int = 0            # parts of tokens_in with a price of their own (Anthropic): 0.1 and 1.25 of the usual one
    cache_write: int = 0
    reasoning: int = 0             # the part of tokens_out spent on hidden thinking, when the provider says


@dataclass
class Response:
    text: str
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_ms: float = 0.0
    raw: Any = None
    served_by: str | None = None    # upstream host, e.g. OpenRouter's "Sail Research"
    ttft_ms: float | None = None    # time to first token when streamed


@dataclass
class Decision:
    """A reply from OpenRouter's Decisions API: typed answers with calibrated probabilities, no prose.

    Read answers with choice() and yes(): a refusal, a missing key or an unexpected type reads as
    "not answered" (confidence 0), never as a yes or a pick."""

    answers: dict[str, Any]
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_ms: float = 0.0
    served_by: str | None = None
    raw: Any = None

    def choice(self, key: str) -> tuple[str | None, float]:
        a = self.answers.get(key)
        if not isinstance(a, dict) or a.get("type") != "choice" or not isinstance(a.get("choice"), str):
            return None, 0.0
        conf = a.get("confidence")
        if not isinstance(conf, (int, float)):
            conf = (a.get("probabilities") or {}).get(a["choice"], 0.0)
        return a["choice"], float(conf or 0.0)

    def yes(self, key: str) -> tuple[float | None, float]:
        """(probability that it's true, confidence); (None, 0) when not answered."""
        a = self.answers.get(key)
        if not isinstance(a, dict) or a.get("type") not in ("noul", "predicate"):
            return None, 0.0
        p = a.get("noul")
        if not isinstance(p, (int, float)):
            return None, 0.0
        conf = a.get("confidence")
        return float(p), float(conf) if isinstance(conf, (int, float)) else max(float(p), 1 - float(p))


class ProviderError(Exception):
    """A provider call failed. retryable: worth trying the next provider in the chain."""

    retryable = True
    wait_s: float | None = None      # AllProvidersFailed: how soon asking again could help; None: it can't

    def __init__(self, message: str, provider: str = "", status: int | None = None) -> None:
        super().__init__(message)
        self.provider = provider
        self.status = status



class AllProvidersFailed(ProviderError):
    """Every model in a role's chain failed (or, as BudgetExceeded, none may be called)."""

    retryable = False

class RateLimited(ProviderError):
    def __init__(self, message: str, provider: str = "", retry_after: float | None = None) -> None:
        super().__init__(message, provider, 429)
        self.retry_after = retry_after


class AuthError(ProviderError):
    """Bad or missing key. Not retried on the same provider; the chain moves on."""


class BadRequest(ProviderError):
    """The request itself was rejected (e.g. model does not accept images)."""


class Provider:
    """Base class. Subclasses implement _complete; stream() falls back to one chunk."""

    kind = "base"

    def __init__(self, provider_id: str, base_url: str = "", api_key: str | None = None,
                 headers: dict[str, str] | None = None, timeout_s: float = 60.0) -> None:
        self.id = provider_id
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.headers = dict(headers or {})
        self.timeout_s = timeout_s

    def complete(self, req: Request) -> Response:
        t0 = time.monotonic()
        resp = self._complete(req)
        resp.latency_ms = (time.monotonic() - t0) * 1000
        return resp

    def stream(self, req: Request) -> Generator[str, None, Response]:
        """Yield text deltas; the generator's return value is the final Response (usage, host, timing).

        Providers without native streaming yield the whole reply as one chunk."""
        resp = self.complete(req)
        resp.ttft_ms = resp.latency_ms
        yield resp.text
        return resp

    def list_models(self) -> list[dict[str, Any]]:
        return []

    def new_connection(self) -> None:
        """The last call got no answer: the next one must not use the same connection."""
        drop_connections()

    def decide(self, model: str, state: Any, questions: dict[str, Any], timeout_s: float | None = None) -> Decision:
        """Ask a decision model typed questions about `state` (OpenRouter's POST /decisions)."""
        raise BadRequest(f"{self.id}: no Decisions API", self.id)

    def _complete(self, req: Request) -> Response:  # pragma: no cover - abstract
        raise NotImplementedError


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


_shared: Any = None
_shared_lock = threading.Lock()
CONNECT_S = 10.0         # a connection that isn't there after this long won't come
SLOW_CONNECT_MS = 1500   # a server that needs this long only to answer the door: the network is the slow part
_connects: collections.deque[tuple[float, float]] = collections.deque(maxlen=8)      # (when, ms) of the last new connections


def network_ms(within_s: float = 300) -> float | None:
    """How long the last new connection to a provider took: name, address and one round trip, no model. None: none lately."""
    last = _connects[-1] if _connects else None
    return last[1] if last is not None and time.monotonic() - last[0] <= within_s else None


def network_slow() -> bool:
    """Two in a row, within a minute, so one hiccup doesn't count."""
    now = time.monotonic()
    last = [ms for at, ms in list(_connects)[-2:] if now - at <= 60]
    return len(last) == 2 and min(last) >= SLOW_CONNECT_MS


NEXT_ADDRESS_S = 0.25    # so long one address may take before the next one is tried beside it (RFC 8305)


def _in_turn(infos: list[Any]) -> list[str]:
    """The addresses, IPv6 and IPv4 by turns, starting with the system's favourite."""
    first = infos[0][0] if infos else None
    a, b = ([i[4][0] for i in infos if (i[0] == first) is same] for same in (True, False))
    pairs = [x for i in range(max(len(a), len(b))) for x in (*a[i:i + 1], *b[i:i + 1])]
    return list(dict.fromkeys(pairs))


def racing_backend() -> Any:
    """Connects like a browser: a server has several addresses, and when the first doesn't answer (often IPv6 on a home network that
    only half has it) the next is tried a quarter of a second later. Python alone waits for the first to time out: 7 to 21 s on Windows."""
    import queue
    import socket

    import httpcore

    plain = httpcore.SyncBackend()

    class Racing(httpcore.NetworkBackend):
        def __init__(self) -> None:
            self._good: dict[str, str] = {}          # host -> the address that answered last

        def connect_unix_socket(self, *args: Any, **kwargs: Any) -> Any:
            return plain.connect_unix_socket(*args, **kwargs)

        def sleep(self, seconds: float) -> None:
            plain.sleep(seconds)

        def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None,
                        socket_options: Any = None) -> Any:
            t0 = time.monotonic()
            try:
                return self._connect(host, port, timeout, local_address, socket_options)
            finally:                                  # one that failed took its time as well
                if host not in ("localhost", "127.0.0.1", "::1"):
                    _connects.append((time.monotonic(), (time.monotonic() - t0) * 1000))

        def _connect(self, host: str, port: int, timeout: float | None, local_address: str | None, socket_options: Any) -> Any:
            try:
                to = _in_turn(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
            except OSError as e:
                raise httpcore.ConnectError(str(e)) from e
            to.sort(key=lambda ip: ip != self._good.get(host))          # stable: else as they came
            if len(to) < 2:
                return plain.connect_tcp(host, port, timeout, local_address, socket_options)
            done: queue.Queue[tuple[str, Any]] = queue.Queue()
            lock, over = threading.Lock(), False

            def attempt(ip: str) -> None:
                try:
                    got: Any = plain.connect_tcp(ip, port, timeout, local_address, socket_options)
                except Exception as e:  # noqa: BLE001 - raised below when no address works
                    got = e
                with lock:
                    if not over:
                        done.put((ip, got))
                        return
                if not isinstance(got, Exception):
                    got.close()                       # another address was faster

            end = time.monotonic() + timeout if timeout is not None else float("inf")
            waiting, running, error = list(to), 0, None
            try:
                while waiting or running:
                    if waiting:
                        threading.Thread(target=attempt, args=(waiting.pop(0),), name="jester-connect", daemon=True).start()
                        running += 1
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    try:
                        ip, got = done.get(timeout=min(NEXT_ADDRESS_S, left) if waiting else None if left == float("inf") else left)
                    except queue.Empty:
                        continue
                    running -= 1
                    if not isinstance(got, Exception):
                        self._good[host] = ip
                        return got
                    error = error or got
            finally:
                with lock:
                    over = True
                while not done.empty():               # two answered at the same moment
                    if not isinstance(late := done.get()[1], Exception):
                        late.close()
            raise error or httpcore.ConnectTimeout("timed out")

    return Racing()


def _race(client: Any) -> Any:
    """Connections that go through a proxy are left to the proxy."""
    try:
        client._transport._pool._network_backend = racing_backend()
    except Exception:  # noqa: BLE001 - another version of httpx: connect as it does
        import logging
        logging.getLogger(__name__).warning("connecting to one address at a time", exc_info=True)
    return client


# A local model request can contain a screenshot. Never send standard
# loopback destinations to an environment-configured HTTP proxy.
DIRECT_LOCAL = {f"all://{host}": None for host in ("localhost", "127.0.0.1", "[::1]")}


def _one_client() -> Any:
    global _shared
    with _shared_lock:
        if _shared is None:
            from http.cookiejar import CookieJar, DefaultCookiePolicy

            import httpx

            _shared = _race(httpx.Client(mounts=DIRECT_LOCAL, limits=httpx.Limits(keepalive_expiry=60.0),
                                         cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[]))))     # no cookies from anybody
        return _shared


def drop_connections() -> None:
    """The next call opens a new connection. Calls that are running keep theirs."""
    global _shared
    with _shared_lock:
        _shared = None
    _warmed.clear()


class _Client:
    """The process's one client with a time limit of its own. Speech, the models of a task and the next task then use the same
    connection: a new one costs DNS, TCP and TLS (three or four trips to the server) and, on a slow computer, a tenth of a
    second of work. It is kept for a minute; httpx alone drops it after 5 s."""

    def __init__(self, timeout_s: float) -> None:
        self.timeout_s = timeout_s

    def _call(self, name: str, *args: Any, **kwargs: Any) -> Any:
        import httpx

        t = kwargs.get("timeout", self.timeout_s)
        kwargs["timeout"] = httpx.Timeout(t, connect=min(t, CONNECT_S)) if isinstance(t, (int, float)) else t
        return getattr(_one_client(), name)(*args, **kwargs)

    def get(self, *args: Any, **kwargs: Any) -> Any:
        return self._call("get", *args, **kwargs)

    def head(self, *args: Any, **kwargs: Any) -> Any:
        return self._call("head", *args, **kwargs)

    def post(self, *args: Any, **kwargs: Any) -> Any:
        return self._call("post", *args, **kwargs)

    def stream(self, *args: Any, **kwargs: Any) -> Any:
        return self._call("stream", *args, **kwargs)


def http_client(timeout_s: float) -> Any:
    return _Client(timeout_s)


_warmed: dict[str, float] = {}


def warm(base_url: str) -> None:
    """Get the connection ready. Nothing but an empty request is sent, at most every 45 s."""
    if time.monotonic() - _warmed.get(base_url, -1e9) < 45:
        return
    _warmed[base_url] = time.monotonic()
    try:
        http_client(4).head(base_url)
    except Exception:  # noqa: BLE001 - the real request will say what is wrong
        pass


def raise_for_status(status: int, body: str, provider: str, retry_after: str | None = None) -> None:
    """Map HTTP status codes onto the error types the router understands."""
    if status < 400:
        return
    snippet = body[:300]
    if status == 429:
        raise RateLimited(f"{provider}: rate limited (429) {snippet}", provider, parse_retry_after(retry_after))
    if status in (401, 403):
        raise AuthError(f"{provider}: authentication failed ({status})", provider, status)
    if status in (400, 404, 413, 415, 422):
        raise BadRequest(f"{provider}: request rejected ({status}) {snippet}", provider, status)
    raise ProviderError(f"{provider}: server error ({status}) {snippet}", provider, status)
