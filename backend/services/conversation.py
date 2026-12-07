"""Conversational replies shared by every channel (SMS now, calls, WhatsApp later).

Replies are channel-neutral `Reply("chat_...")` objects. SMS renders them from backend/i18n/chat/<lang>.json
(a list = variants, picked by `variant` so the same question does not get the same words every time);
calls map them to the spoken line of the same name in backend/i18n/voice (call_service.VOICE_OF). A
WhatsApp adapter would render the SMS text (it has no 2-part limit).

Side questions are answered without losing the place in a report: a fixed answer when the topic is
known (understand.TOPICS), else a short answer from the local LLM checked by the advice guardrail, else
"I can't answer that one". The report then carries on with the question it was on.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend import i18n
from backend.services import understand
from backend.services.dialog_service import Reply

CHAT_DIR = Path(i18n.__file__).resolve().parent / "chat"
SIDE_INTENTS = ("question", "help", "greet")


@lru_cache(maxsize=16)
def _chat(language: str) -> dict[str, Any]:
    path = CHAT_DIR / f"{language}.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("_meta", None)
    return data


def has_chat(language: str) -> bool:
    return bool(_chat(language))


def chat_text(key: str, language: str, variant: int = 0, **values: Any) -> tuple[str, str]:
    """(text, language used). Falls back to English when the language has no chat file."""
    lang = language if key in _chat(language) else "en"
    entry = _chat(lang)[key]
    template = entry[variant % len(entry)] if isinstance(entry, list) else entry
    return (template.format(**values) if values else template), lang


def faq(topic: str, in_report: bool) -> Reply:
    key = f"chat_faq_{topic}"
    if in_report and f"{key}_report" in _chat("en"):
        key += "_report"
    return Reply(key)


def answer(raw: str, meaning: understand.Meaning, language: str, *, in_report: bool, spoken: bool) -> list[Reply]:
    """The reply to a question: fixed answer, else the LLM's short answer, else what we can help with."""
    if meaning.topic:
        return [faq(meaning.topic, in_report)]
    text = understand.answer_question(raw, language, spoken=spoken)
    return [Reply("chat_answer", {"text": text})] if text else [Reply("chat_cant_answer")]


def side_replies(raw: str, language: str, *, in_report: bool, spoken: bool, variant: int = 0) -> list[Reply] | None:
    """Replies for a side remark inside a running dialog (a question, "help", "hello"), or None when the
    message is something else (an answer, a yes / no, a correction) and the dialog should handle it."""
    meaning = understand.rules(raw)
    if meaning.intent not in SIDE_INTENTS:
        return None
    if meaning.intent == "question":
        return answer(raw, meaning, language, in_report=in_report, spoken=spoken)
    return [Reply("chat_help" if meaning.intent == "help" else "chat_greet", {"variant": variant})]
