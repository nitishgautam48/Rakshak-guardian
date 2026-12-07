"""Messages about a golden-hour case: one on EVERY status change, plus the SLA reminders.

docs/PROJECT_PLAN.md §11. Each message is a Notification row (the delivery log: queued / sent /
failed, attempts, last error), delivered by a Celery task with retries; if the broker is down it is
delivered inline, and anything still queued is retried by a beat job. Delivery for now = SMS through
sms_service (in development the SMS lands in Mailpit) or email when there is no phone.

Templates: all 12 languages in backend/i18n/strings (step 4). SMS length (decision D6): at most 2 parts, i.e. 306 characters in GSM-7
(English) or 134 in UCS-2 (Hindi and other Indian scripts). Free text (a reject reason, a question)
is shortened to fit; fixed text is checked by tests.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import i18n
from backend.config import settings
from backend.database.session import SessionLocal
from backend.models import Incident, Notification, User
from backend.models.enums import IncidentStatus, Role
from backend.utils.logging import get_logger

log = get_logger(__name__)
S = IncidentStatus

# Victim-facing templates live in backend/i18n/strings/<lang>.json (all 12 languages, keys case_* and
# sms_*). Only the responder alert is here, in English.
TEMPLATES: dict[str, dict[str, str]] = {
    "case_sla_backup": {
        "en": "Rakshak Guardian desk: case {case_no} has waited {minutes} min with no action ({priority}). "
        "Please open the responder desk.",
    },
}
STATUS_TEMPLATE = {
    S.AWAITING_APPROVAL: "case_received",
    S.AWAITING_INFO: "case_info_needed",
    S.FILED: "case_filed",
    S.BANK_HOLD_REQUESTED: "case_bank_hold",
    S.REJECTED: "case_rejected",
    S.ESCALATED: "case_escalated",
    S.CLOSED: "case_closed",
}
SHRINKABLE = ("question", "reason", "draft", "priority", "summary", "facts", "detail")
MAX_ATTEMPTS = 3

# GSM 03.38 default alphabet; EXT characters take two septets.
GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿"
    "abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXT = set("^{}\\[~]|€")
GSM_SAFE = str.maketrans({"₹": "Rs ", "·": ";", "…": "...", "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def sms_length(text: str) -> tuple[int, int]:
    """(length, 2-part limit) for an SMS: GSM-7 septets / 306, or UCS-2 code units / 134."""
    if all(c in GSM7 or c in GSM7_EXT for c in text):
        return sum(2 if c in GSM7_EXT else 1 for c in text), 306
    return sum(2 if ord(c) > 0xFFFF else 1 for c in text), 134


def render(template_id: str, language: str, **values: Any) -> tuple[str, str]:
    """Fill a template in the victim's language (English fallback) and fit it into two SMS parts.

    Free text (a reason, a question, a summary) is shortened first so the fixed safety advice and the
    helpline number are never cut."""
    options = TEMPLATES.get(template_id) or {
        code: strings[template_id] for code in i18n.CODES if template_id in (strings := i18n.strings(code))
    }
    if not options:
        raise KeyError(template_id)
    lang = language if language in options else "en"
    values = {k: ("" if v is None else str(v)) for k, v in values.items()}
    if lang == "en":  # keep English messages in GSM-7 (306 characters) instead of UCS-2 (134)
        values = {k: v.translate(GSM_SAFE) for k, v in values.items()}
    text = options[lang].format(**values)
    length, limit = sms_length(text)
    for key in SHRINKABLE:  # shorten free text first, keeping the fixed safety advice intact
        while length > limit and len(values.get(key, "")) > 4:
            cut = max(1, len(values[key]) - (length - limit) - 3)
            shorter = values[key][:cut].rstrip() + "..."  # "…" is not GSM-7 and would halve the limit
            if len(shorter) >= len(values[key]):
                break  # cannot shrink further; the hard cut below applies
            values[key] = shorter
            text = options[lang].format(**values)
            length, limit = sms_length(text)
    if length > limit:
        text = text[: limit - 3] + "..."
    return text, lang


def short_draft(inc: Incident) -> str:
    """The complaint in one line for an SMS: amount, UTR, where the money went, when."""
    bits = []
    if inc.amount:
        bits.append(f"Rs {inc.amount}")
    if inc.utr:
        bits.append(f"UTR {inc.utr}")
    if inc.scammer_upi or inc.scammer_phone:
        bits.append(f"to {inc.scammer_upi or inc.scammer_phone}")
    if inc.fraud_time:
        bits.append(inc.fraud_time.astimezone(UTC).strftime("%d %b %H:%M UTC"))
    return ", ".join(bits) or f"case {inc.case_no}"


# ------------------------------------------------------------------ queueing
def _victim_contact(db: Session, inc: Incident) -> tuple[str, str] | None:
    if inc.phone:
        return "sms", inc.phone
    user = db.get(User, inc.user_id) if inc.user_id else None
    if user and user.email:
        return "email", user.email
    return None


def queue_message(
    db: Session, inc: Incident, template_id: str, *, audience: str, channel: str, recipient: str, **values: Any
) -> Notification:
    text, lang = render(template_id, inc.language if audience == "victim" else "en", case_no=inc.case_no, **values)
    n = Notification(
        incident_id=inc.id,
        audience=audience,
        channel=channel,
        recipient=recipient,
        template_id=template_id,
        language=lang,
        payload={"text": text, "values": {k: str(v) for k, v in values.items()}},
        status="queued",
        attempts=0,
    )
    db.add(n)
    db.commit()
    dispatch(n.id)
    return n


def notify_victim(db: Session, inc: Incident, template_id: str, **values: Any) -> Notification | None:
    owner = db.get(User, inc.user_id) if inc.user_id else None
    if owner is not None and (owner.preferences or {}).get("sms_stopped"):
        log.info("case %s: the victim sent STOP; %s not sent", inc.case_no, template_id)
        return None
    contact = _victim_contact(db, inc)
    if contact is None:
        log.info("case %s: no phone or email to notify (%s)", inc.case_no, template_id)
        return None
    return queue_message(db, inc, template_id, audience="victim", channel=contact[0], recipient=contact[1], **values)


def on_status_change(db: Session, inc: Incident, previous: str) -> Notification | None:
    """Called by incident_service.transition after every committed status change."""
    template_id = STATUS_TEMPLATE.get(S(inc.status))
    if template_id is None:
        return None
    question = inc.status_reason
    if inc.status == S.AWAITING_INFO and question == AUTO_MISSING_REASON and inc.missing_fields:
        question = missing_question(inc)  # ask for what is missing, in the victim's words, not our audit note
    return notify_victim(
        db, inc, template_id, ack=inc.ncrp_ack, bank_ref=inc.bank_ref, reason=inc.status_reason, question=question
    )


AUTO_MISSING_REASON = "submitted with missing details"
MISSING_QUESTION = {"amount": "sms_q_amount", "fraud_time": "sms_q_time", "utr": "sms_q_utr",
                    "scammer_upi_or_phone": "sms_q_scammer"}  # fmt: skip


def missing_question(inc: Incident) -> str:
    """The question for the first missing detail ("Send the 12-digit UTR ... Don't have it? Reply SKIP")."""
    for field_name in inc.missing_fields or []:
        if field_name in MISSING_QUESTION:
            return i18n.t(MISSING_QUESTION[field_name], inc.language or "en")
    return inc.status_reason or ""


def responders_to_alert(db: Session) -> list[User]:
    """Backup responders (BACKUP_RESPONDER_EMAILS), or every active responder when none is configured."""
    q = select(User).where(User.role == Role.RESPONDER.value, User.is_active.is_(True))
    if settings.BACKUP_RESPONDER_EMAILS:
        q = q.where(User.email.in_([e.lower() for e in settings.BACKUP_RESPONDER_EMAILS]))
    return list(db.scalars(q))


# ------------------------------------------------------------------ delivery
_broker_down_until = 0.0  # circuit breaker: after a failed publish, skip the broker for a while
BROKER_RETRY_SECONDS = 30


def dispatch(notification_id: uuid.UUID) -> None:
    """Hand delivery to Celery; deliver inline if the broker is unavailable (and keep doing so for
    BROKER_RETRY_SECONDS, so a Redis outage does not slow every request)."""
    global _broker_down_until
    if time.monotonic() >= _broker_down_until:
        try:
            from backend.workers.tasks import deliver_notification_task

            # retry=False: if Redis is down, fail fast and deliver inline instead of blocking the request
            deliver_notification_task.apply_async(args=[str(notification_id)], retry=False)
            return
        except Exception as exc:  # broker down: do not lose the message
            _broker_down_until = time.monotonic() + BROKER_RETRY_SECONDS
            log.warning("Could not queue notification %s (%s); delivering inline", notification_id, exc)
    try:
        deliver(notification_id)
    except Exception as err:  # recorded on the row; the beat job retries it
        log.info("inline delivery of %s failed (%s); will retry", notification_id, err)


def send(channel: str, recipient: str, subject: str, text: str, purpose: str) -> None:
    """The actual send. Tests replace this function."""
    if channel == "sms":
        from backend.services.sms_service import send_sms_now

        send_sms_now(recipient, text, purpose)
    else:
        from backend.services.email_service import send_email_now

        send_email_now(recipient, subject, text)


def deliver(notification_id: uuid.UUID | str) -> str:
    """Try once. Raises on failure so Celery retries; the row records every attempt."""
    with SessionLocal() as db:
        n = db.get(Notification, uuid.UUID(str(notification_id)))
        if n is None or n.status == "sent":
            return "skip"
        inc = db.get(Incident, n.incident_id)
        n.attempts += 1
        try:
            send(n.channel, n.recipient, f"Rakshak Guardian case {inc.case_no if inc else ''}", n.payload["text"], n.template_id)
        except Exception as exc:
            n.last_error = str(exc)[:300]
            n.status = "failed" if n.attempts >= MAX_ATTEMPTS else "queued"
            db.commit()
            log.warning("notification %s attempt %d failed: %s", n.id, n.attempts, exc)
            raise
        n.status, n.sent_at, n.last_error = "sent", datetime.now(UTC), None
        db.commit()
        return "sent"


def redeliver_queued(db: Session, older_than_seconds: int = 60) -> int:
    """Beat job: retry messages still queued (broker was down, or an attempt failed)."""
    cutoff = datetime.now(UTC).timestamp() - older_than_seconds
    rows = db.scalars(select(Notification).where(Notification.status == "queued", Notification.attempts < MAX_ATTEMPTS))
    n = 0
    for row in list(rows):
        created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)
        if created.timestamp() <= cutoff:
            try:
                deliver(row.id)
            except Exception as err:
                log.info("redelivery of %s failed (%s)", row.id, err)
            n += 1
    return n


def for_incident(db: Session, inc: Incident) -> list[Notification]:
    return list(db.scalars(select(Notification).where(Notification.incident_id == inc.id).order_by(Notification.created_at)))
