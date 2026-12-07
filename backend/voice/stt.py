"""Speech-to-text with OpenAI Whisper running locally (open-source weights, no API)."""

from __future__ import annotations

import os
import re
import tempfile
import threading
from dataclasses import dataclass

from backend.config import settings
from backend.i18n import LANGUAGES
from backend.utils.logging import get_logger

log = get_logger(__name__)

SUPPORTED = {code for code, lang in LANGUAGES.items() if lang.whisper}  # Odia: auto-detect


class STTUnavailable(Exception):
    pass


@dataclass
class Transcript:
    text: str
    language: str
    confidence: float = 1.0  # 0..1: how sure Whisper is of the words (phone answers)
    language_probability: float = 1.0


_model = None
_lock = threading.Lock()


def _load():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                if not settings.VOICE_ENABLED:
                    raise STTUnavailable("Voice features are disabled")
                try:
                    import whisper
                except ImportError as exc:
                    raise STTUnavailable("openai-whisper is not installed (build with INSTALL_VOICE=true)") from exc
                log.info("Loading Whisper model %s", settings.WHISPER_MODEL)
                _model = whisper.load_model(settings.WHISPER_MODEL, device=settings.WHISPER_DEVICE)
    return _model


def transcribe(audio: bytes, suffix: str = ".wav", language: str | None = None) -> Transcript:
    model = _load()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(audio)
        path = tmp.name
    try:
        opts = {"fp16": False, "task": "transcribe"}
        if language in SUPPORTED:
            opts["language"] = language
        with _lock:  # Whisper models are not thread-safe
            result = model.transcribe(path, **opts)
    except Exception as exc:
        raise STTUnavailable(f"Transcription failed: {exc}") from exc
    finally:
        os.unlink(path)
    detected = result.get("language") or language or "en"
    return Transcript(text=(result.get("text") or "").strip(), language=detected)


# ------------------------------------------------------------------ phone calls (8 kHz telephone audio)
# Words callers use, as a hint to the decoder (Whisper's initial prompt): Devanagari for Hindi so the
# transcript comes back in Hindi script, which the dialog rules read (backend/services/understand.py).
PHONE_HINT = {  # no "yes" / "no" in it: on an unclear answer Whisper would copy them ("nahin, nahin, ...")
    "hi": "\u092a\u0948\u0938\u0947, \u0930\u0941\u092a\u092f\u0947, \u0939\u091c\u093c\u093e\u0930, \u0932\u093e\u0916, \u0916\u093e\u0924\u093e, \u092c\u0948\u0902\u0915, UPI, UTR, OTP, PIN, \u0927\u094b\u0916\u093e, \u0936\u093f\u0915\u093e\u092f\u0924, \u092e\u0948\u0938\u0947\u091c, \u0932\u093f\u0902\u0915, \u0915\u0947\u0938\u0964",
    "en": "Money, rupees, thousand, lakh, account, bank, UPI, UTR, OTP, PIN, fraud, complaint, message, link, case.",
}
HINT_FROM_SECONDS = 2.5  # short answers ("haan", "nahi") are decoded without the hint


def phone_audio(wav: bytes) -> tuple[object, dict[str, float]]:
    """A call recording (Asterisk WAV, 8 kHz 16-bit) -> 16 kHz float samples for Whisper, with the DC
    offset removed and the level normalised (phone audio is often quiet), plus its length and loudness."""
    import io
    import wave

    import numpy as np

    with wave.open(io.BytesIO(wav)) as w:
        rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise STTUnavailable(f"unexpected recording format ({width * 8}-bit)")
    x = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    x = x - (x.mean() if x.size else 0.0)
    peak = float(np.abs(x).max()) if x.size else 0.0
    rms = float(np.sqrt(np.mean(x**2))) if x.size else 0.0
    stats = {
        "seconds": round(x.size / rate, 2) if rate else 0.0,
        "peak_db": round(float(20 * np.log10(peak)), 1) if peak > 0 else -120.0,
        "rms_db": round(float(20 * np.log10(rms)), 1) if rms > 0 else -120.0,
    }
    if peak > 0:
        x = x * min(0.9 / peak, 30.0)  # at most +30 dB, so line noise is not blown up
    if rate != 16000 and x.size:
        t_out = np.arange(int(x.size * 16000 / rate)) / 16000
        x = np.interp(t_out, np.arange(x.size) / rate, x).astype(np.float32)
    return x.astype(np.float32), stats


# The phone engine: faster-whisper (the same Whisper model run by CTranslate2, int8 on the CPU: several times
# faster), or openai-whisper when faster-whisper is not installed or its model cannot load.
_phone = None  # ("faster" | "whisper", model)
_phone_lock = threading.Lock()


def _load_phone():
    global _phone
    if _phone is None:
        with _phone_lock:
            if _phone is None:
                if not settings.VOICE_ENABLED:
                    raise STTUnavailable("Voice features are disabled")
                if settings.STT_ENGINE in ("auto", "faster"):
                    try:
                        from faster_whisper import WhisperModel

                        compute = "float16" if settings.WHISPER_DEVICE == "cuda" else "int8"
                        log.info("Loading faster-whisper %s (%s, %s)", settings.WHISPER_MODEL, settings.WHISPER_DEVICE, compute)
                        model = WhisperModel(settings.WHISPER_MODEL, device=settings.WHISPER_DEVICE, compute_type=compute,
                                             cpu_threads=min(os.cpu_count() or 4, 8))  # fmt: skip
                        _phone = ("faster", model)
                        return _phone
                    except Exception as exc:
                        if settings.STT_ENGINE == "faster":
                            raise STTUnavailable(f"faster-whisper could not load: {exc}") from exc
                        log.warning("faster-whisper not available (%s); using openai-whisper", exc)
                _phone = ("whisper", _load())
    return _phone


def phone_engine() -> str:
    return _load_phone()[0]


def _language_probs(engine: str, model, samples) -> dict[str, float]:
    if engine == "faster":
        _, _, probs = model.detect_language(audio=samples)
        return dict(probs)
    import whisper

    mel = whisper.log_mel_spectrogram(whisper.pad_or_trim(samples), n_mels=model.dims.n_mels)
    _, probs = model.detect_language(mel.to(model.device))
    return dict(probs)


def _segments(engine: str, model, samples, language: str) -> list[dict]:
    hint = PHONE_HINT[language] if len(samples) >= 16000 * HINT_FROM_SECONDS else None
    opts = {"language": language, "task": "transcribe", "condition_on_previous_text": False, "initial_prompt": hint}
    if engine == "faster":
        segments, _ = model.transcribe(
            samples, beam_size=settings.WHISPER_BEAM_SIZE, temperature=[0.0, 0.4], max_new_tokens=160,
            without_timestamps=True, vad_filter=True,  # skip the silence before and between words (bundled VAD)
            vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 300}, **opts,
        )  # fmt: skip
        return [{"text": s.text, "no_speech_prob": s.no_speech_prob, "avg_logprob": s.avg_logprob} for s in segments]
    result = model.transcribe(samples, fp16=model.device.type == "cuda", **opts)
    return result.get("segments") or [{"text": result.get("text") or "", "no_speech_prob": 0.0, "avg_logprob": -0.5}]


def transcribe_phone(samples, language: str | None, switchable: bool = False) -> Transcript:
    """Whisper on one answer from a call. `language` None: decide Hindi or English from the audio (Urdu
    counts as Hindi: the same spoken language). `switchable`: the caller may have changed language, so the
    audio is checked again and transcribed in the other language when that is clearly what was spoken.
    Segments that Whisper itself marks as "no speech" are dropped, so line noise does not come back as
    invented words ("Thank you."). The confidence (0..1) comes from Whisper's own word probabilities."""
    from backend.ai import cloud_llm

    if cloud_llm.stt_enabled():  # STT_PROVIDER=groq; any failure falls back to the local model below
        try:
            return _groq_phone(samples, language, switchable)
        except Exception as exc:
            log.debug("Groq speech-to-text failed, local Whisper instead: %s", exc)
    engine, model = _load_phone()
    probability = 1.0
    try:
        with _lock:  # Whisper models are not thread-safe
            long_enough = len(samples) >= 16000 * 1.2  # "haan" is too short to tell the language reliably
            if language not in ("hi", "en") or (switchable and long_enough):
                probs = _language_probs(engine, model, samples)
                hindi, english = probs.get("hi", 0) + probs.get("ur", 0), probs.get("en", 0)
                heard = "en" if english > hindi else "hi"
                probability = max(hindi, english) / ((hindi + english) or 1)
                if language not in ("hi", "en") or probability >= settings.CALL_SWITCH_LANGUAGE_PROB:
                    language = heard
            segments = _segments(engine, model, samples, language)
    except Exception as exc:
        raise STTUnavailable(f"Transcription failed: {type(exc).__name__}: {exc}") from exc
    return _result(segments, language, probability)


def _groq_phone(samples, language: str | None, switchable: bool) -> Transcript:
    """Groq Whisper (large-v3): the language is detected when it is not known, or may have changed; an
    answer in neither Hindi nor English is transcribed again as Hindi."""
    from backend.ai import cloud_llm

    long_enough = len(samples) >= 16000 * 1.2
    ask = None if language not in ("hi", "en") or (switchable and long_enough) else language
    hint = lambda lang: PHONE_HINT[lang] if len(samples) >= 16000 * HINT_FROM_SECONDS else ""  # noqa: E731
    segments, heard = cloud_llm.transcribe(samples, ask, hint(language if language in ("hi", "en") else "hi"))
    text = " ".join(s.get("text", "") for s in segments)
    if ask is None and (heard is None or (heard == "hi" and NOT_DEVANAGARI.search(text))):
        # detected as Urdu (Hindi speech in Urdu script), Punjabi, Nepali ...: transcribed again as Hindi
        segments, heard = cloud_llm.transcribe(samples, "hi", hint("hi"))
    return _result(segments, heard or language or "hi", 0.9 if ask is None else 1.0)


NOT_DEVANAGARI = re.compile(r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")  # Arabic / Urdu script


def _result(segments: list[dict], language: str, probability: float) -> Transcript:
    import math

    from backend.voice import hindi_text

    spoken = [s for s in segments if not (s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -0.7)]
    text, looped = collapse_loops(" ".join(s.get("text", "").strip() for s in spoken).strip())
    weights = [max(len(s.get("text", "").strip()), 1) for s in spoken]
    confidence = (
        sum(w * math.exp(min(s.get("avg_logprob", 0.0), 0.0)) for w, s in zip(weights, spoken, strict=True)) / sum(weights)
        if spoken else 0.0
    )  # fmt: skip
    if looped:  # a decoding loop: the words are doubtful, so a detail is read back before it is used
        confidence *= 0.5
    if language == "en" and hindi_text.looks_hinglish(text):
        language = "hi"  # Hindi spoken with English words ("mere account se paise kat gaye"): still Hindi
    return Transcript(text=text, language=language, confidence=round(confidence, 2),
                      language_probability=round(probability, 2))  # fmt: skip


def collapse_loops(text: str, keep: int = 2) -> tuple[str, bool]:
    """Whisper sometimes repeats one word or phrase over and over ("nahin, nahin, nahin, ..."): keep at most
    `keep` in a row. Returns (text, whether a loop was cut)."""
    words = [w for w in re.split(r"[\s,\u0964.]+", text) if w]
    out: list[str] = []
    looped = False
    for size in (1, 2, 3):  # loops of one, two or three words
        out, i = [], 0
        while i < len(words):
            unit = words[i : i + size]
            n = 1
            while words[i + n * size : i + (n + 1) * size] == unit:
                n += 1
            if n > keep and len(unit) == size:
                looped = True
                out += unit * keep
                i += n * size
            else:
                out.append(words[i])
                i += 1
        words = out
    return (" ".join(words) if looped else text), looped
