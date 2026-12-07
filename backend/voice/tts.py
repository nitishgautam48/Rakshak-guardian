"""Text-to-speech with Coqui TTS (local, open-source).

English uses a light VITS voice. Hindi uses the multilingual XTTS-v2 model (requires accepting the
Coqui Public Model License via COQUI_TOS_AGREED=1). Gujarati and Marathi have no Coqui voice, so
voice replies in those languages are returned as text only.
"""

from __future__ import annotations

import io
import re
import threading

from backend.config import settings
from backend.utils.logging import get_logger

log = get_logger(__name__)


class TTSUnavailable(Exception):
    pass


_models: dict[str, object] = {}
_lock = threading.Lock()


def tts_languages() -> set[str]:
    """English (VITS) and Hindi (XTTS-v2) are built in; others need TTS_CUSTOM_MODELS."""
    return {"en", "hi"} | set(settings.TTS_CUSTOM_MODELS)


TTS_LANGS = tts_languages()


def available() -> bool:
    """Cheap check (no model load): enabled in settings and the coqui-tts package is installed."""
    import importlib.util

    return bool(settings.VOICE_ENABLED and settings.TTS_ENABLED and importlib.util.find_spec("TTS"))


def device() -> str:
    """Where the voices run: the NVIDIA GPU when PyTorch was built for it and sees one (TTS_DEVICE=auto)."""
    wanted = (settings.TTS_DEVICE or "auto").lower()
    if wanted == "cpu":
        return "cpu"
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
    except Exception as exc:  # no PyTorch / a broken CUDA install: the CPU still works
        log.debug("GPU check failed: %s", exc)
    if wanted == "cuda":
        log.warning("TTS_DEVICE=cuda but PyTorch sees no GPU (CPU build, or no GPU access): using the CPU")
    return "cpu"


def _load(name: str, custom: dict[str, str] | None):
    try:
        from TTS.api import TTS
    except ImportError as exc:
        raise TTSUnavailable("coqui-tts is not installed (build with INSTALL_VOICE=true)") from exc
    where = device()
    log.info("Loading Coqui TTS model %s on %s", name, where)
    try:
        if custom:
            kwargs = {k: custom[k] for k in ("model_path", "config_path", "vocoder_path", "vocoder_config_path") if k in custom}
            return TTS(progress_bar=False, **kwargs).to(where)
        return TTS(name, progress_bar=False).to(where)
    except Exception as exc:
        log.exception("could not load TTS model %s", name)
        raise TTSUnavailable(f"Could not load TTS model {name}: {type(exc).__name__}: {exc}") from exc


def _get(language: str):
    if not (settings.VOICE_ENABLED and settings.TTS_ENABLED):
        raise TTSUnavailable("Text-to-speech is disabled")
    if language not in tts_languages():
        raise TTSUnavailable(f"No server voice for language '{language}' - use the device's speech synthesis")
    custom = settings.TTS_CUSTOM_MODELS.get(language)
    name = f"custom:{language}" if custom else settings.TTS_MODEL_EN if language == "en" else settings.TTS_MODEL_MULTILINGUAL
    with _lock:
        if name not in _models:
            _models[name] = _load(name, custom)
        return _models[name], name


HI_DIGITS = "\u0936\u0942\u0928\u094d\u092f \u090f\u0915 \u0926\u094b \u0924\u0940\u0928 \u091a\u093e\u0930 \u092a\u093e\u0901\u091a \u091b\u0939 \u0938\u093e\u0924 \u0906\u0920 \u0928\u094c".split()
XTTS_CHUNK = 140  # XTTS-v2 reads at most ~150 characters of Hindi at a time (longer text gets cut off)


def speakable(text: str, language: str) -> str:
    """Numbers written as words for the Hindi voice: XTTS-v2 cannot expand digits in Hindi (it fails with
    an empty error). "1930" -> digit by digit (a helpline, a case number), "12" -> "\u092c\u093e\u0930\u0939", "07:46" ->
    "\u0938\u093e\u0924 \u092c\u091c\u0915\u0930 \u091b\u093f\u092f\u093e\u0932\u0940\u0938 \u092e\u093f\u0928\u091f", "\u20b920,000" -> "\u092c\u0940\u0938 \u0939\u091c\u093c\u093e\u0930 \u0930\u0941\u092a\u092f\u0947"."""
    if language != "hi" or not re.search(r"\d", text or ""):
        return text
    from backend.services.extract import HI_NUMBERS, words

    def small(n: int) -> str:
        return HI_NUMBERS[n - 1] if 0 < n < 100 else HI_DIGITS[0]

    def clock(m: re.Match) -> str:
        hour, minute = int(m[1]), int(m[2])
        return (
            f"{small(hour)} \u092c\u091c\u0947"
            if minute == 0
            else f"{small(hour)} \u092c\u091c\u0915\u0930 {small(minute)} \u092e\u093f\u0928\u091f"
        )

    text = re.sub(r"(\d)X\b", lambda m: m[1] + " \u090f\u0915\u094d\u0938", text)  # the SMS number "1930X": "X" is said as "eks"
    text = re.sub(r"(\d)([A-Za-z])", r"\1 \2", text)
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", clock, text)
    text = re.sub(r"(?:\u20b9|\bRs\.?|\brs\.?)\s*(\d[\d,]*\d|\d)",
                  lambda m: f"{words(int(m[1].replace(',', '')), 'hi') or m[1]} \u0930\u0941\u092a\u092f\u0947", text)  # fmt: skip
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 20,000 -> 20000
    return re.sub(r"\d+", lambda m: small(int(m[0])) if len(m[0]) <= 2 else " ".join(HI_DIGITS[int(c)] for c in m[0]), text)


def chunks(text: str, limit: int = XTTS_CHUNK) -> list[str]:
    """Sentences (then clauses) packed into pieces of at most `limit` characters."""
    pieces: list[str] = []
    for sentence in re.split(r"(?<=[\u0964.!?])\s+", (text or "").strip()):
        if len(sentence) <= limit:
            pieces.append(sentence)
            continue
        part = ""
        for clause in re.split(r"(?<=[,;])\s+", sentence):
            if part and len(part) + 1 + len(clause) > limit:
                pieces.append(part)
                part = clause
            else:
                part = f"{part} {clause}".strip()
        pieces.append(part)
    out: list[str] = []
    for piece in filter(None, pieces):
        if out and len(out[-1]) + 1 + len(piece) <= limit:
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return out


def longest(text: str) -> float:
    """The longest a line can reasonably take to say (seconds): Hindi is spoken at ~12-15 characters a second."""
    return 1.0 + 0.11 * len(text)


def trim(samples, rate: int, max_seconds: float | None = None):
    """Silence off both ends (below -45 dBFS) and, if still too long, cut at `max_seconds` with a short fade."""
    import numpy as np

    x = np.asarray(samples, dtype=np.float32)
    loud = np.flatnonzero(np.abs(x) > 10 ** (-45 / 20))
    if loud.size:
        pad = int(rate * 0.05)
        x = x[max(loud[0] - pad, 0) : loud[-1] + pad]
    if max_seconds is not None and x.size > int(rate * max_seconds):
        x = x[: int(rate * max_seconds)].copy()
        fade = min(int(rate * 0.08), x.size)
        x[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    return x


def _xtts_piece(tts, part: str, kwargs: dict, rate: int):
    """XTTS-v2 sometimes keeps talking after a short line ("जी।" came out as 8 s of babble). A piece much
    longer than the text needs is made again (less random), then cut to length if it still overruns."""
    limit = longest(part)
    piece = trim(tts.tts(text=part, **kwargs), rate)
    for extra in ({"temperature": 0.3}, {}):
        if len(piece) <= rate * limit:
            break
        log.info("voice overran (%.1f s for %d characters): making it again", len(piece) / rate, len(part))
        try:
            again = trim(tts.tts(text=part, **{**kwargs, **extra}), rate)
        except TypeError:  # this model takes no sampling settings
            continue
        piece = again if len(again) < len(piece) else piece
    return trim(piece, rate, limit)


def _runs(text: str, language: str, kwargs: dict, xtts: bool):
    """(settings, text) pieces to speak in order. Hindi lines go through hindi_text: an English sentence in
    them is spoken in English by the same XTTS voice, and no Latin letters reach the Hindi voice (it
    garbled "OTP", UPI IDs and English sentences into a mix nobody could follow)."""
    if language != "hi":
        text = speakable(text, language)
        yield from ((kwargs, part) for part in (chunks(text) if xtts else [text]))
        return
    from backend.voice import hindi_text

    for lang, run in hindi_text.split_languages(text) if xtts else [("hi", text)]:
        if lang == "hi":
            run = hindi_text.for_voice(run)
        kw = {**kwargs, "language": lang} if xtts else kwargs
        yield from ((kw, part) for part in (chunks(run) if xtts else [run]) if part.strip(" ,"))


def synthesize(text: str, language: str, temperature: float | None = None) -> bytes:
    """Return WAV bytes. `temperature` (XTTS only): lower is steadier, used when a recording is made again
    because Whisper did not hear it right (scripts/generate_prompts.py)."""
    import numpy as np
    import soundfile as sf

    tts, name = _get(language)
    kwargs = {}
    xtts = False
    if name.startswith("custom:"):
        speaker = settings.TTS_CUSTOM_MODELS[language].get("speaker")
        kwargs = {"speaker": speaker} if speaker else {}
    elif "xtts" in name or "multilingual" in name:
        kwargs = {"language": language, "speaker": settings.TTS_HINDI_SPEAKER}
        if temperature is not None:
            kwargs["temperature"] = temperature
        xtts = True
    parts = [(kwargs, part) for kwargs, part in _runs(text[:1200], language, kwargs, xtts)]
    rate = getattr(getattr(tts, "synthesizer", None), "output_sample_rate", 22050) or 22050
    pause = [0.0] * int(rate * 0.15)  # a short breath between sentences
    wav: list[float] = []
    with _lock:
        for i, (kw, part) in enumerate(parts):
            try:
                piece = _xtts_piece(tts, part, kw, rate) if xtts else tts.tts(text=part, **kw)
            except Exception as exc:  # name the error type too: Coqui raises some errors without a message
                log.exception("speech synthesis failed (%s, %s): %s", name, language, part[:80])
                raise TTSUnavailable(f"Speech synthesis failed: {type(exc).__name__}: {exc}") from exc
            wav += (pause if i else []) + list(piece)
    buf = io.BytesIO()
    sf.write(buf, np.asarray(wav, dtype=np.float32), rate, format="WAV")
    return buf.getvalue()
