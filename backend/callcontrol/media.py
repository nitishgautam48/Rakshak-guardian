"""What the caller hears and what they said.

Fixed lines (no values) are played from pre-recorded prompts made once by scripts/generate_prompts.py
(<VOICE_MEDIA_DIR>/<hi|en>/<key>.wav). Lines with values (amounts, case numbers, the read-back) are
spoken with the local TTS (Coqui XTTS / VITS, backend/voice/tts.py) and converted to 8 kHz mono WAV
for Asterisk with ffmpeg, cached by text. The folder is shared with Asterisk as sounds/rakshak, so a
file <dir>/dyn/<hash>.wav is played as "sound:rakshak/dyn/<hash>". Answers are transcribed with
Whisper (backend/voice/stt.py). With no TTS available a line falls back to its pre-recorded prompt
(the fixed part) or a beep, and is logged, so a call never stalls.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

from backend.services.followup_service import _voice_lines, voice_language
from backend.utils.logging import get_logger

log = get_logger(__name__)


class Heard(NamedTuple):
    """One answer as Whisper heard it."""

    text: str
    language: str | None
    confidence: float = 1.0  # 0..1
    language_probability: float = 1.0


def to_asterisk_wav(wav: bytes, dest: Path) -> None:
    """Any WAV -> 8 kHz, mono, 16-bit PCM (what Asterisk plays without transcoding)."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is not installed")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as src:
        src.write(wav)
    tmp = dest.with_suffix(".tmp.wav")
    try:
        subprocess.run(  # noqa: S603 - fixed arguments, our own temp files
            [ffmpeg, "-y", "-loglevel", "error", "-i", src.name, "-ar", "8000", "-ac", "1", "-acodec", "pcm_s16le", str(tmp)],
            check=True, timeout=60,
        )  # fmt: skip
        os.replace(tmp, dest)
    finally:
        os.unlink(src.name)
        if tmp.exists():
            tmp.unlink()


def speech_parts(text: str, first_min: int = 20, limit: int = 140) -> list[str]:
    """Sentences packed into parts of at most `limit` characters; the first part is just the first sentence
    (joined with the next if very short), so it is ready quickly."""
    import re

    sentences = [s for s in re.split(r"(?<=[\u0964.!?])\s+", (text or "").strip()) if s]
    if len(sentences) <= 1:
        return sentences
    first = sentences.pop(0)
    while sentences and len(first) < first_min:
        first = f"{first} {sentences.pop(0)}"
    out = [first]
    for sentence in sentences:
        if len(out) > 1 and len(out[-1]) + 1 + len(sentence) <= limit:
            out[-1] = f"{out[-1]} {sentence}"
        else:
            out.append(sentence)
    return out


def synthesize_to(text: str, language: str, dest: Path) -> None:
    from backend.voice import tts

    to_asterisk_wav(tts.synthesize(text, language), dest)


# Raise when the way lines are spoken changes, so lines made before are made again (not played from dyn/).
# 2: Hindi lines without Latin letters, English sentences in them spoken in English (backend/voice/hindi_text.py).
VOICE_VERSION = 2


_warned: set[tuple[str, str]] = set()


class Voice:
    def __init__(self, media_dir: str) -> None:
        self.dir = Path(media_dir)

    def prompt(self, language: str, key: str) -> Path:
        return self.dir / language / f"{key}.wav"

    def prompt_sounds_right(self, language: str, key: str) -> bool:
        """A recorded prompt that exists and is not far longer than its words take to say. XTTS-v2 turned
        short lines ("जी।", "एक सेकंड रुकिए।") into 3-10 s of babble on a real call; such a file is never
        played (the caller hears nothing instead) until generate_prompts.py records it again."""
        import wave

        from backend.voice.tts import longest

        path = self.prompt(language, key)
        try:
            with wave.open(str(path)) as w:
                seconds = w.getnframes() / (w.getframerate() or 8000)
        except (OSError, EOFError, wave.Error):
            return False
        text = self.fixed_text(key, language) or ""
        if text and seconds > longest(text) + 0.5:
            if (language, key) not in _warned:
                _warned.add((language, key))
                log.warning("prompt %s/%s is %.1f s for %d characters (babble?): not played; record it again with "
                            "generate_prompts.py --force", language, key, seconds, len(text))  # fmt: skip
            return False
        return True

    def fixed_text(self, key: str, language: str) -> str | None:
        """The template text if `key` is a line without values (a pre-recordable prompt)."""
        text = _voice_lines(language).get(key) or _voice_lines("en").get(key)
        return text if text and "{" not in text else None

    def parts(self, line: dict[str, Any], language: str) -> list[dict[str, Any]]:
        """A long line made fresh (not a recorded prompt, not made before) in sentence-sized parts: the first
        is played while the next is still being made, so the caller hears the voice start sooner."""
        lang = voice_language(language)
        key, text = line.get("template_id") or "", line.get("text") or ""
        if key and self.fixed_text(key, lang) == text and self.prompt(lang, key).exists():
            return [line]
        if self._cached(lang, text).exists():
            return [line]
        pieces = speech_parts(text)
        if len(pieces) <= 1:
            return [line]
        return [{**line, "text": piece, "template_id": key if i == 0 else ""} for i, piece in enumerate(pieces)]

    def _cached(self, lang: str, text: str) -> Path:
        name = hashlib.sha1(f"{VOICE_VERSION}|{lang}|{text}".encode()).hexdigest()[:20]  # noqa: S324 - a cache key
        return self.dir / "dyn" / f"{name}.wav"

    async def media(self, line: dict[str, Any], language: str) -> str:
        """The ARI media URI for one spoken line."""
        lang = voice_language(language)
        key, text = line.get("template_id") or "", line.get("text") or ""
        if key and self.fixed_text(key, lang) == text and self.prompt(lang, key).exists():
            return f"sound:rakshak/{lang}/{key}"
        dest = self._cached(lang, text)
        name = dest.stem
        if not dest.exists():
            try:
                await asyncio.to_thread(synthesize_to, text, lang, dest)
            except Exception as exc:  # no TTS (models not downloaded / INSTALL_VOICE=false)
                log.warning("TTS unavailable (%s); caller hears the prompt or a beep instead of: %s", exc, text[:120])
                return f"sound:rakshak/{lang}/{key}" if key and self.prompt(lang, key).exists() else "sound:beep"
        return f"sound:rakshak/dyn/{name}"

    async def transcribe(self, wav: bytes, language: str | None, tag: str = "", switchable: bool = False) -> Heard:
        """One answer. `language` None = decide Hindi or English from the audio (the first answer of a call);
        `switchable` = the caller may have changed language. Silence is not sent to Whisper. Every answer is
        logged with its length, loudness and confidence (its words only at DEBUG), so a line that is too
        quiet shows up in the logs."""
        import time

        from backend.config import settings
        from backend.voice import stt

        if len(wav) < 4000:  # under ~0.25 s of audio: nothing said
            log.info("answer %s: no audio recorded", tag)
            return Heard("", None, 0.0)
        try:
            samples, stats = await asyncio.to_thread(stt.phone_audio, wav)
            if stats["rms_db"] < settings.CALL_SILENCE_DB:
                log.info("answer %s: %.1f s, silent (level %.0f dBFS)", tag, stats["seconds"], stats["rms_db"])
                self._keep(tag, wav, stats, "")
                return Heard("", None, 0.0)
            start = time.monotonic()
            lang = voice_language(language) if language else None
            got = await asyncio.to_thread(stt.transcribe_phone, samples, lang, switchable)
            log.info("answer %s: %.1f s, level %.0f dBFS (peak %.0f) -> %d characters (%s, sure %.2f) in %.1f s", tag,
                     stats["seconds"], stats["rms_db"], stats["peak_db"], len(got.text), got.language, got.confidence,
                     time.monotonic() - start)  # fmt: skip
            log.debug("answer %s heard: %s", tag, got.text)
            self._keep(tag, wav, stats, got.text)
            return Heard(got.text, got.language, got.confidence, got.language_probability)
        except Exception as exc:  # Whisper not installed / still loading / unreadable audio: "nothing heard"
            log.warning("speech-to-text unavailable for answer %s: %s", tag, exc)
            return Heard("", None, 0.0)

    def _keep(self, tag: str, wav: bytes, stats: dict, text: str) -> None:
        """CALL_DEBUG_RECORDINGS=true keeps each answer and what was heard, to check a phone line. It holds
        what callers said: switch it off again afterwards (privacy)."""
        from backend.config import settings

        if not settings.CALL_DEBUG_RECORDINGS:
            return
        try:
            folder = Path(settings.VOICE_SPOOL_DIR) / "debug"
            folder.mkdir(parents=True, exist_ok=True)
            name = "".join(c if c.isalnum() or c in "-_" else "_" for c in (tag or "answer"))
            (folder / f"{name}.wav").write_bytes(wav)
            (folder / f"{name}.txt").write_text(f"{stats}\n{text}\n", encoding="utf-8")
        except OSError as exc:
            log.warning("debug recording not kept: %s", exc)
