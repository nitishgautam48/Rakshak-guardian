"""Optional cloud models (Groq) for the conversation on calls and SMS, with the local models as fallback.

Decision D13 (docs/PROJECT_PLAN.md section 16): off by default. LLM_PROVIDER=groq sends the conversation replies
(intent when the rules found none, answers to side questions, the web assistant chat) to Groq;
STT_PROVIDER=groq sends call answers (audio) to Groq's Whisper. Everything else stays on the laptop: fact
extraction (it needs the real UTR / UPI ID), scam analysis, embeddings.

- Text is masked before it leaves: phone numbers, UPI IDs, e-mail addresses and long digit runs (UTR,
  account, card numbers) become placeholders. Audio cannot be masked: with STT_PROVIDER=groq the caller's
  voice, including any number they say, goes to Groq.
- Any failure (no key, no internet, rate limit, timeout) falls back to Ollama / local Whisper at once, and
  the cloud is skipped for CLOUD_COOLDOWN_SECONDS, so a demo never depends on the internet.
- The API key comes from .env (GROQ_API_KEY) and is never logged.
"""

from __future__ import annotations

import io
import re
import threading
import time
import wave
from typing import Any

import httpx

from backend.ai import ollama_client
from backend.ai.ollama_client import LLMUnavailable, _remaining, parse_json_object
from backend.config import settings
from backend.utils.logging import get_logger
from backend.utils.metrics import track_llm

log = get_logger(__name__)

# ------------------------------------------------------------------ masking
_MASKS = [
    (re.compile(r"[\w.\-]{2,256}@[\w.\-]{2,64}\.[a-z]{2,}", re.I), "[email]"),
    (re.compile(r"\b[\w.\-]{2,64}@[a-z][a-z0-9]{1,20}\b", re.I), "[upi-id]"),  # name@ybl, 98xxxx@paytm
    (re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"), "[phone]"),
    (re.compile(r"(?<!\d)\d[\d\s-]{7,22}\d(?!\d)"), "[number]"),  # UTR, account, card: 9+ digits
]


def mask(text: str) -> str:
    """Personal identifiers out, meaning kept: amounts, times and words stay."""
    from backend.utils.redact import redact

    out = redact(text or "")[0]
    for rx, label in _MASKS:
        out = rx.sub(lambda m, label=label: label if sum(c.isdigit() for c in m.group(0)) >= 9 or "@" in m.group(0)
                     else m.group(0), out)  # fmt: skip
    return out


# ------------------------------------------------------------------ circuit breaker
_down_until: dict[str, float] = {}
_lock = threading.Lock()


def _available(kind: str) -> bool:
    return bool(settings.GROQ_API_KEY) and time.monotonic() >= _down_until.get(kind, 0.0)


def _failed(kind: str, exc: Exception) -> None:
    with _lock:
        _down_until[kind] = time.monotonic() + settings.CLOUD_COOLDOWN_SECONDS
    log.warning("Groq %s unavailable (%s): using the local model for %.0f s", kind, _safe(exc),
                settings.CLOUD_COOLDOWN_SECONDS)  # fmt: skip


def _safe(exc: Exception) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return text.replace(settings.GROQ_API_KEY, "***") if settings.GROQ_API_KEY else text


def _timeout() -> float:
    left = _remaining()
    limit = settings.GROQ_TIMEOUT_SECONDS
    if left is not None:  # keep about a second for the local fallback
        limit = min(limit, max(left - 1.0, 0.5))
    return limit


_http: httpx.Client | None = None


def _client() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(
            base_url=settings.GROQ_BASE_URL.rstrip("/"), timeout=httpx.Timeout(settings.GROQ_TIMEOUT_SECONDS, connect=3.0)
        )
    return _http


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}


# ------------------------------------------------------------------ chat
_no_effort: dict[str, bool] = {}


def reasoning_model(model: str) -> bool:
    """Models that think before answering (Groq: openai/gpt-oss-*, qwen/qwen3-*)."""
    name = model.lower()
    return "gpt-oss" in name or "qwen3" in name or "reason" in name


class ConversationLLM:
    """Same calls as OllamaClient.chat / chat_json: Groq when LLM_PROVIDER=groq and it answers, else Ollama.
    `model` is the Ollama model, used only by the fallback."""

    def chat(self, messages: list[dict[str, str]], model: str | None = None, json_mode: bool = False,
             temperature: float = 0.2, max_tokens: int = 900) -> str:  # fmt: skip
        if settings.LLM_PROVIDER == "groq" and settings.LLM_ENABLED and _available("llm"):
            try:
                return self._groq(messages, json_mode, temperature, max_tokens)
            except Exception as exc:
                _failed("llm", exc)
        return ollama_client.get_ollama().chat(
            messages, model=model, json_mode=json_mode, temperature=temperature, max_tokens=max_tokens
        )

    def chat_json(self, messages: list[dict[str, str]], model: str | None = None, **kw: Any) -> dict[str, Any]:
        return parse_json_object(self.chat(messages, model=model, json_mode=True, **kw))

    def _groq(self, messages: list[dict[str, str]], json_mode: bool, temperature: float, max_tokens: int) -> str:
        """One Groq chat completion. Reasoning models (gpt-oss, qwen3) think before they answer and the thinking
        counts against the token limit, so they get low effort and an extra budget on top of `max_tokens`."""
        model = settings.GROQ_MODEL
        thinks = reasoning_model(model)
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m["role"], "content": mask(m["content"])} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens + (settings.GROQ_REASONING_TOKENS if thinks else 0),
        }
        if thinks and settings.GROQ_REASONING_EFFORT and not _no_effort.get(model):
            body["reasoning_effort"] = settings.GROQ_REASONING_EFFORT
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        start = time.monotonic()
        with track_llm(f"groq:{model}", "chat"):
            resp = _client().post("/chat/completions", json=body, headers=_headers(), timeout=_timeout())
            if resp.status_code == 400 and "reasoning_effort" in body and "reasoning" in resp.text.lower():
                _no_effort[model] = True  # this model takes no effort setting: ask again without it
                body.pop("reasoning_effort")
                resp = _client().post("/chat/completions", json=body, headers=_headers(), timeout=_timeout())
            if resp.status_code >= 400:
                raise LLMUnavailable(f"HTTP {resp.status_code}: {resp.text[:200]}")
            text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
        if not text:  # e.g. the whole budget went on thinking: let the local model answer
            raise LLMUnavailable("Groq returned an empty reply")
        log.info("LLM reply by Groq (%s) in %.1f s", model, time.monotonic() - start)
        return text


_conversation = ConversationLLM()


def conversation_llm() -> ConversationLLM:
    return _conversation


# ------------------------------------------------------------------ speech-to-text
def stt_enabled() -> bool:
    return settings.STT_PROVIDER == "groq" and _available("stt")


def _wav16k(samples) -> bytes:
    import numpy as np

    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return buf.getvalue()


# Urdu is the same spoken language as Hindi but comes back in Urdu script: not accepted, it is asked again as Hindi.
LANGUAGE_NAMES = {"hi": "hi", "hindi": "hi", "en": "en", "english": "en"}


def transcribe(samples, language: str | None, prompt: str) -> tuple[list[dict], str | None]:
    """Groq Whisper on one call answer (16 kHz float samples): (segments, language heard or None when it
    was neither Hindi nor English). Raises on any failure; the caller falls back to local Whisper."""
    data: dict[str, str] = {"model": settings.GROQ_STT_MODEL, "response_format": "verbose_json", "temperature": "0"}
    if prompt:  # no hint for short answers: Whisper would copy it into an unclear "haan" / "nahi"
        data["prompt"] = prompt
    if language:
        data["language"] = language
    start = time.monotonic()
    try:
        with track_llm(f"groq:{settings.GROQ_STT_MODEL}", "stt"):
            resp = _client().post(
                "/audio/transcriptions", data=data, files={"file": ("answer.wav", _wav16k(samples), "audio/wav")},
                headers=_headers(), timeout=_timeout(),
            )  # fmt: skip
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            body = resp.json()
    except Exception as exc:
        _failed("stt", exc)
        raise
    heard = LANGUAGE_NAMES.get(str(body.get("language") or language or "").strip().lower())
    segments = body.get("segments") or [{"text": body.get("text") or "", "no_speech_prob": 0.0, "avg_logprob": -0.3}]
    log.info("speech-to-text by Groq (%s) in %.1f s", settings.GROQ_STT_MODEL, time.monotonic() - start)
    return segments, heard
