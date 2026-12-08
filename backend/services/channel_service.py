"""Channel gateway: one pipeline for every inbound SMS (voice events: services/call_service.py).

docs/PROJECT_PLAN.md §6.1, §9, §10.1. For each message:
1. Normalise the caller and write the request row (masked text) BEFORE any processing; a repeated
   idempotency key returns the first request and does nothing else.
2. Unknown caller -> phone-only profile. Language from the script / Hinglish words.
3. Keywords: STOP, HELP, STATUS <case>, FRAUD; YES / NO while consent is pending.
4. Danger ("they are still on the call") -> "hang up, call 1930" first, whatever else happens.
5. A forwarded message while a call's "check a message" is waiting (Path 2) -> verdict SMS + call-back.
   A report in progress -> dialog_service. An open case waiting for info -> the answer updates it.
6. Anything else that looks like a message or link -> scam check (rules + links + local LLM when on)
   -> verdict SMS + a "details" link to the full explanation.
Replies use the 12-language templates, at most 2 SMS parts each. In the chat simulator replies go to
the SMS thread only; for a real SMS provider they are sent through sms_service as well.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import i18n
from backend.ai.guardrails import is_advice_request
from backend.ai.ollama_client import llm_time_limit
from backend.config import settings
from backend.models import ChannelRequest, Incident, ScamAnalysis, SmsMessage, User
from backend.models.enums import IncidentStatus
from backend.services import dialog_service, evidence, extract, incident_service, notification_service
from backend.services.audit_service import record_audit_in
from backend.services.dialog_service import Reply
from backend.utils.logging import get_logger
from backend.utils.phone import InvalidPhone, normalize_phone
from backend.utils.redact import redact

log = get_logger(__name__)

FRAUD_WORDS = ("fraud", "froud", "फ्रॉड", "फ्राड", "धोखा", "dhokha", "dhoka", "money lost", "lost money", "paise gaye",
               "paisa gaya", "पैसे गए", "पैसे चले गए", "scam hua", "report fraud")  # fmt: skip
# Whole words only: a UPI ID like "fraud.er@ybl" or a link must not start a new report.
FRAUD_RE = re.compile(r"(?<![\w.@/-])(" + "|".join(map(re.escape, FRAUD_WORDS)) + r")(?![\w.@/-])")
STOP_WORDS = {"stop", "stopall", "unsubscribe", "रोकें", "बंद"}
HELP_WORDS = {"help", "menu", "start", "?"}  # "hi" / "namaste" are greetings now (understand.py)
STATUS_WORD = re.compile(r"^\s*(status|stat|स्थिति|स्टेटस)\s*#?\s*(\d{1,7})?\s*$", re.IGNORECASE)
LINKISH = re.compile(r"https?://|www\.|\b[\w-]+\.(com|in|co|xyz|top|info|link|ly|me|net|org|site|online)\b|@[a-z]{2,}", re.I)
SCRIPTS = (
    ("gu", "઀", "૿"), ("pa", "਀", "੿"), ("or", "଀", "୿"), ("ta", "஀", "௿"),
    ("te", "ఀ", "౿"), ("kn", "ಀ", "೿"), ("ml", "ഀ", "ൿ"),
)  # fmt: skip
HINGLISH = {"hai", "nahi", "nahin", "paise", "paisa", "mera", "meri", "mere", "gaye", "gaya", "kya", "kar", "karo",
            "ko", "bhai", "haan", "abhi", "pehle", "hua", "kaise", "kyun", "aap", "mujhe", "maine", "liya", "diya"}  # fmt: skip
MARATHI = ("आहे", "माझे", "माझा", "झाले", "गेले", "नाही", "काय")
PUNCT = {"hi": "।", "bn": "।", "as": "।", "pa": "।", "or": "।"}


@dataclass
class Outcome:
    request: ChannelRequest
    duplicate: bool = False
    replies: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ language
def detect_language(text: str, fallback: str | None) -> tuple[str, bool]:
    """(language, confident). Non-Latin scripts and Hinglish are confident; plain English is not, so a
    Hindi speaker who forwards an English scam SMS still gets replies in Hindi."""
    t = text or ""
    if re.search("[ऀ-ॿ]", t):
        return ("mr" if any(w in t for w in MARATHI) else "hi"), True
    if re.search("[ঀ-৿]", t):
        return ("as" if re.search("[ৰৱ]", t) else "bn"), True
    for code, lo, hi in SCRIPTS:
        if re.search(f"[{lo}-{hi}]", t):
            return code, True
    words = set(re.findall(r"[a-z]+", t.lower()))
    if len(words & HINGLISH) >= 2:
        return "hi", True
    return (fallback or "en"), False


# ------------------------------------------------------------------ rendering and delivery
def render_chat(reply: Reply, language: str) -> tuple[str, str]:
    """A conversational reply (backend/i18n/chat). Languages without a chat file get the English text
    translated by the local LLM when it answers in time, else English."""
    from backend.services import conversation

    values = dict(reply.values)
    variant = int(values.pop("variant", 0) or 0)
    if "question_key" in values:
        values["question"] = i18n.t(values.pop("question_key"), language)
    text, lang = conversation.chat_text(reply.template_id, language, variant, **values)
    if lang != language and language != "en":
        translated = translate(text, language, max_chars=200)
        if translated:
            text, lang = translated, language
    length, limit = notification_service.sms_length(text)
    if length > limit:
        text = text[: limit - 3].rstrip() + "..."
    return text, lang


def render_all(reply: Reply, language: str) -> list[str]:
    """The SMS text(s) for one reply. "Got it: Rs 20,000 (twenty thousand), 05 Dec 19:31 IST." goes before
    the line (§9); when both do not fit in one 2-part SMS (a Hindi tip is near the limit), it is sent as its
    own SMS first, so it is never dropped."""
    values = dict(reply.values)
    ack = values.pop("ack", None)
    text, lang = render(Reply(reply.template_id, values), language)
    if not ack:
        return [text]
    facts = dialog_service.summary(ack, lang) if isinstance(ack, dict) else str(ack)
    noted = i18n.t("sms_ack", lang, facts=facts)
    with_ack = f"{noted} {text}"
    length, limit = notification_service.sms_length(with_ack)
    return [with_ack] if length <= limit else [noted, text]


def render(reply: Reply, language: str) -> tuple[str, str]:
    """One SMS text for a reply (an "ack" in it is added by render_all)."""
    values = dict(reply.values)
    values.pop("ack", None)
    if reply.template_id.startswith("chat_"):
        return render_chat(Reply(reply.template_id, values), language)
    if reply.template_id == "sms_retry":
        values["question"] = i18n.t(values.pop("question_key"), language)
    if reply.template_id == "sms_status":
        values["status"] = values.get("status", "")
    return notification_service.render(reply.template_id, language, **values)


def _parts(text: str) -> tuple[str, int]:
    length, limit = notification_service.sms_length(text)
    gsm = limit == 306
    single, multi = (160, 153) if gsm else (70, 67)
    parts = 1 if length <= single else -(-length // multi)
    return ("gsm7" if gsm else "ucs2"), parts


def record_sms(
    db: Session, phone: str, direction: str, text: str, template_id: str | None = None, request_id: int | None = None
) -> SmsMessage:
    encoding, parts = _parts(text)
    msg = SmsMessage(phone=phone, direction=direction, text=text, encoding=encoding, parts=parts, template_id=template_id, request_id=request_id)  # fmt: skip
    db.add(msg)
    db.flush()
    return msg


def deliver(db: Session, phone: str, replies: list[Reply], language: str, request: ChannelRequest) -> list[str]:
    texts = []
    for reply in replies:
        for text in render_all(reply, language):
            texts.append(text)
            if request.source == "chat_sim":
                record_sms(db, phone, "out", text, reply.template_id, request.id)
            else:  # a real SMS provider: sms_service sends it and logs it in the thread
                from backend.services import sms_service

                sms_service.send_sms(phone, text, reply.template_id)
    db.commit()
    return texts


# ------------------------------------------------------------------ profiles
def phone_user(db: Session, phone: str, language: str) -> User:
    """The account for this number: an existing user, or a new phone-only profile (no email, no password)."""
    user = db.scalar(select(User).where(User.phone == phone))
    if user is None:
        user = User(name="SMS user", phone=phone, auth_provider="sms", language=language, preferences={})
        db.add(user)
        db.flush()
        record_audit_in(db, "channel.profile_created", user.id, channel="sms")
        db.commit()
    return user


# ------------------------------------------------------------------ details link
def details_token(request_id: int) -> str:
    sig = hmac.new(settings.SECRET_KEY.encode(), f"details:{request_id}".encode(), hashlib.sha256).hexdigest()[:10]
    return f"{request_id}-{sig}"


def details_link(request_id: int) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/#d={details_token(request_id)}"


def details(db: Session, token: str) -> dict[str, Any]:
    """The full explanation behind an SMS verdict (opened from the link; no login, masked text only)."""
    m = re.fullmatch(r"(\d{1,10})-([0-9a-f]{10})", token or "")
    if not m or not hmac.compare_digest(details_token(int(m.group(1))), token):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found")
    req = db.get(ChannelRequest, int(m.group(1)))
    a = db.get(ScamAnalysis, req.analysis_id) if req and req.analysis_id else None
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found")
    return {
        "risk_level": a.risk_level, "risk_score": a.risk_score, "categories": a.categories, "reasons": a.reasons,
        "safe_practices": a.safe_practices, "explanation": a.explanation, "message": a.input_excerpt,
        "checked_at": a.created_at, "language": req.language_hint or "en",
    }  # fmt: skip


# ------------------------------------------------------------------ the pipeline
def receive_sms(
    db: Session, *, caller: str, text: str, source: str, idempotency_key: str | None = None, language_hint: str | None = None
) -> Outcome:
    try:
        phone = normalize_phone(caller)
    except InvalidPhone as exc:
        raise HTTPException(422, f"caller: {exc}") from exc
    text = (text or "").strip()[:1600]
    if idempotency_key:
        first = db.scalar(select(ChannelRequest).where(ChannelRequest.idempotency_key == idempotency_key))
        if first:
            return Outcome(first, duplicate=True)
    masked = redact(text)[0]
    req = ChannelRequest(
        channel="sms", source=source, caller=phone, kind="keyword" if _keyword(text) else "message", text=masked,
        language_hint=language_hint, idempotency_key=idempotency_key, status="received",
    )  # fmt: skip
    db.add(req)
    try:
        db.flush()
    except IntegrityError:  # the same message arrived twice at the same moment
        db.rollback()
        first = db.scalar(select(ChannelRequest).where(ChannelRequest.idempotency_key == idempotency_key))
        return Outcome(first, duplicate=True)
    record_sms(db, phone, "in", masked, None, req.id)
    db.commit()  # persisted before any processing

    outcome = Outcome(req)
    language = language_hint or "en"
    try:
        user = db.scalar(select(User).where(User.phone == phone))
        language, confident = detect_language(text, language_hint or (user.language if user else None))
        user = user or phone_user(db, phone, language)
        if confident and user.auth_provider == "sms" and user.language != language:
            user.language = language
        first_contact = not db.scalar(
            select(SmsMessage.id).where(SmsMessage.phone == phone, SmsMessage.direction == "out").limit(1)
        )
        with llm_time_limit(settings.CHANNEL_LLM_TIMEOUT_SECONDS):  # an answer in seconds, not minutes
            replies, language = handle(db, req, user, phone, text, masked, language)
        if first_contact and not {r.template_id for r in replies} & {
            "sms_advice",
            "sms_help",
            "sms_stop",
            "chat_greet",
            "chat_help",
        }:
            replies.append(Reply("sms_help"))  # always say we are an automated assistant (§9)
        outcome.replies = deliver(db, phone, replies, language, req)
        req.status, req.processed_at = "processed", datetime.now(UTC)
        req.language_hint = language
    except Exception as exc:  # never leave a victim without an answer: safe advice, keep the request
        log.exception("channel request %s failed", req.request_id)
        db.rollback()
        req = db.get(ChannelRequest, req.id)
        req.status, req.error = "failed", str(exc)[:300]
        outcome.request = req
        outcome.replies = deliver(db, phone, [Reply("sms_advice")], language, req)
    db.commit()
    return outcome


def _keyword(text: str) -> str | None:
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if t in STOP_WORDS:
        return "stop"
    if t in HELP_WORDS:
        return "help"
    if STATUS_WORD.match(t):
        return "status"
    words = t.split()
    if words and (words[0].strip(".!,") in ("fraud", "froud", "फ्रॉड") or (len(words) <= 8 and FRAUD_RE.search(t))):
        return "fraud"
    return None


def handle(
    db: Session, req: ChannelRequest, user: User, phone: str, raw: str, masked: str, language: str
) -> tuple[list[Reply], str]:
    """Route one message. Returns the replies and the language to send them in (a running dialog keeps
    its own language, so a Hinglish answer inside an English report does not switch it)."""
    state = dialog_service.load(db, phone)
    if state and state.get("stage") in ("consent", "collect", "confirm"):
        language = state.get("language", language)
    return _route(db, req, user, phone, raw, masked, language, state), language


def _route(
    db: Session, req: ChannelRequest, user: User, phone: str, raw: str, masked: str, language: str, state: dict | None
) -> list[Reply]:
    """Keywords still work (FRAUD, YES, STATUS, STOP, HELP), but nobody has to know them: free text is read
    by the shared understanding step (understand.py) - "mere paise kat gaye", "ye message sahi hai kya?",
    "meri complaint ka kya hua", "paise wapas milenge?" - and side questions inside a report are answered
    without losing its place (dialog_service.step)."""
    from backend.services import conversation, understand

    keyword = _keyword(raw)
    meaning = understand.rules(raw)
    if keyword is None and meaning.intent == "report_loss":
        keyword = "fraud"  # "mere account se 20000 kat gaye" starts a report like FRAUD
    req.intent = keyword or meaning.intent
    variant = req.id or 0
    replies: list[Reply] = []
    if extract.danger(raw):
        replies.append(Reply("sms_danger"))
    in_dialog = bool(state and state.get("stage") in ("consent", "collect", "confirm"))

    collecting = bool(state and state.get("stage") in ("collect", "confirm"))
    if keyword == "stop" or (meaning.intent == "stop" and collecting):  # "rehne do" outside a report is just a bye
        return replies + stop(db, user, phone, state)
    if keyword == "status" or (meaning.intent == "status" and not in_dialog):
        return replies + [case_status(db, user, phone, raw)]
    if keyword == "help":
        return replies + [Reply("sms_help")]
    if keyword is None and _looks_like_message(raw):
        from backend.services import followup_service

        match = followup_service.open_match(db, phone)
        if match is not None:  # Path 2: they chose "check a message" on a call and forwarded it
            analysed = analyse(db, req, user, raw, language)
            out = check_message(db, req, user, raw, language, analysed)
            followup_service.matched(db, match, req, *analysed)
            return replies + out
    if user.preferences and user.preferences.get("sms_stopped") and keyword != "fraud":
        return replies  # after STOP: answer only keywords until they report again

    if keyword == "fraud" and not in_dialog:
        if (user.preferences or {}).get("sms_stopped"):  # reporting again ends the STOP; consent is asked anew
            user.preferences = {**user.preferences, "sms_stopped": False}
        consented = bool((user.preferences or {}).get("sms_consent"))
        state, start_replies = dialog_service.start(state, language=language, consented=consented, masked=masked)
        state["channel"] = "sms"
        replies = start_replies + [r for r in replies if r.template_id != "sms_danger"]
        if extract.danger(raw):
            replies.insert(0, Reply("sms_danger"))
            state.setdefault("known", {})["ongoing_danger"] = True
        if consented:
            replies += dialog_service.step(db, user, state, "", "", phone)
        dialog_service.save(db, phone, state, "sms", status="active")
        return replies

    if state and state.get("stage") == "consent":
        answer = extract.answer_yes_no(raw)
        if answer is True:
            dialog_service.give_consent(db, user, state)
            replies += dialog_service.step(db, user, state, "", "", phone)
            dialog_service.save(db, phone, state, "sms", status="active")
            return replies
        if answer is False:
            dialog_service.end(db, phone, state, "declined")
            return replies + [Reply("sms_consent_declined")]
        side = conversation.side_replies(raw, language, in_report=True, spoken=False, variant=variant)
        if side is not None:  # "paise wapas milenge?" before saying yes
            return replies + side + [Reply("chat_consent_again")]
        if meaning.intent == "human":
            return replies + [Reply("chat_human"), Reply("chat_consent_again")]
        if not _looks_like_message(raw):
            return replies + [Reply("chat_consent_again")]

    elif state and state.get("stage") in ("collect", "confirm"):
        if is_advice_request(raw):
            return replies + [Reply("sms_refusal")] + _repeat(state)
        if meaning.intent == "human":
            return replies + [Reply("chat_human")] + _repeat(state)
        out = dialog_service.step(db, user, state, raw, masked, phone)
        if state.get("stage") == "done":
            dialog_service.end(db, phone, state, "done")
            req.incident_id = uuid.UUID(state["incident_id"])
        else:
            dialog_service.save(db, phone, state, "sms", status="active")
        return replies + out

    waiting = _case_waiting_for_info(db, user)
    if (
        waiting is not None
        and not _looks_like_message(raw)
        and (meaning.intent in ("unknown", "report_loss") or extract.facts(raw, caller=phone))
    ):  # the details a responder asked for
        return replies + update_case(db, user, waiting, raw, masked, phone, req)

    if is_advice_request(raw):
        return replies + [Reply("sms_refusal")]
    if meaning.intent in ("unknown", "bye") and _previous_intent(db, req) == "at_risk":  # "has any money gone?"
        answer = extract.answer_yes_no(raw)
        if answer is True:
            return replies + _route(db, req, user, phone, "FRAUD", "", language, state)
        if answer is False:
            req.intent = "bye"
            return replies + [Reply("chat_bye", {"variant": variant})]
    awaiting_check = bool(state and state.get("stage") == "await_check")
    if awaiting_check:
        dialog_service.end(db, phone, state, "done")
        if meaning.intent in ("unknown", "check_message", "question") and len(raw) >= 8:
            return replies + check_message(db, req, user, raw, language)  # the message they were asked to send
    if meaning.intent == "check_message" and _has_content(raw):
        return replies + check_message(db, req, user, message_content(raw) or raw, language)
    if meaning.intent == "check_message":
        dialog_service.save(db, phone, {"intent": "check_message", "stage": "await_check", "language": language}, "sms")
        return replies + [Reply("chat_check_ask", {"variant": variant})]
    if (meaning.intent in ("unknown", "check_message") and _looks_like_message(raw)) or (
        meaning.intent == "question" and _forwarded(raw)
    ):
        return replies + check_message(db, req, user, raw, language)  # a forwarded message: check it

    if meaning.intent == "unknown" and len(raw.split()) >= 2:
        meaning = understand.understand(raw)  # the rules found nothing: the local LLM picks an intent
        req.intent = f"{meaning.intent} (llm)" if meaning.source == "llm" else meaning.intent
    if meaning.intent == "report_loss":
        return _route(db, req, user, phone, "FRAUD " + raw, masked, language, state)
    if meaning.intent == "at_risk":  # urgent advice for what happened, then "has any money gone?"
        req.intent = "at_risk"
        return replies + [conversation.faq(meaning.topic or "risk_contact", in_report=False), Reply("chat_risk_money")]
    if meaning.intent == "status":
        return replies + [case_status(db, user, phone, raw)]
    if meaning.intent == "check_message":
        dialog_service.save(db, phone, {"intent": "check_message", "stage": "await_check", "language": language}, "sms")
        return replies + [Reply("chat_check_ask", {"variant": variant})]
    if meaning.intent == "human":
        return replies + [Reply("chat_human")]
    if meaning.intent == "greet":
        return replies + [Reply("chat_greet", {"variant": variant})]
    if meaning.intent in ("bye", "stop"):
        return replies + [Reply("chat_bye", {"variant": variant})]
    if meaning.intent == "help":
        return replies + [Reply("chat_help")]
    if meaning.intent == "question":
        return replies + conversation.answer(raw, meaning, language, in_report=False, spoken=False)
    return replies + [Reply("chat_clarify", {"variant": variant})]


QUOTE = re.compile(
    r"\b(?:saying|said|says|that|bola|boli|bol raha|bol rahi|keh raha|keh rahi|kaha|likha|likha hai)\b|:|"
    r"(?:बोला|बोली|कहा|कह रहा|लिखा है|लिखा)",
    re.IGNORECASE,
)


def message_content(text: str) -> str | None:
    """What to check in "is this real? ..." - the link, the words after "saying" / "bola" / ":", or a long
    forwarded text; None for a bare request ("I got a message, is it real?"): then we ask for the message."""
    text = (text or "").strip()
    if LINKISH.search(text):
        return text
    parts = QUOTE.split(text, maxsplit=1)
    if len(parts) == 2 and len(parts[1].split()) >= 5:
        return parts[1].strip()
    return text if len(text.split()) >= 15 else None


def _forwarded(text: str) -> bool:
    """A "question" that is really a forwarded scam ("Kya aap lottery jeetna chahte hain? Call 98...")."""
    from backend.ai.risk_engine import analyze_rules

    t = text or ""
    return bool(LINKISH.search(t) or extract.phones(t)) or len(t.split()) >= 15 or analyze_rules(t).score >= 20


def _has_content(text: str) -> bool:
    return message_content(text) is not None


def _looks_like_message(text: str) -> bool:
    return bool(LINKISH.search(text or "")) or len((text or "").split()) >= 6


def _repeat(state: dict[str, Any]) -> list[Reply]:
    if state.get("stage") == "confirm":
        return [Reply("sms_readback", {"summary": dialog_service.summary(state.get("known", {}), state.get("language", "en"))})]
    asking = state.get("asking")
    return [Reply(dialog_service.QUESTION[asking])] if asking else []


# ------------------------------------------------------------------ keyword actions
def stop(db: Session, user: User, phone: str, state: dict[str, Any] | None) -> list[Reply]:
    """Consent withdrawn: delete every case not yet filed; keep the audit entries."""
    dialog_service.end(db, phone, state, "stopped")
    open_statuses = [s.value for s in incident_service.OPEN]
    for inc in db.scalars(select(Incident).where(Incident.user_id == user.id, Incident.status.in_(open_statuses))).all():
        record_audit_in(db, "incident.withdrawn", user.id, incident_id=inc.id, case_no=inc.case_no, channel="sms")
        from backend.models import Notification

        db.query(Notification).filter(Notification.incident_id == inc.id).delete()
        db.delete(inc)
    user.preferences = {**(user.preferences or {}), "sms_stopped": True, "sms_consent": False}
    record_audit_in(db, "channel.stopped", user.id, channel="sms")
    db.commit()
    return [Reply("sms_stop")]


def case_status(db: Session, user: User, phone: str, raw: str) -> Reply:
    m = STATUS_WORD.match(raw.strip().lower()) or re.search(r"(?<!\d)()(\d{4,7})(?!\d)", raw)  # "case 4821 ka status"
    number = int(m.group(2)) if m and m.group(2) else None
    q = select(Incident).where((Incident.user_id == user.id) | (Incident.phone == phone))
    if number:
        q = q.where(Incident.case_no == number)
    inc = db.scalar(q.order_by(Incident.created_at.desc()))
    if inc is None:
        return Reply("sms_status_none")
    language = user.language or "en"
    label = i18n.t(f"status_{inc.status}", language)
    if inc.ncrp_ack:
        label += f" ({inc.ncrp_ack})"
    return Reply("sms_status", {"case_no": inc.case_no, "status": label})


def _previous_intent(db: Session, req: ChannelRequest) -> str | None:
    """The intent of this number's previous SMS (what we last asked them about)."""
    return db.scalar(
        select(ChannelRequest.intent)
        .where(ChannelRequest.caller == req.caller, ChannelRequest.channel == req.channel, ChannelRequest.id < req.id)
        .order_by(ChannelRequest.id.desc())
        .limit(1)
    )


def _case_waiting_for_info(db: Session, user: User) -> Incident | None:
    return db.scalar(
        select(Incident)
        .where(Incident.user_id == user.id, Incident.status == IncidentStatus.AWAITING_INFO.value)
        .order_by(Incident.updated_at.desc())
    )


def update_case(db: Session, user: User, inc: Incident, raw: str, masked: str, phone: str, req: ChannelRequest) -> list[Reply]:
    """The victim answers a question about their case by SMS: facts update the case, the text is kept
    for the responder, and the case goes back to the queue when nothing is missing."""
    found = extract.facts(raw, caller=phone)
    if not found and extract.wants_skip(raw):  # "don't have it": back to the responder, who decides
        missing = ", ".join(inc.missing_fields or []) or "the details asked for"
        inc.transcript = ((inc.transcript or "") + f" | reply: {masked}")[-3500:]
        req.incident_id = inc.id
        incident_service.transition(db, inc, IncidentStatus.AWAITING_APPROVAL, user, f"victim does not have: {missing}")
        return []
    changes = {k: v for k, v in found.items() if k in incident_service.FACT_FIELDS}
    changes["transcript"] = ((inc.transcript or "") + f" | reply: {masked}")[-3500:]
    inc = incident_service.update_facts(db, inc, user, changes)
    req.incident_id = inc.id
    inc = incident_service.submit(db, inc, user, consent=True)
    if inc.status == IncidentStatus.AWAITING_INFO.value and inc.missing_fields:
        first = {"amount": "amount", "fraud_time": "fraud_time", "utr": "utr"}.get(inc.missing_fields[0], "scammer")
        return [Reply(dialog_service.QUESTION[first])]
    return []  # back with the responder; the "case received" message follows


def verdict_key(level: str, confidence: str | None) -> str:
    if level in ("high", "critical"):
        return "sms_verdict_high"
    if level == "medium":
        return "sms_verdict_medium"
    if confidence == "low":
        return "sms_verdict_unsure"  # never "safe" on low confidence
    return "sms_verdict_low"


def analyse(db: Session, req: ChannelRequest, user: User, raw: str, language: str) -> tuple[ScamAnalysis, str | None]:
    """Rules + link checks + the local LLM when it answers. With the LLM off or down the rules still give
    a verdict; `llm_used` on the request records which it was (failure drill 1)."""
    from backend.services.scan_service import analyze_text, trust

    analysis, result = analyze_text(db, user.id, raw, language, source="message")
    req.analysis_id, req.llm_used = analysis.id, bool(analysis.llm_used)
    confidence = (trust(result.to_dict(), language, "message").get("confidence") or {}).get("level")
    return analysis, confidence


def check_message(
    db: Session, req: ChannelRequest, user: User, raw: str, language: str, analysed: tuple | None = None
) -> list[Reply]:
    analysis, confidence = analysed or analyse(db, req, user, raw, language)
    key = verdict_key(analysis.risk_level, confidence)
    ev = evidence.for_message(raw)
    details = Reply("sms_details", {"link": details_link(req.id)})
    db.commit()
    if key in ("sms_verdict_low", "sms_verdict_unsure") and ev.bank_alert:
        return [Reply("sms_verdict_alert", {"detail": ev.alert_detail(language)}), details]
    reason, separate = verdict_reason(analysis, ev, key, language)
    verdict = Reply(key, {"score": analysis.risk_score, "reason": "" if separate else reason})
    return [verdict, Reply("sms_why", {"reason": reason}), details] if separate else [verdict, details]


def _fits(template_id: str, language: str, reason: str) -> bool:
    text, _ = notification_service.render(template_id, language, reason=reason, score=0)
    return reason.strip() in text


def verdict_reason(analysis: ScamAnalysis, ev: evidence.Evidence, key: str, language: str) -> tuple[str, bool]:
    """(reasons, in a separate SMS?). The specific reasons go inside the verdict SMS when they fit in its
    2 parts (two reasons, else one); in Indian scripts (134 characters) they often do not, and then they
    follow whole in their own short SMS ("Reason: ...") instead of being cut mid-word. The detector's
    general reason is used only when nothing specific was found."""
    if ev.reasons:
        for n in (2, 1):
            if _fits(key, language, ev.text(language, n)):
                return ev.text(language, n), False
        for n in (2, 1):
            if _fits("sms_why", language, ev.text(language, n)):
                return ev.text(language, n), True
        return ev.text(language, 1), True  # render() shortens it to fit
    if key == "sms_verdict_low":
        return "", False
    reason = (analysis.reasons or [""])[0]
    if reason and language != "en":
        reason = translate(reason, language) or ""
    end = PUNCT.get(language, ".")
    return (f" {reason.rstrip('.। ')}{end}" if reason else ""), False


def translate(text: str, language: str, max_chars: int = 80) -> str | None:
    """gemma2 fallback for free text that has no template (e.g. a detector reason). None when off."""
    if not settings.LLM_ENABLED:
        return None
    try:
        from backend.ai.ollama_client import get_ollama

        out = get_ollama().chat(
            [
                {"role": "system", "content": f"Translate the user's text into {i18n.name(language)}. Keep numbers, "
                 f"links, UPI IDs and 1930 unchanged. Reply with the translation only, at most {max_chars} characters."},
                {"role": "user", "content": text[:300]},
            ],
            model=settings.OLLAMA_SECONDARY_MODEL,
        )  # fmt: skip
        return out.strip().splitlines()[0][: max_chars + 40] if out and out.strip() else None
    except Exception as exc:
        log.info("translation skipped: %s", exc)
        return None


# ------------------------------------------------------------------ the SMS thread (chat box)
def thread(db: Session, phone: str, after: int = 0) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(SmsMessage).where(SmsMessage.phone == phone, SmsMessage.id > after).order_by(SmsMessage.id).limit(200)
    )
    return [
        {"id": m.id, "direction": m.direction, "text": m.text, "encoding": m.encoding, "parts": m.parts,
         "template_id": m.template_id, "at": m.created_at}
        for m in rows
    ]  # fmt: skip
