"""Write out what was said in a recorded test call, with times: to check how the voice sounded to Whisper.

    docker compose cp call.mkv callcontrol:/tmp/call.mkv
    docker compose --profile voice exec callcontrol python scripts/transcribe_recording.py /tmp/call.mkv

Any audio file ffmpeg reads (Linphone's .mkv, .wav, .mp3). The call is cut at pauses into pieces of about
30 seconds and each piece goes to Groq's Whisper (GROQ_API_KEY from .env; the audio leaves the laptop,
use only test calls) or, without a key, to the local Whisper. Printed: one line per stretch of speech with
its time, and the pauses of 3 s or more (where the caller waited for the bot, or the bot for the caller).
Garbled speech shows up as nonsense or the wrong script in the text.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RATE = 16000


def load(path: str):
    import numpy as np

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        sys.exit("ffmpeg is not installed")
    if not Path(path).is_file():
        sys.exit(f"{path} is not here: copy the recording in first (docker compose cp <file> callcontrol:{path})")
    cmd = [ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    done = subprocess.run(cmd, capture_output=True)  # noqa: S603 - a file the tester names
    if done.returncode:
        sys.exit(f"ffmpeg could not read {path}: {done.stderr.decode(errors='replace').strip()[:300]}")
    return np.frombuffer(done.stdout, dtype="<i2").astype("float32") / 32768


def pieces(x, target: float = 30.0):
    """(start, end) sample ranges of about `target` seconds, cut in the quietest 20 ms near each boundary."""
    import numpy as np

    hop = RATE // 50
    energy = np.sqrt(np.square(x[: len(x) // hop * hop].reshape(-1, hop)).mean(1))
    out, start = [], 0
    while start < len(x):
        end = start + int(target * RATE)
        if end >= len(x):
            out.append((start, len(x)))
            break
        lo, hi = (end - 5 * RATE) // hop, min((end + 5 * RATE) // hop, len(energy))
        cut = (lo + int(np.argmin(energy[lo:hi]))) * hop
        out.append((start, cut))
        start = cut
    return out


def pauses(x, longer_than: float = 3.0):
    import numpy as np

    hop = RATE // 50
    loud = 20 * np.log10(np.sqrt(np.square(x[: len(x) // hop * hop].reshape(-1, hop)).mean(1)) + 1e-9) > -40
    out, run = [], None
    for i, on in enumerate(loud):
        if not on and run is None:
            run = i
        elif on and run is not None:
            if (i - run) / 50 >= longer_than and run:
                out.append((run / 50, i / 50))
            run = None
    return out


def groq(samples) -> list[dict]:
    import httpx

    from backend.config import settings

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((samples * 32767).clip(-32768, 32767).astype("<i2").tobytes())
    resp = httpx.post(
        settings.GROQ_BASE_URL.rstrip("/") + "/audio/transcriptions",
        headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
        data={"model": settings.GROQ_STT_MODEL, "response_format": "verbose_json", "temperature": "0"},
        files={"file": ("piece.wav", buf.getvalue(), "audio/wav")},
        timeout=120,
    )
    resp.raise_for_status()
    body = resp.json()
    return [{"start": s["start"], "end": s["end"], "text": s["text"], "language": body.get("language", "")}
            for s in body.get("segments") or []]  # fmt: skip


def local(samples) -> list[dict]:
    from backend.voice import stt

    engine, model = stt._load_phone()
    if engine == "faster":
        segments, info = model.transcribe(samples, beam_size=5, vad_filter=True)
        return [{"start": s.start, "end": s.end, "text": s.text, "language": info.language} for s in segments]
    result = model.transcribe(samples)
    return [{"start": s["start"], "end": s["end"], "text": s["text"], "language": result.get("language", "")}
            for s in result.get("segments") or []]  # fmt: skip


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    from backend.config import settings

    x = load(sys.argv[1])
    use = groq if settings.GROQ_API_KEY else local
    print(f"{len(x) / RATE:.0f} s of audio, speech-to-text by {'Groq' if use is groq else 'local Whisper'}\n")
    lines = []
    for a, b in pieces(x):
        try:
            for s in use(x[a:b]):
                lines.append((a / RATE + s["start"], a / RATE + s["end"], s["language"], s["text"].strip()))
        except Exception as exc:
            print(f"  {a / RATE:6.1f} s: not transcribed ({type(exc).__name__}: {exc})")
    for start, end in pauses(x):
        lines.append((start, end, "", f"--- {end - start:.1f} s of silence ---"))
    for start, _end, lang, text in sorted(lines):
        mm, ss = divmod(start, 60)
        print(f"{int(mm):02d}:{ss:04.1f}  {lang[:7]:7}  {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
