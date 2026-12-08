"""Voice call events (POST /channels/voice/event), docs/PROJECT_PLAN.md §6.1, §9, §10.2, §11.

Asterisk's call control (backend/callcontrol) sends one event per thing that happens on a call and plays
the returned `say` lines; the /phone page can simulate the same events. A call is a conversation, not a
menu (decision D12):
- call_start: "Namaste, automated assistant, not the police or a bank ... bataiye, kya hua?"; the caller
  just talks. Each answer comes as `speech` (Whisper) or `digits` (keypad, a backup at any point);
- free speech is read by the same understanding step as SMS (understand.py): lost money -> the guided
  report (dialog_service; consent and the read-back answered "haan" / "nahi" or 1 / 2); "is this message
  real?" -> read it out, say the link (read back, then yes / no) or hang up and forward it (Path 2: the
  verdict comes on a call-back); case status; "officer se baat" -> transfer; side questions answered
  (fixed answers, else the local LLM, guardrailed) and the report carries on; "anything else?" at the end;
- silence: asked again, then the keypad is offered, then goodbye;
- missed_call / a call that ends before anything was said -> SMS + call-back; a consented report left
  half-way is saved and followed up (followup_service.abandon).
Every event is a ChannelRequest saved before processing (idempotent on event_id). The call's stage is
read from the database, so a Redis or backend restart mid-call loses nothing.
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.ai.guardrails import is_advice_request
from backend.ai.ollama_client import llm_time_limit
from backend.models import CallMatch, ChannelRequest, Incident, User
from backend.models.enums import IncidentStatus
from backend.services import channel_service, dialog_service, extract, followup_service, situation, spoken_link
from backend.services.dialog_service import Reply
from backend.utils.logging import get_logger
from backend.utils.phone import InvalidPhone, normalize_phone
from backend.utils.redact import redact

log = get_logger(__name__)

EVENTS = ("call_start", "missed_call", "digits", "speech", "hangup", "transfer_failed")
KIND = {"call_start": "call_start", "missed_call": "missed_call", "digits": "keypad", "speech": "voice_recording",
        "hangup": "hangup", "transfer_failed": "transfer_failed"}  # fmt: skip
# hanging up after these is fine (a report left half-way is handled by followup_service.abandon instead)
FINISHED = {
    "check_message",
    "link_readback",
    "verdict",
    "status",
    "report",
    "transfer",
    "transfer_failed",
    "question",
    "bye",
    "help",
    "greet",
    "how_help",
}
VOICE_OF = {  # dialog replies (SMS templates) -> the spoken line for the same step
    "sms_advice": "voice_advice", "sms_consent_ask": "voice_consent_ask", "sms_consent_declined": "voice_consent_declined",
    "sms_q_amount": "voice_q_amount", "sms_q_time": "voice_q_time", "sms_q_utr": "voice_q_utr",
    "sms_q_scammer": "voice_q_scammer", "sms_fix": "voice_fix", "sms_danger": "voice_danger",
    "sms_refusal": "voice_refusal",
    # conversational replies (backend/services/conversation.py) -> their spoken form
    "chat_greet": "voice_greet_back", "chat_help": "voice_help", "chat_clarify": "voice_clarify",
    "chat_check_ask": "voice_forward_ask", "chat_human": "voice_human_offer", "chat_bye": "voice_bye",
    "chat_answer": "voice_answer", "chat_cant_answer": "voice_cant_answer", "chat_stopped": "voice_stopped",
    "chat_consent_again": "voice_consent_ask",
    **{f"chat_faq_{t}": f"voice_faq_{t}" for t in ("who", "money_back", "what_1930", "block", "utr", "data", "cost",
                                                   "next_steps", "next_steps_report", "police", "shared_otp",
                                                   "risk_link", "risk_remote", "risk_hacked", "risk_contact")},
    "chat_risk_money": "voice_risk_money",
    # lines that follow the caller's situation (backend/services/situation.py)
    **{f"chat_tip_{t}": f"voice_tip_{t}" for t in situation.TIPS},
    **{f"chat_sit_{k}": f"voice_sit_{k}" for k in ("calm", "on_behalf", "golden", "late")},
    **{f"chat_utr_later{a}": f"voice_utr_later{a}" for a in ("", "_phonepe", "_gpay", "_paytm")},
}  # fmt: skip


# Lines a caller may hear several times in one call, and how many wordings each has (<key>_v2, <key>_v3 in
# backend/i18n/voice/*.json): the wording changes from turn to turn, like a person's would.
VARIANTS = {"voice_no_input": 3, "voice_anything_else": 3, "voice_clarify": 2, "voice_how_help": 2, "voice_fix": 2,
            "voice_retry": 3, "voice_ack": 3, "voice_resume": 2}  # fmt: skip
_turn: ContextVar[int | None] = ContextVar("call_turn", default=None)
CLOSED = (IncidentStatus.CLOSED.value, IncidentStatus.REJECTED.value)


@dataclass
class CallOutcome:
    request: ChannelRequest
    duplicate: bool = False
    say: list[dict[str, str]] = field(default_factory=list)
    expect: str = "none"  # digits | speech (speech, or keys ending with #) | none
    hangup: bool = False
    transfer: str | None = None  # extension to connect the caller to (press 0)
    case_no: int | None = None  # shown to the responder on the transferred call
    brief: dict[str, str] | None = None  # transfer: what the responder hears before the caller is connected

    def as_dict(self) -> dict[str, Any]:
        return {"request_id": self.request.request_id, "duplicate": self.duplicate, "status": self.request.status,
                "say": self.say, "expect": self.expect, "hangup": self.hangup, "transfer": self.transfer,
                "case_no": self.case_no, "brief": self.brief}  # fmt: skip


def caller_phone(raw: str) -> str:
    """+91 number, or a softphone extension mapped to its demo number (VOICE_EXTENSION_PHONES)."""
    try:
        return normalize_phone(followup_service.extension_phone(raw) or raw)
    except InvalidPhone as exc:
        raise HTTPException(422, f"caller: {exc}") from exc


def handle_event(
    db: Session, *, event: str, caller: str, call_id: str, source: str, digits: str | None = None,
    text: str | None = None, language: str | None = None, event_id: str | None = None, confidence: float | None = None,
) -> CallOutcome:  # fmt: skip
    """`confidence` (0..1): how sure speech-to-text was; a detail heard with low confidence is read back first."""
    if event not in EVENTS:
        raise HTTPException(422, f"event must be one of {', '.join(EVENTS)}")
    phone = caller_phone(caller)
    key = event_id or (f"{event}:{call_id}" if event in ("call_start", "missed_call", "hangup") else None)
    if key:
        first = db.scalar(select(ChannelRequest).where(ChannelRequest.idempotency_key == key))
        if first:
            return CallOutcome(first, duplicate=True)
    language = followup_service.voice_language(language or _call_language(db, call_id))
    raw = (text or "").strip()[:1500]
    req = ChannelRequest(
        channel="voice", source=source, caller=phone, kind=KIND[event], text=redact(raw)[0] if raw else None,
        digits=(digits or "")[:40] or None, language_hint=language, idempotency_key=key, call_id=call_id[:64],
        status="received",
    )  # fmt: skip
    db.add(req)
    try:
        db.commit()  # persisted before any processing
    except IntegrityError:
        db.rollback()
        return CallOutcome(db.scalar(select(ChannelRequest).where(ChannelRequest.idempotency_key == key)), duplicate=True)

    out = CallOutcome(req)
    sim = source == "call_sim"
    _turn.set(req.id)  # picks the wording of repeated lines
    try:
        if sim:
            followup_service.log_call(db, phone, _log_line(event, digits, raw))
        user = db.scalar(select(User).where(User.phone == phone)) or channel_service.phone_user(db, phone, language)
        with llm_time_limit(followup_service.settings.CALL_LLM_TIMEOUT_SECONDS):  # the caller is on the line
            _route(db, out, req, user, phone, event, digits or "", raw, language, confidence)
        req.status, req.processed_at = "processed", datetime.now(UTC)
    except Exception as exc:  # the caller always hears the safety line
        log.exception("voice event %s failed", req.request_id)
        db.rollback()
        req = out.request = db.get(ChannelRequest, req.id)
        req.status, req.error = "failed", str(exc)[:300]
        out.say, out.expect, out.hangup = [_line("voice_service_busy", language)], "none", True
    if sim and out.say:
        followup_service.log_call(db, phone, "🔊 1930X: " + " ".join(s["text"] for s in out.say))
    db.commit()
    return out


def _route(
    db: Session, out: CallOutcome, req: ChannelRequest, user: User, phone: str, event: str, digits: str, raw: str,
    language: str, confidence: float | None = None,
) -> None:  # fmt: skip
    say = lambda key, **v: out.say.append(_line(key, language, **v))  # noqa: E731
    if event == "missed_call":
        req.intent = "missed_call"
        followup_service.schedule_callback(
            db, phone, "missed_call", [("voice_callback_missed", {}), ("voice_how_help", {})], language,
            delay_seconds=followup_service.settings.VOICE_CALLBACK_DELAY_SECONDS, request_id=req.id,
        )  # fmt: skip
        followup_service.send_sms(db, phone, Reply("sms_missed_call"), user.language or language)
        return
    if event == "call_start":  # "Namaste ... automated assistant ... bataiye, kya hua?" - the caller just talks
        req.intent = "call_start"
        followup_service.cancel_courtesy_callbacks(db, phone)
        known = _recent_case(db, user, phone)
        if known is not None:  # a caller we know: "we have your case 4821 - is it about that?"
            req.intent = "call_start_known"
            say("voice_hello_known", case_no=known.case_no)
        else:
            say("voice_hello")
        out.expect = "speech"
        return
    if event == "hangup":
        _hangup(db, req, phone)
        return

    if event == "transfer_failed":  # no responder answered: keep the promise with a call-back
        req.intent = "transfer_failed"
        say("voice_transfer_failed")
        out.hangup = True
        followup_service.schedule_callback(
            db, phone, "call_drop", [("voice_callback_drop", {"saved": _recap(db, phone, language)}), ("voice_how_help", {})],
            language, delay_seconds=followup_service.settings.VOICE_CALLBACK_DELAY_SECONDS, request_id=req.id,
        )  # fmt: skip
        return

    if event == "speech" and not raw.strip():  # nothing heard (or speech-to-text unavailable)
        _silence(db, out, req, phone, language)
        return
    match = _call_match(db, req.call_id)
    if event == "speech" and extract.danger(raw):
        say("voice_danger")
    if match is not None and match.status in followup_service.ACTIVE_MATCH:
        _check_message_stage(db, out, req, user, match, event, digits, raw, language)
        return
    if _in_report(db, req.call_id):
        answer = raw if event == "speech" else ("skip" if digits.startswith("*") else digits.rstrip("#"))
        _report(db, out, req, user, phone, answer, redact(answer)[0], language,
                confidence=confidence if event == "speech" else None)  # fmt: skip
        return
    if _update_waiting_case(db, out, req, user, phone, raw if event == "speech" else digits.rstrip("#"), language):
        return
    if event == "speech":
        _converse(db, out, req, user, phone, raw, language)
        return
    # the keypad still works as a backup (noisy line, speech not understood)
    choice = digits[:1]
    if choice == "2":
        _check_ask(db, out, req, phone, language)
    elif choice == "3":
        _status(db, out, req, user, phone, raw or "status", language)
    elif choice == "1":
        _report(db, out, req, user, phone, "", "", language, start=True)
    elif choice == "0":
        _transfer(db, out, req, user, phone, language)
    else:
        req.intent = "menu_repeat"
        say("voice_menu")
        out.expect = "speech"


def _converse(db: Session, out: CallOutcome, req: ChannelRequest, user: User, phone: str, raw: str, language: str) -> None:
    """Free speech outside a report: the same understanding step as SMS (understand.py), spoken replies."""
    from backend.services import conversation, understand

    say = lambda key, **v: out.say.append(_line(key, language, **v))  # noqa: E731
    meaning = understand.rules(raw)
    if _last_intent(db, req) == "call_start_known":  # "is it about case 4821, or something new?"
        yes_no = extract.answer_yes_no(raw)
        if meaning.intent == "status" or (yes_no is True and meaning.intent in ("unknown", "greet")):
            _status(db, out, req, user, phone, raw, language)
            return
        if meaning.intent == "unknown" and (yes_no is False or NEW_THING.search(raw)):
            req.intent = "how_help"
            say("voice_how_help")
            out.expect = "speech"
            return
    if meaning.intent in ("unknown", "bye") and _last_intent(db, req) == "at_risk":  # "has any money gone?"
        yes_no = extract.answer_yes_no(raw)
        if yes_no is True:
            _report(db, out, req, user, phone, "", "", language, start=True)
            return
        if yes_no is False:
            req.intent = "how_help"
            say("voice_anything_else")
            out.expect = "speech"
            return
    if meaning.intent == "unknown":
        yes_no = extract.answer_yes_no(raw)
        if yes_no is False:  # "nahi, bas" after "anything else?"
            req.intent = "bye"
            say("voice_bye")
            out.hangup = True
            return
        if yes_no is True:  # "haan" after "anything else?"
            req.intent = "how_help"
            say("voice_how_help")
            out.expect = "speech"
            return
        meaning = understand.understand(raw)  # the local LLM picks an intent when the rules found none
    req.intent = meaning.intent
    if meaning.intent == "report_loss":
        _report(db, out, req, user, phone, raw, redact(raw)[0], language, start=True)
    elif meaning.intent == "at_risk":  # urgent advice for what happened, then "has any money gone?"
        say(f"voice_faq_{meaning.topic or 'risk_contact'}")
        say("voice_risk_money")
        out.expect = "speech"
    elif meaning.intent == "check_message":
        content = channel_service.message_content(raw)
        if content:  # they read the message out already ("... bola ki KYC update karo, warna account band")
            _verdict_on_call(db, out, req, user, phone, content, language)
        else:
            _check_ask(db, out, req, phone, language)
    elif meaning.intent == "status":
        _status(db, out, req, user, phone, raw, language)
    elif meaning.intent == "human":
        _transfer(db, out, req, user, phone, language, offer=True)
    elif meaning.intent in ("bye", "stop"):
        say("voice_bye")
        out.hangup = True
    elif meaning.intent == "greet":
        say("voice_greet_back")
        out.expect = "speech"
    elif meaning.intent == "help":
        say("voice_help")
        out.expect = "speech"
    elif meaning.intent == "question":
        replies = conversation.answer(raw, meaning, language, in_report=False, spoken=True)
        out.say += _voice_lines(replies, {}, language)
        say("voice_anything_else")
        out.expect = "speech"
    elif _count(db, req.call_id, "clarify") == 0:
        req.intent = "clarify"
        say("voice_clarify")
        out.expect = "speech"
    else:  # not understood twice: offer the keypad too
        req.intent = "menu_repeat"
        say("voice_menu")
        out.expect = "speech"


def _silence(db: Session, out: CallOutcome, req: ChannelRequest, phone: str, language: str) -> None:
    """Nothing heard: ask again; the second time also offer the keypad; the third time say goodbye (a
    call that ends before anything was said gets a call-back, see _hangup)."""
    say = lambda key, **v: out.say.append(_line(key, language, **v))  # noqa: E731
    before = _trailing_silences(db, req)
    req.intent = "silence"
    if before >= 2:
        say("voice_no_input")
        say("voice_bye")
        out.hangup = True
        return
    say("voice_no_input")
    state = dialog_service.load(db, phone) if _in_report(db, req.call_id) else None
    if state and state.get("stage") in ("consent", "collect", "confirm"):
        out.say += _voice_lines(channel_service._repeat(state) or [Reply("sms_consent_ask")], state, language)
    elif before == 1:
        say("voice_menu")
    out.expect = "speech"


def _check_ask(db: Session, out: CallOutcome, req: ChannelRequest, phone: str, language: str) -> None:
    req.intent = "check_message"
    followup_service.start_match(db, phone, req, language)
    out.say.append(_line("voice_forward_ask", language))
    out.expect = "speech"


def _status(db: Session, out: CallOutcome, req: ChannelRequest, user: User, phone: str, raw: str, language: str) -> None:
    req.intent = "status"
    status_reply = channel_service.case_status(db, user, phone, raw)
    out.say.append({"template_id": status_reply.template_id, "text": channel_service.render(status_reply, language)[0]})
    out.say.append(_line("voice_anything_else", language))
    out.expect = "speech"


def _transfer(
    db: Session, out: CallOutcome, req: ChannelRequest, user: User, phone: str, language: str, offer: bool = False
) -> None:
    req.intent = "transfer"
    if offer:
        out.say.append(_line("voice_human_offer", language))
    out.transfer = followup_service.settings.RESPONDER_EXTENSION
    latest = db.scalar(
        select(Incident).where((Incident.user_id == user.id) | (Incident.phone == phone)).order_by(Incident.created_at.desc())
    )
    out.case_no = latest.case_no if latest else None
    out.brief, told = _brief(db, phone, latest)
    out.say.append(_line("voice_transfer_warm" if told else "voice_transfer", language))


def _verdict_on_call(
    db: Session, out: CallOutcome, req: ChannelRequest, user: User, phone: str, text: str, language: str
) -> None:
    """The caller read the message out (or said the link): check it now, say the verdict, send the SMS copy."""
    req.intent = "verdict"
    out.say.append(_line("voice_reading_check", language))
    analysed = channel_service.analyse(db, req, user, text, user.language or language)
    for reply in channel_service.check_message(db, req, user, text, user.language or language, analysed):
        followup_service.send_sms(db, phone, reply, user.language or language)  # the SMS copy
    for key, values in followup_service.verdict_lines(*analysed, language, text):
        out.say.append(_line(key, language, **values))
    out.say.append(_line("voice_anything_else", language))
    out.expect = "speech"


def _count(db: Session, call_id: str | None, intent: str) -> int:
    if not call_id:
        return 0
    return len(
        db.scalars(select(ChannelRequest.id).where(ChannelRequest.call_id == call_id, ChannelRequest.intent == intent)).all()
    )


def _trailing_silences(db: Session, req: ChannelRequest) -> int:
    intents = db.scalars(
        select(ChannelRequest.intent)
        .where(ChannelRequest.call_id == req.call_id, ChannelRequest.id != req.id)
        .order_by(ChannelRequest.id.desc())
    ).all()
    n = 0
    for intent in intents:
        if intent != "silence":
            break
        n += 1
    return n


def _in_report(db: Session, call_id: str | None) -> bool:
    return (
        bool(call_id)
        and db.scalar(
            select(ChannelRequest.id).where(ChannelRequest.call_id == call_id, ChannelRequest.intent == "report").limit(1)
        )
        is not None
    )


def _report(
    db: Session, out: CallOutcome, req: ChannelRequest, user: User, phone: str, raw: str, masked: str, language: str,
    start: bool = False, confidence: float | None = None,
) -> None:  # fmt: skip
    """The guided report (dialog_service), spoken: consent and the read-back by voice ("haan" / "nahi") or
    keypad 1 / 2 (D5); answers by voice (Whisper) or keypad ending with #, * to skip; side questions are
    answered and the report carries on; "rehne do" stops it; asking for an officer transfers the call. A
    report started by SMS continues here, and what the caller said first ("mere 20000 kat gaye 10 minute
    pehle") is used once they agree."""
    from backend.services import conversation, understand

    req.intent = "report"
    say = lambda key, **v: out.say.append(_line(key, language, **v))  # noqa: E731
    state = dialog_service.load(db, phone)
    if state is not None and state.get("channel") == "voice":
        state["language"] = language  # the caller may have switched between Hindi and English
    meaning = understand.rules(raw) if raw and not start else None
    if start:
        if state and state.get("stage") in ("collect", "confirm"):
            replies = channel_service._repeat(state)  # carry on with the report started by SMS
        else:
            consented = bool((user.preferences or {}).get("sms_consent"))
            state, replies = dialog_service.start(state, language=language, consented=consented, masked=masked)
            state["channel"] = "voice"
            if extract.danger(raw):
                state.setdefault("known", {})["ongoing_danger"] = True
            if consented:
                replies += dialog_service.step(db, user, state, "", "", phone, spoken=True)
    elif state is None or state.get("stage") not in ("consent", "collect", "confirm"):
        req.intent = "how_help"
        say("voice_how_help")
        out.expect = "speech"
        return
    elif meaning is not None and meaning.intent == "stop":
        dialog_service.end(db, phone, state, "stopped", channel="voice")
        say("voice_stopped")
        out.hangup = True
        return
    elif meaning is not None and meaning.intent == "human":
        dialog_service.save(db, phone, state, "voice", status="active")  # kept: the responder sees it
        _transfer(db, out, req, user, phone, language, offer=True)
        req.intent = "report"
        return
    elif state["stage"] == "consent":
        state["channel"] = "voice"
        answer = extract.answer_yes_no(raw)
        if answer is False:
            dialog_service.end(db, phone, state, "declined", channel="voice")
            say("voice_consent_declined")
            out.hangup = True
            return
        if answer is True:
            dialog_service.give_consent(db, user, state)
            replies = dialog_service.step(db, user, state, "", "", phone, spoken=True)
        else:
            side = conversation.side_replies(raw, language, in_report=True, spoken=True)
            replies = (side or []) + [Reply("sms_consent_ask")]
    elif is_advice_request(raw):
        replies = [Reply("sms_refusal"), *channel_service._repeat(state)]
    elif state["stage"] == "collect" and state.get("unsure"):  # "I heard: twenty thousand rupees. Is that right?"
        unsure = state.pop("unsure")
        yes_no = extract.answer_yes_no(raw)
        if yes_no is True:
            replies = dialog_service.step(db, user, state, unsure["raw"], unsure["masked"], phone, spoken=True)
        elif yes_no is False:
            question = followup_service.voice_text(VOICE_OF[dialog_service.QUESTION[state["asking"]]], language)
            dialog_service.save(db, phone, state, "voice", status="active")
            say("voice_heard_again", question=question)
            out.expect = "speech"
            return
        else:  # they said the detail again (or something else): take that
            replies = dialog_service.step(db, user, state, raw, masked, phone, spoken=True)
    elif _unsure_detail(state, raw, phone, confidence):
        state["unsure"] = {"raw": raw, "masked": masked}
        found = extract.facts(raw, asking=state["asking"], caller=phone)
        dialog_service.save(db, phone, state, "voice", status="active")
        say("voice_heard_check", facts=dialog_service.summary(found, language, spoken=True))
        out.expect = "speech"
        return
    else:
        state["channel"] = "voice"
        replies = dialog_service.step(db, user, state, raw, masked, phone, spoken=True)

    if state.get("stage") == "done":
        dialog_service.end(db, phone, state, "done", channel="voice")
        inc = db.get(Incident, uuid.UUID(state["incident_id"]))
        req.incident_id, out.case_no = inc.id, inc.case_no
        say("voice_case_registered", case_no=inc.case_no)
        say("voice_bye")
        out.hangup = True
        return
    dialog_service.save(db, phone, state, "voice", status="active")
    out.say += _voice_lines(replies, state, language)
    out.expect = "speech"  # spoken answers, yes / no too; keypad presses still work


def _voice_lines(replies: list[Reply], state: dict[str, Any], language: str) -> list[dict[str, str]]:
    lines = []
    for reply in replies:
        values = dict(reply.values)
        values.pop("variant", None)
        ack = values.pop("ack", None)
        if ack:  # "Okay, I have noted: twenty thousand rupees, 07:46."
            lines.append(_line("voice_ack", language, facts=dialog_service.summary(ack, language, spoken=True)))
        if reply.template_id in ("sms_retry", "chat_resume"):
            question = followup_service.voice_text(VOICE_OF[values.pop("question_key")], language)
            key = "voice_retry" if reply.template_id == "sms_retry" else "voice_resume"
            lines.append(_line(key, language, question=question))
        elif reply.template_id == "sms_readback":
            spoken = dialog_service.summary(state.get("known", {}), language, spoken=True)
            lines.append(_line("voice_readback", language, summary=spoken))
        else:
            lines.append(_line(VOICE_OF.get(reply.template_id, reply.template_id), language, **values))
    return lines


def _check_message_stage(
    db: Session, out: CallOutcome, req: ChannelRequest, user: User, match: CallMatch, event: str, digits: str, raw: str,
    language: str,
) -> None:  # fmt: skip
    """ "Check a message" on a call: read it out, say the link (read back, then yes / no), or hang up and
    forward it (Path 2: verdict on a call-back)."""
    say = lambda key, **v: out.say.append(_line(key, language, **v))  # noqa: E731
    if match.spoken_link:
        yes_no = extract.answer_yes_no(raw if event == "speech" else digits[:1])
        if yes_no is True:  # confirmed: check it now and say the verdict on this call
            url = match.spoken_link
            match.status, match.sms_request_id = "matched", req.id
            _verdict_on_call(db, out, req, user, match.phone, url, language)
            db.commit()
            return
        if yes_no is False or event == "digits":
            match.spoken_link = None
            req.intent = "link_again"
            say("voice_link_again")
            out.expect = "speech"
            db.commit()
            return
    if event == "speech":
        from backend.services import understand

        if understand.rules(raw).intent in ("bye", "stop") or extract.answer_yes_no(raw) is False:
            match.status = "expired"  # they changed their mind: no forward reminder
            req.intent = "bye"
            say("voice_bye")
            out.hangup = True
            db.commit()
            return
        if understand.rules(raw).intent == "report_loss":  # "nahi, actually mere paise kat gaye"
            match.status = "expired"
            db.commit()
            _report(db, out, req, user, match.phone, raw, redact(raw)[0], language, start=True)
            return
        link = spoken_link.convert(raw)
        if link is not None and link.shortened:
            req.intent = "link_short"
            say("voice_link_short")
            out.hangup = True
        elif link is not None:
            req.intent = "link_readback"
            match.spoken_link = link.url
            say("voice_link_readback", spelled=spoken_link.spell(link.url, language))
            out.expect = "speech"
        elif len(raw.split()) >= 6:  # they read the message out: check the words themselves
            match.status, match.sms_request_id = "matched", req.id
            _verdict_on_call(db, out, req, user, match.phone, raw, language)
        else:
            req.intent = "link_none"
            say("voice_link_none")
            out.hangup = True
        db.commit()
        return
    req.intent = "check_message"
    say("voice_forward_ask")
    out.expect = "speech"


def _hangup(db: Session, req: ChannelRequest, phone: str) -> None:
    req.intent = "hangup"
    state = dialog_service.load(db, phone)
    if state and state.get("stage") in ("collect", "confirm"):
        followup_service.abandon(db, phone, "call_drop")  # report saved, call-back, trusted contact told
        return
    intents = set(
        db.scalars(select(ChannelRequest.intent).where(ChannelRequest.call_id == req.call_id, ChannelRequest.id != req.id))
    )
    if intents & FINISHED:
        return
    language = req.language_hint or "hi"
    followup_service.schedule_callback(  # the call ended before they could tell us anything
        db, phone, "call_drop", [("voice_callback_drop", {"saved": ""}), ("voice_menu", {})], language,
        delay_seconds=followup_service.settings.VOICE_CALLBACK_DELAY_SECONDS, request_id=req.id,
    )  # fmt: skip


def _call_match(db: Session, call_id: str | None) -> CallMatch | None:
    if not call_id:
        return None
    return db.scalar(
        select(CallMatch)
        .join(ChannelRequest, ChannelRequest.id == CallMatch.call_request_id)
        .where(ChannelRequest.call_id == call_id)
        .order_by(CallMatch.id.desc())
    )


def _call_language(db: Session, call_id: str) -> str | None:
    return db.scalar(
        select(ChannelRequest.language_hint).where(ChannelRequest.call_id == call_id).order_by(ChannelRequest.id).limit(1)
    )


def _line(template_id: str, language: str, **values: Any) -> dict[str, str]:
    turn = _turn.get()
    if template_id in VARIANTS and turn and followup_service.settings.CALL_LINE_VARIANTS:
        n = turn % VARIANTS[template_id]
        template_id = template_id if n == 0 else f"{template_id}_v{n + 1}"
    return {"template_id": template_id, "text": followup_service.voice_text(template_id, language, **values)}


NEW_THING = re.compile(r"\b(?:naya|nayi|new|another|alag|doosra|dusra)\b|नया|नई|दूसरा", re.I)


def _recent_case(db: Session, user: User, phone: str) -> Incident | None:
    """The caller's open case from the last CALL_RECOGNISE_DAYS days (greeted with it), if any."""
    days = followup_service.settings.CALL_RECOGNISE_DAYS
    if not days:
        return None
    since = datetime.now(UTC) - timedelta(days=days)
    return db.scalar(
        select(Incident)
        .where((Incident.user_id == user.id) | (Incident.phone == phone), Incident.created_at >= since,
               Incident.status.notin_(CLOSED))
        .order_by(Incident.created_at.desc())
    )  # fmt: skip


def _last_intent(db: Session, req: ChannelRequest) -> str | None:
    """What happened on this call before this turn (silences skipped)."""
    return db.scalar(
        select(ChannelRequest.intent)
        .where(ChannelRequest.call_id == req.call_id, ChannelRequest.id < req.id, ChannelRequest.intent.is_not(None),
               ChannelRequest.intent != "silence")
        .order_by(ChannelRequest.id.desc())
        .limit(1)
    )  # fmt: skip


def _unsure_detail(state: dict[str, Any], raw: str, phone: str, confidence: float | None) -> bool:
    """A detail for the question being asked, heard with low confidence: read it back before using it."""
    asking = state.get("asking")
    if state.get("stage") != "collect" or not asking or confidence is None:
        return False
    if confidence >= followup_service.settings.CALL_CONFIRM_BELOW:
        return False
    found = extract.facts(raw, asking=asking, caller=phone)
    return asking in found or (asking == "scammer" and bool({"scammer_upi", "scammer_phone"} & set(found)))


def incident_known(inc: Incident) -> dict[str, Any]:
    """An incident's facts in the dialog's form (for dialog_service.summary)."""
    known = {"amount": inc.amount, "utr": inc.utr, "scammer_upi": inc.scammer_upi, "scammer_phone": inc.scammer_phone,
             "fraud_time": inc.fraud_time.isoformat() if inc.fraud_time else None}  # fmt: skip
    return {k: v for k, v in known.items() if v}


def _recap(db: Session, phone: str, language: str) -> str:
    """ " You told us: twenty thousand rupees, 10:42." for a call-back, from a report still in progress."""
    state = dialog_service.load(db, phone)
    known = (state or {}).get("known") or {}
    if not known:
        return ""
    return followup_service.voice_text("voice_recap", language, facts=dialog_service.summary(known, language, spoken=True))


def _brief(db: Session, phone: str, latest: Incident | None) -> tuple[dict[str, str], bool]:
    """What the responder hears when they pick up a transferred call (RESPONDER_LANGUAGE), and whether there
    was anything to pass on (the caller is told they will not have to repeat it)."""
    from backend import i18n

    lang = followup_service.voice_language(followup_service.settings.RESPONDER_LANGUAGE)
    state = dialog_service.load(db, phone)
    known = (state or {}).get("known") or {}
    if state and state.get("stage") in ("collect", "confirm") and known:
        brief, told = (
            followup_service.voice_text("voice_brief_report", lang, facts=dialog_service.summary(known, lang, spoken=True)),
            True,
        )
    elif latest is not None:
        facts = dialog_service.summary(incident_known(latest), lang, spoken=True)
        status = i18n.t(f"status_{latest.status}", lang)
        brief, told = (
            followup_service.voice_text("voice_brief_case", lang, case_no=latest.case_no, status=status, facts=facts),
            True,
        )
    else:
        brief, told = followup_service.voice_text("voice_brief_new", lang), False
    line = {"template_id": "voice_responder_brief", "text": followup_service.voice_text("voice_responder_brief", lang, brief=brief),
            "language": lang}  # fmt: skip
    return line, told


def _update_waiting_case(
    db: Session, out: CallOutcome, req: ChannelRequest, user: User, phone: str, text: str, language: str
) -> bool:  # fmt: skip
    """A case waiting for a detail (awaiting_info, e.g. a call-back asked for the UTR): a call answer with that
    detail updates the case, like an SMS reply does. Anything else goes on as a normal conversation."""
    from backend.services import understand

    inc = channel_service._case_waiting_for_info(db, user)
    if inc is None or not text or (text.isdigit() and len(text) < 4):  # "1" is a keypad choice, not a detail
        return False
    found = extract.facts(text, caller=phone)
    wanted = {"amount": {"amount"}, "fraud_time": {"fraud_time"}, "utr": {"utr"},
              "scammer_upi_or_phone": {"scammer_upi", "scammer_phone"}}  # fmt: skip
    missing = set().union(*(wanted.get(f, set()) for f in inc.missing_fields or []))
    if not (missing & set(found)) or understand.rules(text).intent == "report_loss":
        return False
    req.intent = "case_update"
    replies = channel_service.update_case(db, user, inc, text, redact(text)[0], phone, req)
    if replies:  # still something missing: ask for it
        out.say.append(_line("voice_case_updated", language, case_no=inc.case_no))
        out.say += _voice_lines(replies, {}, language)
    else:
        out.say.append(_line("voice_case_updated_done", language, case_no=inc.case_no))
        out.say.append(_line("voice_anything_else", language))
    out.expect = "speech"
    return True


def _log_line(event: str, digits: str | None, raw: str) -> str:
    return {
        "call_start": "📞 You called 1930",
        "missed_call": "📞 You called 1930 and hung up before it was answered",
        "digits": f"📞 You pressed {digits}",
        "speech": f"🗣 You said: “{redact(raw)[0]}”",
        "hangup": "📞 Call ended",
        "transfer_failed": "📞 No responder answered",
    }.get(event, f"📞 {event}")
