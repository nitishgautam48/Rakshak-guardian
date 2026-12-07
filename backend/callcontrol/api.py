"""The backend, seen from call control: signed call events and the call-back queue."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import Any

import httpx


class BackendDown(Exception):
    """The backend did not answer: the caller hears the busy message and is recorded for later."""


class Api:
    def __init__(self, base_url: str, secret: str) -> None:
        if not secret:
            raise RuntimeError("CHANNEL_WEBHOOK_SECRET must be set (call events are signed)")
        self.secret = secret.encode()
        self.http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=httpx.Timeout(30.0, connect=5.0))

    async def close(self) -> None:
        await self.http.aclose()

    async def _post(self, path: str, body: dict[str, Any] | None) -> dict[str, Any]:
        raw = json.dumps(body or {}).encode() if body is not None else b""
        sig = "sha256=" + hmac.new(self.secret, raw, hashlib.sha256).hexdigest()
        headers = {"X-Rakshak-Signature": sig, "Content-Type": "application/json"}
        try:
            resp = await self.http.post(path, content=raw, headers=headers)
        except httpx.HTTPError as exc:
            raise BackendDown(str(exc)) from exc
        if resp.status_code >= 400:  # whatever went wrong, the caller hears the busy message and is called back
            raise BackendDown(f"{resp.status_code} from {path}: {resp.text[:200]}")
        return resp.json()

    async def event(self, event: str, caller: str, call_id: str, **extra: Any) -> dict[str, Any]:
        body = {"event": event, "from": caller, "call_id": call_id, "event_id": f"{call_id}:{uuid.uuid4().hex[:10]}"}
        if event in ("call_start", "missed_call", "hangup"):
            body.pop("event_id")  # the backend makes these idempotent per call
        body.update({k: v for k, v in extra.items() if v is not None})
        return await self._post("/channels/voice/event", body)

    async def claim_callbacks(self) -> list[dict[str, Any]]:
        return (await self._post("/channels/voice/callbacks/claim", None))["callbacks"]

    async def callback_result(self, callback_id: str, outcome: str, error: str | None = None) -> None:
        await self._post(f"/channels/voice/callbacks/{callback_id}/result", {"outcome": outcome, "error": error})
