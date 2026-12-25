"""Anthropic Messages API adapter."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import httpx

from .base import Provider, ProviderError, Request, Response, Usage, http_client, raise_for_status

API_VERSION = "2023-06-01"


class AnthropicProvider(Provider):
    kind = "anthropic"

    def __init__(self, *args: Any, client: httpx.Client | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._client = client

    def _client_or_new(self) -> httpx.Client:
        if self._client is None:
            self._client = http_client(self.timeout_s)
        return self._client

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self.api_key or "", "anthropic-version": API_VERSION,
                "content-type": "application/json", **self.headers}

    def _complete(self, req: Request) -> Response:
        import httpx
        system = "\n\n".join(m.text for m in req.messages if m.role == "system")
        messages = []
        for m in req.messages:
            if m.role == "system":
                continue
            content: list[dict[str, Any]] = [
                {"type": "image", "source": {"type": "base64", "media_type": im.mime, "data": im.data_b64}}
                for im in m.images
            ]
            if m.text:
                content.append({"type": "text", "text": m.text})
            messages.append({"role": m.role, "content": content})
        body: dict[str, Any] = {"model": req.model, "max_tokens": req.max_tokens,
                                "temperature": req.temperature, "messages": messages}
        if system:
            cached = req.cache_control and any(m.cache for m in req.messages if m.role == "system")
            body["system"] = ([{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
                              if cached else system)
        try:
            r = self._client_or_new().post(f"{self.base_url}/v1/messages", headers=self._headers(),
                                           json=body, timeout=req.timeout_s)
        except httpx.TimeoutException as e:
            raise ProviderError(f"{self.id}: timed out", self.id) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.id}: connection failed ({type(e).__name__})", self.id) from e
        raise_for_status(r.status_code, r.text, self.id, r.headers.get("retry-after"))
        try:
            data = r.json()
            text = "".join(p.get("text", "") for p in data["content"] if p.get("type") == "text")
        except (ValueError, KeyError, TypeError) as e:
            raise ProviderError(f"{self.id}: unexpected response shape", self.id) from e
        u = data.get("usage") or {}
        read, wrote = int(u.get("cache_read_input_tokens") or 0), int(u.get("cache_creation_input_tokens") or 0)
        return Response(text=text, provider=self.id, model=data.get("model") or req.model,
                        usage=Usage(int(u.get("input_tokens") or 0) + read + wrote, int(u.get("output_tokens") or 0),
                                    cache_read=read, cache_write=wrote), raw=data)

    def list_models(self) -> list[dict[str, Any]]:
        r = self._client_or_new().get(f"{self.base_url}/v1/models", headers=self._headers(), timeout=20)
        raise_for_status(r.status_code, r.text, self.id)
        return [{"id": m["id"], "vision": True} for m in r.json().get("data", []) if m.get("id")]
