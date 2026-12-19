"""Google Gemini generateContent adapter (native API: better image handling than the OpenAI shim)."""

from __future__ import annotations

from typing import Any

import httpx

from .base import Provider, ProviderError, Request, Response, Usage, raise_for_status


class GeminiProvider(Provider):
    kind = "gemini"

    def __init__(self, *args: Any, client: httpx.Client | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._client = client

    def _client_or_new(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout_s)
        return self._client

    def _headers(self) -> dict[str, str]:
        # Key in a header, not the URL, so it never lands in logs or tracebacks.
        return {"x-goog-api-key": self.api_key or "", "content-type": "application/json", **self.headers}

    def _complete(self, req: Request) -> Response:
        system = "\n\n".join(m.text for m in req.messages if m.role == "system")
        contents = []
        for m in req.messages:
            if m.role == "system":
                continue
            parts: list[dict[str, Any]] = [{"inline_data": {"mime_type": im.mime, "data": im.data_b64}} for im in m.images]
            if m.text:
                parts.append({"text": m.text})
            contents.append({"role": "model" if m.role == "assistant" else "user", "parts": parts})
        gen: dict[str, Any] = {"maxOutputTokens": req.max_tokens, "temperature": req.temperature}
        if req.json_mode:
            gen["responseMimeType"] = "application/json"
        body: dict[str, Any] = {"contents": contents, "generationConfig": gen}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        model = req.model if req.model.startswith("models/") else f"models/{req.model}"
        try:
            r = self._client_or_new().post(f"{self.base_url}/{model}:generateContent", headers=self._headers(),
                                           json=body, timeout=req.timeout_s)
        except httpx.TimeoutException as e:
            raise ProviderError(f"{self.id}: timed out", self.id) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.id}: connection failed ({type(e).__name__})", self.id) from e
        raise_for_status(r.status_code, r.text, self.id, r.headers.get("retry-after"))
        try:
            data = r.json()
            cands = data.get("candidates") or []
            parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        except (ValueError, KeyError, TypeError, IndexError) as e:
            raise ProviderError(f"{self.id}: unexpected response shape", self.id) from e
        if not cands:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise ProviderError(f"{self.id}: empty response ({reason})", self.id)
        u = data.get("usageMetadata") or {}
        return Response(text=text, provider=self.id, model=req.model,
                        usage=Usage(int(u.get("promptTokenCount") or 0),
                                    int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0)),
                        raw=data)

    def list_models(self) -> list[dict[str, Any]]:
        r = self._client_or_new().get(f"{self.base_url}/models", headers=self._headers(), params={"pageSize": 1000}, timeout=20)
        raise_for_status(r.status_code, r.text, self.id)
        out = []
        for m in r.json().get("models", []):
            if "generateContent" in (m.get("supportedGenerationMethods") or []):
                out.append({"id": m["name"].removeprefix("models/"), "vision": True})
        return out
