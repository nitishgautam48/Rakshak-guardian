"""The event loop: one Call task per channel in the Stasis app, plus the call-back dialer."""

from __future__ import annotations

import asyncio
from typing import Any

from backend.callcontrol.api import Api, BackendDown
from backend.callcontrol.ari import Ari
from backend.callcontrol.call import Call
from backend.callcontrol.media import Voice
from backend.config import settings
from backend.utils.logging import get_logger

log = get_logger(__name__)
POLL_SECONDS = 10


def extension_for(phone: str) -> str | None:
    """Demo number -> softphone extension (VOICE_EXTENSION_PHONES); real numbers need a SIP trunk (finals)."""
    for pair in settings.VOICE_EXTENSION_PHONES.split(","):
        ext, _, number = pair.strip().partition(":")
        if number.strip() == phone:
            return ext.strip()
    return None


class App:
    def __init__(self, ari: Ari, api: Api, voice: Voice) -> None:
        self.ari, self.api, self.voice = ari, api, voice
        self.calls: dict[str, Call] = {}
        self.transfers: dict[str, Call] = {}  # responder leg -> the caller's Call
        self.pending_callbacks: dict[str, dict[str, Any]] = {}  # originated channel -> call-back
        self.tasks: set[asyncio.Task] = set()

    def spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("call task failed: %r", task.exception())

    @staticmethod
    def channel_of(event: dict[str, Any]) -> str | None:
        if event.get("channel"):
            return event["channel"]["id"]
        for key in ("playback", "recording"):
            target = (event.get(key) or {}).get("target_uri", "")
            if target.startswith("channel:"):
                return target.split(":", 1)[1]
        return None

    async def handle(self, event: dict[str, Any]) -> None:
        kind, channel_id = event.get("type"), self.channel_of(event)
        if kind == "StasisStart":
            args = event.get("args") or []
            channel = event["channel"]
            if args and args[0] == "transfer":  # the responder answered: the caller's Call briefs and connects them
                caller = self.transfers.pop(channel_id, None)
                if caller is not None and not caller.ended:
                    self.calls[channel_id] = _Peer(self, caller)
                    caller.deliver({"type": "TransferAnswered", "peer": channel_id})
                else:
                    await self.ari.hangup(channel_id)
                return
            call = Call(self, channel)
            self.calls[channel_id] = call
            if args and args[0] == "callback":
                callback = self.pending_callbacks.pop(channel_id, None) or {"id": args[1], "script": []}
                self.spawn(call.run_callback(callback))
            else:
                self.spawn(call.run_inbound())
            return
        if kind == "ChannelDestroyed":
            callback = self.pending_callbacks.pop(channel_id, None)
            if callback is not None:  # rang out, never answered
                await self._safe_result(callback["id"], "no_answer", event.get("cause_txt"))
            caller = self.transfers.pop(channel_id, None)
            if caller is not None:
                caller.deliver({"type": "TransferFailed"})
        target = self.calls.get(channel_id) if channel_id else None
        if target is not None:
            target.deliver(event)

    async def _safe_result(self, callback_id: str, outcome: str, error: str | None = None) -> None:
        try:
            await self.api.callback_result(callback_id, outcome, error)
        except BackendDown as exc:
            log.warning("could not report call-back %s: %s", callback_id, exc)

    async def run_events(self) -> None:
        delay = 1.0
        while True:
            try:
                log.info("connecting to ARI at %s (app %s)", self.ari.url, self.ari.app)
                async for event in self.ari.events():
                    delay = 1.0
                    try:
                        await self.handle(event)
                    except Exception:
                        log.exception("ARI event %s failed", event.get("type"))
            except Exception as exc:  # Asterisk restarting: keep trying
                log.warning("ARI connection lost (%s); retrying in %.0f s", exc, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def run_callbacks(self) -> None:
        while True:
            await asyncio.sleep(POLL_SECONDS)
            try:
                for callback in await self.api.claim_callbacks():
                    await self.dial(callback)
            except BackendDown as exc:
                log.info("call-backs paused, backend unreachable: %s", exc)
            except Exception:
                log.exception("call-back loop failed")

    async def dial(self, callback: dict[str, Any]) -> None:
        ext = extension_for(callback["phone"])
        if ext is None:
            await self._safe_result(callback["id"], "failed", "no SIP trunk for this number (demo extensions only)")
            return
        try:
            channel = await self.ari.originate(
                f"PJSIP/{ext}", app_args=f"callback,{callback['id']}", caller_id='"Rakshak Guardian" <1930>'
            )
        except Exception as exc:  # e.g. the softphone is not registered
            await self._safe_result(callback["id"], "failed", f"could not dial {ext}: {exc}"[:300])
            return
        self.pending_callbacks[channel["id"]] = callback


class _Peer:
    """The responder's leg of a transfer: when it ends, the caller's call ends too."""

    def __init__(self, app: App, caller: Call) -> None:
        self.app, self.caller = app, caller

    def deliver(self, event: dict[str, Any]) -> None:
        if event.get("type") in ("StasisEnd", "ChannelDestroyed"):
            self.caller.deliver({"type": "PeerLeft"})
        elif event.get("type") in ("PlaybackFinished", "PlaybackFailed"):  # the summary played to the responder
            self.caller.deliver(event)


def _warm_up_sync() -> list[str]:
    """Load Whisper and both voices now, so the first caller does not wait 30-90 s while they load."""
    import time

    from backend.voice import stt, tts

    ready = []
    for label, load in (
        ("Speech-to-text", lambda: stt._load_phone()),
        ("Hindi voice", lambda: tts._get("hi")),
        ("English voice", lambda: tts._get("en")),
    ):
        start = time.monotonic()
        try:
            got = load()
            engine = f" ({got[0]})" if label == "Speech-to-text" and isinstance(got, tuple) else ""
            ready.append(f"{label}{engine} {time.monotonic() - start:.0f}s")
        except Exception as exc:  # calls still work: prompts are recorded, the missing part says "one moment"
            log.warning("warm-up: %s not available (%s)", label, exc)
    return ready


async def warm_up() -> None:
    if not (settings.VOICE_ENABLED and settings.CALL_PRELOAD_VOICE):
        return
    log.info("warm-up: loading the speech models (the first time can take a few minutes)")
    ready = await asyncio.to_thread(_warm_up_sync)
    from backend.voice.tts import device

    log.info("warm-up done: %s (voices on %s)", ", ".join(ready) or "nothing loaded", device())


async def main() -> None:
    ari = Ari(settings.ARI_URL, settings.ARI_USER, settings.ARI_PASSWORD, settings.ARI_APP)
    api = Api(settings.CALLCONTROL_API_URL, settings.CHANNEL_WEBHOOK_SECRET)
    app = App(ari, api, Voice(settings.VOICE_MEDIA_DIR))
    try:
        await asyncio.gather(app.run_events(), app.run_callbacks(), warm_up())
    finally:
        await ari.close()
        await api.close()
