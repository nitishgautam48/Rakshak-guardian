"""Check speech-to-text the way a phone call hears it, without a phone.

    docker compose --profile voice exec callcontrol python scripts/voice_check.py

Speaks a few caller sentences (English and Hindi) with the local voices, turns them into 8 kHz telephone
audio (what Asterisk records), and runs them through the same steps as a real call: level check, clean-up,
Whisper, then the dialog rules. PASS means a caller saying this on the phone is understood. A FAIL says
which step went wrong (no voice model, Whisper missing, wrong words, wrong meaning).
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# (language, sentence, what it must mean). Hindi as \u escapes: this file stays ASCII. The test audio is made by the
# local Hindi voice, which garbles one-word lines ("haan ji."), so the yes / no lines are full sentences.
CHECKS = [
    ("en", "I lost twenty thousand rupees on UPI ten minutes ago.", "report_loss"),
    ("en", "Yes, please.", "yes"),
    (
        "hi",
        "\u092e\u0947\u0930\u0947 \u0916\u093e\u0924\u0947 \u0938\u0947 \u092c\u0940\u0938 "
        "\u0939\u091c\u093c\u093e\u0930 \u0930\u0941\u092a\u092f\u0947 \u0915\u091f \u0917\u090f\u0964",
        "report_loss",
    ),
    (
        "hi",
        "\u0939\u093e\u0901 \u091c\u0940, \u092c\u093f\u0932\u094d\u0915\u0941\u0932 \u0938\u0939\u0940 \u0939\u0948\u0964",
        "yes",
    ),
    ("hi", "\u0928\u0939\u0940\u0902, \u0915\u0941\u091b \u0928\u0939\u0940\u0902 \u0939\u0941\u0906\u0964", "no"),
]


def meaning(text: str, expected: str) -> bool:
    from backend.services.extract import answer_yes_no
    from backend.services.understand import rules

    if expected in ("yes", "no"):
        return answer_yes_no(text) is (expected == "yes")
    return rules(text).intent == expected


async def main() -> int:
    from backend.callcontrol.media import Voice, synthesize_to
    from backend.config import settings
    from backend.voice import stt

    engine = (
        f"Groq {settings.GROQ_STT_MODEL} (local fallback: {stt.phone_engine()})"
        if settings.STT_PROVIDER == "groq"
        else stt.phone_engine()
    )
    print(f"Whisper model: {settings.WHISPER_MODEL} on {settings.WHISPER_DEVICE}, engine: {engine}")
    voice, failed = Voice(settings.VOICE_MEDIA_DIR), 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, (lang, sentence, expected) in enumerate(CHECKS, 1):
            wav = Path(tmp) / f"{i}.wav"
            try:
                await asyncio.to_thread(synthesize_to, sentence, lang, wav)  # 8 kHz mono, like a call
            except Exception as exc:
                print(f"FAIL {i}: could not speak the test sentence ({exc}). Are the voices installed?")
                failed += 1
                continue
            audio = wav.read_bytes()
            _, stats = stt.phone_audio(audio)
            start = time.monotonic()
            # first answer: language detected, as on a real call
            got = await voice.transcribe(audio, None if i in (1, 3) else lang, tag=f"check-{i}")
            took = time.monotonic() - start
            ok = bool(got.text) and meaning(got.text, expected)
            failed += not ok
            print(
                f"{'PASS' if ok else 'FAIL'} {i} [{lang} -> {got.language}] {stats['seconds']:.1f} s audio at "
                f"{stats['rms_db']:.0f} dBFS, {took:.1f} s, sure {got.confidence:.2f}: {got.text!r} (must mean: {expected})"
            )
    if failed:
        print(
            f"{failed} of {len(CHECKS)} checks failed. 'unavailable' in the log above = Whisper is not installed or "
            "could not load; wrong words = try WHISPER_MODEL=medium (slower, better Hindi)."
        )
        return 1
    print("ALL VOICE CHECKS PASSED: speech on a call is heard and understood.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
