"""One call: ring, answer, then a spoken conversation until someone hangs up.

The backend decides what to say (call_service); this file does the telephony and makes it feel like a
person on the line:
- the caller can interrupt the voice by speaking (Asterisk TALK_DETECT) or pressing a key;
- an answer is recorded until the caller stops talking; one that sounds unfinished ("...aur", "and...")
  is listened to a little longer;
- a short "ji" / "accha" plays the moment they stop, while the reply is prepared, and long replies start
  playing after their first sentence is ready;
- Whisper decides Hindi or English from the first answer, and follows the caller if they switch later;
- a transferred caller hears a ringback tone, and the responder hears a summary before they are connected.
Keypad presses work at any point (typed digits end with #)."""

from __future__ import annotations

import asyncio
import random
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.callcontrol.api import BackendDown
from backend.callcontrol.media import Heard
from backend.config import settings
from backend.services.followup_service import voice_language, voice_text
from backend.utils.logging import get_logger
from backend.voice import hindi_text

if TYPE_CHECKING:
    from backend.callcontrol.app import App

log = get_logger(__name__)
FILLER_AFTER = 1.2  # seconds of waiting for the backend before "one moment please" (target: <= 2 s silence)
FILLER_AFTER_ACK = 2.5  # the same after a "ji": the caller already heard that we are listening
END = ("StasisEnd", "ChannelDestroyed", "ChannelHangupRequest")
ACKS = ("voice_hmm_1", "voice_hmm_2", "voice_hmm_3")
# An answer that stops on a word like this is not finished: the caller paused to think.
UNFINISHED = re.compile(
    r"(?:\b(?:aur|ki|ke|matlab|lekin|phir|fir|jaise|kyunki|kyonki|and|but|because|or|um|uh|the)|"
    r"(?<![\u0900-\u097f])(?:\u0914\u0930|\u0915\u093f|\u0915\u0947|\u092e\u0924\u0932\u092c|\u0932\u0947\u0915\u093f\u0928|\u092b\u093f\u0930|\u091c\u0948\u0938\u0947|\u0915\u094d\u092f\u094b\u0902\u0915\u093f|\u092f\u093e)|\.\.\.|\u2026)[\s,.\u0964]*$",
    re.IGNORECASE,
)
NEGATION = re.compile(r"\b(?:nahi|nahin|not|don'?t|no)\b|\u0928\u0939\u0940\u0902", re.IGNORECASE)  # "english nahi aati"
SPEAK_ENGLISH = re.compile(r"\b(?:english|angrezi|angreji)\b", re.IGNORECASE)
SPEAK_HINDI = re.compile(r"\b(?:hindi)\b|\u0939\u093f\u0902\u0926\u0940|\u0939\u093f\u0928\u094d\u0926\u0940", re.IGNORECASE)


class Hangup(Exception):
    pass


class Call:
    def __init__(self, app: App, channel: dict[str, Any]) -> None:
        self.app, self.ari, self.api, self.voice = app, app.ari, app.api, app.voice
        self.id = channel["id"]
        number = ((channel.get("caller") or {}).get("number") or "").strip()
        self.number = number or "unknown"
        self.caller = f"ext:{number}" if number.isdigit() and len(number) <= 6 else number
        self.call_id = f"ast-{self.id}"[:64]
        self.lang = "hi"
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.digits: list[str] = []
        self.ended = False
        self.answered = False
        self.detect = True  # the first answer: let Whisper tell Hindi from English
        self.talking = False  # the caller started speaking over a prompt (barge-in)
        self.talk_detect = False  # Asterisk TALK_DETECT is on: answers end when the caller stops talking
        self.answers = 0
        self.heard = Heard("", None)  # the last answer, with Whisper's confidence
        self.stopped_at: float | None = None  # when the caller stopped talking (for the turn-gap log)
        self.ack_after: float | None = None

    # ---------------------------------------------------------------- events
    def deliver(self, event: dict[str, Any]) -> None:
        if event.get("type") in END:
            self.ended = True
        self.queue.put_nowait(event)

    async def wait(
        self, match: Callable[[dict[str, Any]], bool], timeout: float | None, dtmf_breaks: bool = False,
        talk_breaks: bool = False,
    ) -> dict | None:  # fmt: skip
        """The next event that matches (None on timeout). Keypad presses on the way are kept; with
        `dtmf_breaks` a key press also ends the wait, with `talk_breaks` the caller starting to speak (barge-in)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self.ended:
                raise Hangup
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                return None
            try:
                event = await asyncio.wait_for(self.queue.get(), left)
            except TimeoutError:
                return None
            if event.get("type") in END:
                raise Hangup
            if event.get("type") == "ChannelDtmfReceived":
                self.digits.append(event.get("digit", ""))
                log.info("call %s: key %s", self.call_id, event.get("digit", "?"))
                if dtmf_breaks:
                    return event
                continue
            if event.get("type") == "ChannelTalkingStarted" and talk_breaks:
                return event
            if match(event):
                return event

    # ---------------------------------------------------------------- audio
    async def say(self, lines: list[dict[str, str]], barge_in: bool = False) -> None:
        """Play lines in order. With `barge_in` a key press or the caller speaking stops the playback, and
        the answer is recorded straight away (like interrupting a person). A long line made fresh plays
        sentence by sentence: the first part starts while the rest is still being made."""
        talk = barge_in and settings.CALL_BARGE_IN
        for line in lines:
            if barge_in and (self.digits or self.talking):
                return
            parts = self.voice.parts(line, self.lang)
            ready, maker = self._make(parts)
            try:
                for i, part in enumerate(parts):
                    if i and barge_in and (self.digits or self.talking):
                        return
                    media = await (self._media(ready[0], part) if i == 0 else ready[i])
                    pid = f"pb-{uuid.uuid4().hex[:12]}"
                    self._log_turn_gap()
                    await self._play(pid, media)
                    done = await self.wait(
                        lambda e, p=pid: e.get("type") in ("PlaybackFinished", "PlaybackFailed") and e["playback"]["id"] == p,
                        timeout=120, dtmf_breaks=barge_in, talk_breaks=talk,
                    )  # fmt: skip
                    if done is not None and done.get("type") in ("ChannelDtmfReceived", "ChannelTalkingStarted"):
                        self.talking = done.get("type") == "ChannelTalkingStarted"
                        log.info("call %s: caller %s over %s, prompt stopped", self.call_id,
                                 "spoke" if self.talking else "pressed a key", line.get("template_id"))  # fmt: skip
                        await self.ari.stop_playback(pid)
                        return
            finally:
                maker.cancel()

    def _make(self, parts: list[dict[str, Any]]) -> tuple[list[asyncio.Future], asyncio.Task]:
        """Make the parts' media one after the other (the voice model works on one at a time), each
        available as soon as it is ready."""
        loop = asyncio.get_running_loop()
        ready = [loop.create_future() for _ in parts]

        async def run() -> None:
            for part, fut in zip(parts, ready, strict=True):
                try:
                    media = await self.voice.media(part, self.lang)
                except Exception as exc:
                    if not fut.done():
                        fut.set_exception(exc)
                    continue
                if not fut.done():
                    fut.set_result(media)

        return ready, asyncio.create_task(run())

    async def _media(self, ready: asyncio.Future, line: dict[str, Any]) -> str:
        """The media for a line; if it is being spoken fresh and takes a moment (the Hindi voice on a CPU),
        say "one moment please" meanwhile instead of leaving the caller in silence."""
        done, _ = await asyncio.wait({ready}, timeout=FILLER_AFTER)
        if (
            not done
            and not self.ended
            and line.get("template_id") != "voice_one_moment"
            and self.voice.prompt_sounds_right(voice_language(self.lang), "voice_one_moment")  # never babble
        ):
            filler = f"pb-{uuid.uuid4().hex[:12]}"
            await self._play(filler, await self.voice.media(self.line("voice_one_moment"), self.lang))
            await self.wait(
                lambda e: e.get("type") in ("PlaybackFinished", "PlaybackFailed") and e["playback"]["id"] == filler, 30
            )
        return await ready

    async def _play(self, pid: str, media: str) -> None:
        """Play on the channel; a 404 means the caller has hung up meanwhile."""
        import httpx

        try:
            await self.ari.play(self.id, media, pid)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                self.ended = True
                raise Hangup from exc
            raise

    def _log_turn_gap(self) -> None:
        """How long the caller waited after they stopped talking: the "ji" and the reply (target: under ~1.5 s)."""
        if self.stopped_at is None:
            return
        gap = time.monotonic() - self.stopped_at
        ack = f"ack {self.ack_after:.1f} s, " if self.ack_after is not None else ""
        log.info("call %s: turn %d: caller stopped -> %sreply %.1f s", self.call_id, self.answers, ack, gap)
        self.stopped_at = self.ack_after = None

    async def acknowledge(self) -> None:
        """A short "ji" / "accha" (recorded prompt) right after the caller stops, like a person listening."""
        lang = "en" if self.lang == "en" else "hi"
        usable = [k for k in ACKS if self.voice.prompt_sounds_right(lang, k)]  # recorded and not babble
        if not usable:  # none: say nothing, never wait for TTS
            return
        key = random.choice(usable)  # noqa: S311 - not security
        pid = f"pb-{uuid.uuid4().hex[:12]}"
        if self.stopped_at is not None:
            self.ack_after = time.monotonic() - self.stopped_at
        await self._play(pid, f"sound:rakshak/{lang}/{key}")
        await self.wait(lambda e: e.get("type") in ("PlaybackFinished", "PlaybackFailed") and e["playback"]["id"] == pid, 5)

    def line(self, key: str, **values: Any) -> dict[str, str]:
        return {"template_id": key, "text": voice_text(key, self.lang, **values)}

    async def key(self, timeout: float = 8.0) -> str:
        if not self.digits:
            await self.wait(lambda e: False, timeout, dtmf_breaks=True)
        return self.digits.pop(0) if self.digits else ""

    async def keys_until_hash(self, first_gap: float = 1.5, gap: float = 4.0) -> str:
        """Digits typed on the keypad, ended by # (or a pause). A single key (1 = yes, 2 = no, a menu
        choice) goes through after `first_gap`; once a number is being typed, pauses up to `gap` are
        allowed. '*' alone means skip."""
        while "#" not in self.digits and self.digits != ["*"]:
            if await self.wait(lambda e: False, first_gap if len(self.digits) <= 1 else gap, dtmf_breaks=True) is None:
                break
        typed = "".join(self.digits)
        self.digits.clear()
        return typed.split("#")[0] if "#" in typed else typed

    async def listen(self) -> tuple[str, str]:
        """One answer: ("speech", text) or ("digits", typed). An answer that stops on "aur" / "matlab" / "and"
        is listened to for up to CALL_CONTINUE_SECONDS more (twice at most), and the parts are joined."""
        spoke_early, self.talking = self.talking, False
        if self.digits:
            return "digits", await self.keys_until_hash()
        texts: list[str] = []
        heard = Heard("", None, 0.0)
        confidences: list[float] = []
        wait_for_start = settings.CALL_START_SECONDS
        for attempt in range(3):
            kind, got = await self._record(wait_for_start, spoke_early and attempt == 0)
            if kind == "digits":
                return "digits", got
            self.answers += 1
            heard = await self.voice.transcribe(
                got, None if self.detect else self.lang, tag=f"{self.call_id}-{self.answers}", switchable=not self.detect
            )
            if not heard.text:
                break
            texts.append(heard.text)
            confidences.append(heard.confidence)
            if not (self.talk_detect and settings.CALL_CONTINUE_SECONDS and UNFINISHED.search(heard.text)):
                break
            log.info("call %s: answer sounds unfinished, listening on", self.call_id)
            wait_for_start = settings.CALL_CONTINUE_SECONDS
        text = " ".join(texts).strip()
        self.heard = Heard(text, heard.language, min(confidences) if confidences else 0.0, heard.language_probability)
        if text:
            self._follow_language(text, heard)
        return "speech", text

    def _follow_language(self, text: str, heard: Heard) -> None:
        """Answer in the language the caller speaks: the first answer decides, a clear switch later (three
        words or more, Whisper sure of it) or "Hindi mein boliye" / "in English please" changes it."""
        before = self.lang
        short_ask = len(text.split()) <= 6 and not NEGATION.search(text)
        if SPEAK_ENGLISH.search(text) and short_ask:
            self.lang = "en"
        elif SPEAK_HINDI.search(text) and short_ask:
            self.lang = "hi"
        elif heard.language in ("hi", "en") and (self.detect or len(text.split()) >= 3):
            # Mid-call, English replies only for real English: Hinglish or a dictated UPI ID / link
            # ("ramesh at ybl") once flipped the call to English and back, a mix the caller could not follow.
            if self.detect or heard.language == "hi" or hindi_text.looks_english(text):
                self.lang = heard.language
        self.detect = False
        if self.lang != before:
            log.info("call %s: the caller speaks %s now, answering in it", self.call_id, self.lang)

    async def _record(self, wait_for_start: float, spoke_early: bool) -> tuple[str, Any]:
        """Record until the caller stops talking: wait up to `wait_for_start` for them to start (a pause
        before answering is normal) and stop CALL_END_SILENCE_MS after they stop (Asterisk TALK_DETECT).
        Asterisk's own silence cut-off is not used with talk detection: it trims everything it judges
        silent, so a quiet line or a slow start came back as an empty recording. ("audio", wav bytes) or
        ("digits", typed) if a key was pressed instead. Without talk detection the answer ends after
        CALL_SILENCE_SECONDS of silence."""
        name = f"rk-{uuid.uuid4().hex[:16]}"
        max_silence = 0 if self.talk_detect else settings.CALL_SILENCE_SECONDS  # 0 = no Asterisk cut-off
        await self.ari.record(
            self.id, name, max_silence=max_silence, max_duration=settings.CALL_MAX_ANSWER_SECONDS, beep=settings.CALL_BEEP
        )
        started_at, speaking, stopped = time.monotonic(), spoke_early, False
        give_up = started_at + settings.CALL_MAX_ANSWER_SECONDS + 15  # Asterisk should end it before this
        self.stopped_at = None
        why = "Asterisk ended it"

        def finished(e: dict[str, Any]) -> bool:
            return e.get("type") in ("RecordingFinished", "RecordingFailed") and e["recording"]["name"] == name

        async def stop(reason: str) -> None:
            nonlocal stopped, why
            if not stopped:
                stopped, why = True, reason
                await self.ari.stop_recording(name)

        done = None
        while True:
            now = time.monotonic()
            if self.talk_detect and not speaking and not stopped:
                limit = started_at + wait_for_start  # nobody started talking: stop and look anyway
            else:
                limit = give_up if not stopped else now + 5
            event = await self.wait(
                lambda e: finished(e) or e.get("type") in ("ChannelTalkingStarted", "ChannelTalkingFinished"),
                timeout=max(limit - now, 0.05), dtmf_breaks=True,
            )  # fmt: skip
            kind = (event or {}).get("type")
            if event is None:
                if stopped:  # Asterisk did not confirm the stop in time
                    break
                await stop("no talking heard" if not speaking else "took too long")
                continue
            if kind == "ChannelDtmfReceived":
                await stop("key pressed")
                await self.ari.delete_recording(name)
                return "digits", await self.keys_until_hash()
            if kind == "ChannelTalkingStarted":
                speaking = True
                continue
            if kind == "ChannelTalkingFinished":
                # ignore an "end of talking" left over from speaking over the prompt, just before recording
                if speaking and time.monotonic() - started_at > 0.4:
                    self.stopped_at = time.monotonic() - settings.CALL_END_SILENCE_MS / 1000
                    await stop("caller stopped talking")
                continue
            done = event
            break
        if self.stopped_at is None:
            self.stopped_at = time.monotonic()
        took = time.monotonic() - started_at
        audio = b""
        if done is not None and done.get("type") == "RecordingFinished":
            try:
                audio = await self.ari.recording_file(name)
            finally:
                await self.ari.delete_recording(name)
        elif done is not None:  # RecordingFailed: Asterisk says why
            why = f"recording failed ({(done.get('recording') or {}).get('cause') or 'no cause given'})"
        log.info("call %s: recording %.1f s (%d bytes), %s%s", self.call_id, took, len(audio), why,
                 ", talking heard" if speaking else "")  # fmt: skip
        if len(audio) < 4000 and took >= 2.5:
            log.warning(
                "call %s: no audio from the phone reached Asterisk in %.1f s. The phone's sound is not arriving: "
                "check the RX counts with 'pjsip show channelstats' during a call (docs/ASTERISK_SETUP.md 4a)",
                self.call_id, took,
            )  # fmt: skip
        return "audio", audio

    # ---------------------------------------------------------------- backend
    async def backend(self, event: str, ack: bool = False, **extra: Any) -> dict[str, Any]:
        """Send an event. With `ack` a short "ji" plays at once (the caller has just spoken); if the answer
        still takes a moment, "one moment please" follows."""
        task = asyncio.create_task(self.api.event(event, self.caller, self.call_id, language=self.lang, **extra))
        wait = FILLER_AFTER
        if ack and not self.ended:
            started = time.monotonic()
            await self.acknowledge()
            wait = max(FILLER_AFTER_ACK - (time.monotonic() - started), 0.05)
        done, _ = await asyncio.wait({task}, timeout=wait)
        if not done and not self.ended:
            await self.say([self.line("voice_one_moment")])
        return await task

    # ---------------------------------------------------------------- the call
    async def run_inbound(self) -> None:
        missed = False
        try:
            await self.ari.ring(self.id)
            if settings.CALL_RING_SECONDS:
                try:
                    await self.wait(lambda e: False, settings.CALL_RING_SECONDS)
                except Hangup:
                    missed = True
                    await self.api.event("missed_call", self.caller, self.call_id)
                    return
            await self.ari.answer(self.id)
            self.answered = True
            await self.enable_talk_detect()
            await self.conversation(await self.backend("call_start"))
        except Hangup:
            pass
        except BackendDown as exc:
            log.error("backend unreachable during call %s: %s", self.call_id, exc)
            await self.offline()
        except Exception:
            log.exception("call %s failed", self.call_id)
            await self.offline()
        finally:
            await self.finish(missed)

    async def run_callback(self, callback: dict[str, Any]) -> None:
        """A call-back the backend scheduled: say its lines, then carry on talking if it ends with a question."""
        self.answered, self.lang = True, callback.get("language") or "hi"
        self.detect = False  # the call-back is in the language of the earlier call
        try:
            await self.api.callback_result(callback["id"], "answered")
            await self.enable_talk_detect()
            script = callback.get("script") or []
            await self.say(script)
            if script and script[-1].get("template_id") in (
                "voice_menu", "voice_how_help", "voice_anything_else", "voice_ask_missing",
            ):  # fmt: skip
                await self.conversation({"say": [], "expect": "speech", "hangup": False})
        except Hangup:
            pass
        except Exception:
            log.exception("call-back %s failed", self.call_id)
        finally:
            await self.finish(False)

    async def enable_talk_detect(self) -> None:
        """ChannelTalkingStarted / Finished events: barge-in, and answers that end when the caller stops."""
        try:
            value = str(settings.CALL_END_SILENCE_MS)
            if settings.CALL_TALK_THRESHOLD:  # lower = a quieter voice counts as talking (Asterisk default 256)
                value += f",{settings.CALL_TALK_THRESHOLD}"
            await self.ari.set_var(self.id, "TALK_DETECT(set)", value)
            self.talk_detect = True
        except Exception as exc:
            log.warning("talk detection unavailable (%s): answers end after %s s of silence", exc,
                        settings.CALL_SILENCE_SECONDS)  # fmt: skip

    async def conversation(self, resp: dict[str, Any]) -> None:
        silent = 0
        while not self.ended:
            expect = resp.get("expect", "none")
            await self.say(resp.get("say") or [], barge_in=expect in ("digits", "speech"))
            if resp.get("transfer"):
                await self.transfer(resp)
                return
            if resp.get("hangup") or expect == "none":
                return
            if expect == "digits":
                pressed = await self.key()
                if not pressed:
                    silent += 1
                    if silent >= 2:
                        await self.say([self.line("voice_no_input"), self.line("voice_bye")])
                        return
                    await self.say([self.line("voice_no_input")])
                resp = await self.backend("digits", digits=pressed)
            else:
                kind, value = await self.listen()
                if kind == "digits":
                    resp = await self.backend("digits", digits=value)
                else:
                    confidence = round(self.heard.confidence, 2) if value else None
                    resp = await self.backend("speech", ack=bool(value), text=value, confidence=confidence)

    async def transfer(self, resp: dict[str, Any]) -> None:
        """Connect the caller to the responder (asked for an officer, or pressed 0). The caller waits in a
        bridge with a ringback tone; the responder sees the case number as the caller ID and, on answering,
        first hears a short summary (what was reported so far), so the caller does not have to repeat it."""
        bridge = await self.ari.bridge()
        await self.ari.add_to_bridge(bridge, self.id)
        ringback = f"pb-{uuid.uuid4().hex[:12]}"
        try:
            await self.ari.play_on_bridge(bridge, "tone:ring;tonezone=in", ringback)
        except Exception as exc:  # no ringback: the caller waits in silence, as before
            log.debug("no ringback tone: %s", exc)
        brief = resp.get("brief") or None
        brief_media = asyncio.create_task(self.voice.media(brief, brief.get("language", "en"))) if brief else None
        case = resp.get("case_no")
        caller_id = f'"Case {case}" <1930>' if case else '"Rakshak caller" <1930>'
        peer, result = None, None
        try:
            peer = await self.ari.originate(
                f"PJSIP/{resp['transfer']}", app_args=f"transfer,{bridge},{self.id}", caller_id=caller_id, timeout=25
            )
            self.app.transfers[peer["id"]] = self
            result = await self.wait(lambda e: e.get("type") in ("TransferAnswered", "TransferFailed"), timeout=35)
        except Hangup:
            if brief_media:
                brief_media.cancel()
            raise
        except Exception as exc:  # the responder's softphone is not registered / unreachable
            log.warning("transfer to %s failed: %s", resp["transfer"], exc)
        if result is not None and result["type"] == "TransferAnswered":
            responder = result.get("peer") or peer["id"]
            try:
                if brief_media is not None:
                    await self._brief_responder(responder, brief_media)
                await self.ari.stop_playback(ringback)
                await self.ari.add_to_bridge(bridge, responder)
                log.info("call %s: connected to the responder", self.call_id)
                await self.wait(lambda e: e.get("type") == "PeerLeft", timeout=None)  # until either side hangs up
            except Hangup:  # the caller hung up: end the responder's leg too, it would wait in silence
                self.app.calls.pop(responder, None)
                await self.ari.hangup(responder)
                await self.ari.destroy_bridge(bridge)
                raise
            return
        if brief_media:
            brief_media.cancel()
        await self.ari.stop_playback(ringback)
        if peer is not None:
            self.app.transfers.pop(peer["id"], None)
            await self.ari.hangup(peer["id"])
        await self.ari.destroy_bridge(bridge)
        resp = await self.backend("transfer_failed")
        await self.say(resp.get("say") or [])

    async def _brief_responder(self, responder: str, brief_media: asyncio.Task) -> None:
        """Play the summary to the responder only (the caller hears the ringback meanwhile)."""
        try:
            media = await asyncio.wait_for(brief_media, 15)
            pid = f"pb-{uuid.uuid4().hex[:12]}"
            await self.ari.play(responder, media, pid)
            await self.wait(
                lambda e: (e.get("type") in ("PlaybackFinished", "PlaybackFailed") and e["playback"]["id"] == pid)
                or e.get("type") == "PeerLeft",
                timeout=60,
            )  # fmt: skip
        except Hangup:
            raise
        except Exception as exc:  # the summary is a help, not a condition: connect anyway
            log.warning("call %s: responder summary not played: %s", self.call_id, exc)

    async def offline(self) -> None:
        """The backend is down mid-call: same as the dial plan fallback - busy message, record, leave a note."""
        if self.ended or not self.answered:
            return
        try:
            await self.say([self.line("voice_service_busy")])
            name = f"rk-off-{uuid.uuid4().hex[:12]}"
            await self.ari.record(self.id, name, max_silence=3, max_duration=60)
            await self.wait(lambda e: e.get("type") in ("RecordingFinished", "RecordingFailed"), timeout=75)
        except Hangup:
            name = locals().get("name")
        if not name:
            return
        stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        spool, uid = Path(settings.VOICE_SPOOL_DIR), uuid.uuid4().hex[:10]
        try:
            audio = await self.ari.recording_file(name)
            (spool / f"{stamp}-{uid}.wav").write_bytes(audio)
            await self.ari.delete_recording(name)
        except Exception as exc:  # no recording: the caller is still called back
            log.warning("offline recording not saved: %s", exc)
        number = "".join(ch for ch in self.number if ch.isdigit() or ch == "+") or "0000"
        (spool / f"{stamp}-{uid}_{number}_{self.lang}.call").touch()

    async def finish(self, missed: bool) -> None:
        if self.answered and not missed:
            try:
                await self.api.event("hangup", self.caller, self.call_id)
            except BackendDown:
                pass
        if not self.ended:
            await self.ari.hangup(self.id)
        self.app.calls.pop(self.id, None)
