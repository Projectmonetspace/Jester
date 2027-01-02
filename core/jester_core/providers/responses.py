"""OpenAI's Responses API as your ChatGPT plan allows it (sign_in.py): always streamed, nothing kept there (store: false),
and without the fields that route refuses (max_output_tokens, temperature…). See developers.openai.com/siwc, "Preview limitations"."""
from __future__ import annotations

import json
import re
import time
from typing import TYPE_CHECKING, Any, Generator

if TYPE_CHECKING:
    import httpx

from .. import sign_in
from .base import AuthError, BadRequest, Message, Provider, ProviderError, RateLimited, Request, Response, Usage, http_client, raise_for_status

LIMIT = f"your ChatGPT plan's limit is reached, or the one you set for Jester: {sign_in.USAGE}"
WAIT_AFTER_LIMIT_S = 900.0


def _item(m: Message) -> dict[str, Any]:
    if m.role == "system":
        return {"role": "developer", "content": m.text}
    if not m.images:
        return {"role": m.role, "content": m.text}
    parts: list[dict[str, Any]] = [{"type": "input_text", "text": m.text}] if m.text else []
    return {"role": m.role, "content": parts + [{"type": "input_image", "image_url": f"data:{im.mime};base64,{im.data_b64}"} for im in m.images]}


class ResponsesProvider(Provider):
    kind = "responses"

    def __init__(self, *args: Any, client: httpx.Client | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._client = client
        self._without: dict[str, set[str]] = {}      # model -> what it refused: not sent again

    def _token(self) -> str:
        try:
            return sign_in.token()
        except sign_in.SignInError as e:
            again = "Sign in" in str(e) or "sign-in has ended" in str(e)
            raise (AuthError if again else ProviderError)(f"{self.id}: {e}", self.id) from None

    def _body(self, req: Request) -> dict[str, Any]:
        body: dict[str, Any] = {"model": req.model, "input": [_item(m) for m in req.messages], "store": False, "stream": True}
        no = self._without.get(req.model, set())
        if req.json_mode and "text" not in no:
            body["text"] = {"format": {"type": "json_object"}}
        want = (req.extra_body or {}).get("reasoning")
        if isinstance(want, dict) and "reasoning" not in no:
            effort = "none" if want.get("enabled") is False else str(want.get("effort") or "")
            if effort == "none" and "none" in no:
                effort = "low"
            if effort:
                body["reasoning"] = {"effort": effort}
        return body

    def _softer(self, req: Request, body: dict[str, Any], param: str) -> bool:
        """It refused a field: send it again without. False: there is nothing left to leave out."""
        no = self._without.setdefault(req.model, set())
        if "reasoning" in body and (not param or "reasoning" in param):
            no.add("none" if body["reasoning"]["effort"] == "none" else "reasoning")
            return True
        if "text" in body and (not param or param.startswith("text") or "input" in param):
            no.add("text")
            return True
        return False

    def _failed(self, err: Any) -> ProviderError:
        err = err if isinstance(err, dict) else {}
        code, text = str(err.get("code") or ""), str(err.get("message") or "")[:200]
        if code == "subscription_sharing_usage_limit_exceeded":
            return RateLimited(f"{self.id}: {LIMIT}", self.id, WAIT_AFTER_LIMIT_S)
        if code == "rate_limit_exceeded":
            return RateLimited(f"{self.id}: rate limited", self.id)
        if code == "subscription_sharing_user_not_eligible":
            return AuthError(f"{self.id}: this ChatGPT account can't be used in other apps", self.id, 403)
        if code in ("subscription_sharing_unsupported_capability", "invalid_request_error", "invalid_prompt"):
            return BadRequest(f"{self.id}: request rejected ({text})", self.id, 400)
        return ProviderError(f"{self.id}: {text or code or 'the reply ended early'}", self.id)

    def _refused(self, status: int, body: str, retry_after: str | None) -> tuple[ProviderError, str]:
        """(what it means, the field it names)."""
        try:
            err = json.loads(body).get("error")
        except (ValueError, AttributeError):
            err = None
        param = str(err.get("param") or "") if isinstance(err, dict) else ""
        if isinstance(err, dict) and str(err.get("code") or "").startswith("subscription_sharing_"):
            return self._failed(err), param
        try:
            raise_for_status(status, body, self.id, retry_after)
        except ProviderError as e:
            return e, param
        return ProviderError(f"{self.id}: server error ({status})", self.id, status), param

    def stream(self, req: Request) -> Generator[str, None, Response]:
        import httpx
        if self._client is None:
            self._client = http_client(self.timeout_s)
        t0 = time.monotonic()
        while True:
            body, text, first = self._body(req), [], None
            usage, model = Usage(), req.model
            headers = {"Content-Type": "application/json", **self.headers, "Authorization": f"Bearer {self._token()}"}
            try:
                with self._client.stream("POST", f"{self.base_url}/responses", headers=headers, json=body, timeout=req.timeout_s) as r:
                    if r.status_code >= 400:
                        r.read()
                        e, param = self._refused(r.status_code, r.text, r.headers.get("retry-after"))
                        if isinstance(e, BadRequest) and self._softer(req, body, param):
                            continue
                        raise e
                    for line in r.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        try:
                            ev = json.loads(line[5:])
                        except ValueError:
                            continue
                        kind = ev.get("type") if isinstance(ev, dict) else None
                        if kind == "response.output_text.delta" and ev.get("delta"):
                            if first is None:
                                first = (time.monotonic() - t0) * 1000
                            text.append(ev["delta"])
                            yield ev["delta"]
                        elif kind in ("response.failed", "error"):
                            raise self._failed((ev.get("response") or {}).get("error") if kind == "response.failed" else ev.get("error") or ev)
                        elif kind == "response.incomplete":
                            raise ProviderError(f"{self.id}: the reply was cut off", self.id)
                        elif kind == "response.completed":
                            done = ev.get("response") or {}
                            u = done.get("usage") or {}
                            usage = Usage(int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0), 0.0,
                                          int((u.get("output_tokens_details") or {}).get("reasoning_tokens") or 0))
                            return Response(text="".join(text), provider=self.id, model=str(done.get("model") or model), usage=usage,
                                            latency_ms=(time.monotonic() - t0) * 1000, ttft_ms=first)
                raise ProviderError(f"{self.id}: the reply ended early", self.id)     # only response.completed counts as an answer
            except httpx.TimeoutException as e:
                raise ProviderError(f"{self.id}: timed out", self.id) from e
            except httpx.HTTPError as e:
                raise ProviderError(f"{self.id}: connection failed ({type(e).__name__})", self.id) from e

    def _complete(self, req: Request) -> Response:
        gen = self.stream(req)
        while True:
            try:
                next(gen)
            except StopIteration as done:
                return done.value

    def list_models(self) -> list[dict[str, Any]]:
        if self._client is None:
            self._client = http_client(self.timeout_s)
        return models(self._client, self.base_url, self._token())


class NoList(ValueError):
    """Why there is no list of models: words for you, with OpenAI's own code, and nothing else it sent."""


def models(client: Any, base_url: str, token: str, waits: tuple[float, ...] = (0.7, 2.0)) -> list[dict[str, Any]]:
    """What this account may use, in OpenAI's own order. Asked again where waiting can help. Raises NoList."""
    import httpx
    t0 = time.monotonic()
    for wait in (*waits, None):
        if time.monotonic() - t0 > 10:
            wait = None
        try:
            r = client.get(f"{base_url}/models", headers={"Authorization": f"Bearer {token}"}, timeout=20)
        except httpx.HTTPError as e:
            if wait is None:
                raise NoList(f"OpenAI can't be reached ({type(e).__name__}). Try again in a moment.") from None
        else:
            if r.status_code < 500 or wait is None:
                break
        time.sleep(wait)
    try:
        doc = r.json()
    except ValueError:
        doc = None
    if r.status_code >= 400:
        raise NoList(_no_list(r.status_code, doc))
    rows = (doc.get("models") or doc.get("data")) if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        raise NoList("OpenAI's list of models looks different than Jester knows it. An update of Jester may be needed.")
    out = [{"id": str(m.get("slug") or m["id"]), "name": str(m.get("display_name") or m.get("slug") or m["id"]), "description": str(m.get("description") or "")}
           for m in rows if isinstance(m, dict) and (m.get("slug") or m.get("id")) and m.get("visibility", "list") == "list"]
    if not out:
        raise NoList("OpenAI offers this ChatGPT account no models for other apps.")
    return out


def _no_list(status: int, doc: Any) -> str:
    """OpenAI's refusals, as developers.openai.com/siwc lists them under "Errors and recovery"."""
    err = doc.get("error") if isinstance(doc, dict) else None
    code = str((err.get("code") if isinstance(err, dict) else err) or "")
    code = code if re.fullmatch(r"[a-z0-9_]{3,80}", code) else ""
    told = f"({status}{f', {code}' if code else ''})"
    if code == "subscription_sharing_user_not_eligible":
        return (f"OpenAI doesn't let this ChatGPT account be used in other apps {told}. It decides that by plan, workspace and its own rules; "
                "signing in again doesn't change it. Try another account, or ask OpenAI's support.")
    if code == "subscription_sharing_usage_limit_exceeded" or status == 429:
        return f"Your ChatGPT plan's limit is reached, or the one you set for Jester {told}."
    if status == 401:
        return f"OpenAI no longer accepts this sign-in {told}. Sign out and sign in again."
    if status == 403:
        return f"OpenAI refused it for this account {told}. It may not be offered for your plan, workspace or country."
    return f"OpenAI can't answer at the moment {told}. Try again in a few minutes." if status >= 500 else f"OpenAI answered with an error {told}."
