"""Minimal async client for the Asterisk REST Interface (httpx for REST, websockets for events)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx


class Ari:
    def __init__(self, url: str, user: str, password: str, app: str) -> None:
        self.url = url.rstrip("/")
        self.app = app
        self._auth = (user, password)
        self.http = httpx.AsyncClient(base_url=f"{self.url}/ari", auth=self._auth, timeout=10.0)

    async def close(self) -> None:
        await self.http.aclose()

    async def _call(self, method: str, path: str, **params: Any) -> Any:
        clean = {k: v for k, v in params.items() if v is not None}
        resp = await self.http.request(method, path, params=clean)
        resp.raise_for_status()
        return resp.json() if resp.content else None

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        from websockets.asyncio.client import connect

        ws_url = self.url.replace("http", "ws", 1) + f"/ari/events?app={quote(self.app)}"
        user, password = self._auth
        async with connect(ws_url + f"&api_key={quote(user)}:{quote(password)}", ping_interval=20) as ws:
            async for message in ws:
                yield json.loads(message)

    # ---- channels
    async def ring(self, channel: str) -> None:
        await self._call("POST", f"/channels/{channel}/ring")

    async def answer(self, channel: str) -> None:
        await self._call("POST", f"/channels/{channel}/answer")

    async def hangup(self, channel: str) -> None:
        try:
            await self._call("DELETE", f"/channels/{channel}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:  # already gone
                raise

    async def play(self, channel: str, media: str, playback_id: str) -> None:
        await self._call("POST", f"/channels/{channel}/play/{playback_id}", media=media)

    async def stop_playback(self, playback_id: str) -> None:
        try:
            await self._call("DELETE", f"/playbacks/{playback_id}")
        except httpx.HTTPStatusError:
            pass  # finished already

    async def set_var(self, channel: str, variable: str, value: str = "") -> None:
        await self._call("POST", f"/channels/{channel}/variable", variable=variable, value=value)

    async def record(self, channel: str, name: str, max_silence: int, max_duration: int = 60, beep: bool = False) -> None:
        await self._call(
            "POST", f"/channels/{channel}/record", name=name, format="wav", beep=str(beep).lower(), ifExists="overwrite",
            maxSilenceSeconds=max_silence, maxDurationSeconds=max_duration, terminateOn="none",
        )  # fmt: skip

    async def stop_recording(self, name: str) -> None:
        try:
            await self._call("POST", f"/recordings/live/{name}/stop")
        except httpx.HTTPStatusError:
            pass

    async def recording_file(self, name: str) -> bytes:
        resp = await self.http.get(f"/recordings/stored/{name}/file")
        resp.raise_for_status()
        return resp.content

    async def delete_recording(self, name: str) -> None:
        try:
            await self._call("DELETE", f"/recordings/stored/{name}")
        except httpx.HTTPStatusError:
            pass

    async def originate(self, endpoint: str, app_args: str, caller_id: str, timeout: int = 30) -> dict[str, Any]:
        return await self._call(
            "POST", "/channels", endpoint=endpoint, app=self.app, appArgs=app_args, callerId=caller_id, timeout=timeout
        )

    # ---- bridges (press 0: caller + responder)
    async def bridge(self) -> str:
        return (await self._call("POST", "/bridges", type="mixing"))["id"]

    async def add_to_bridge(self, bridge: str, channel: str) -> None:
        await self._call("POST", f"/bridges/{bridge}/addChannel", channel=channel)

    async def play_on_bridge(self, bridge: str, media: str, playback_id: str) -> None:
        await self._call("POST", f"/bridges/{bridge}/play/{playback_id}", media=media)

    async def destroy_bridge(self, bridge: str) -> None:
        try:
            await self._call("DELETE", f"/bridges/{bridge}")
        except httpx.HTTPStatusError:
            pass
