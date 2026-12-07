"""Golden-hour cases: creation, validation, the status machine and its audit trail.

Status machine (docs/PROJECT_PLAN.md §7):

    draft ─► awaiting_info ─► awaiting_approval ─► filed ─► bank_hold_requested ─► closed
      │            │                 │                │
      └────────────┴─────────────────┴─► rejected     └─► closed
                   escalated ◄───────┘  (escalated can go back to awaiting_approval or be filed)

Rules enforced here, not in the UI:
- Every status change writes an audit entry (who, role, when, from, to, reason) in the same transaction.
- Only a human RESPONDER moves a case to `filed` (by approving it). The AI and the system never file.
- Rejecting or escalating needs a reason.
- Priority is rules only (backend/services/priority.py) and is recomputed on every change.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import AuditLog, Counter, Incident, User
from backend.models.enums import IncidentChannel, IncidentStatus, Role
from backend.security.rbac import has_permission
from backend.services import preferences, priority
from backend.services.audit_service import record_audit_in
from backend.utils.metrics import INCIDENT_TRANSITIONS
from backend.utils.phone import InvalidPhone, normalize_phone
from backend.utils.redact import redact

S = IncidentStatus
TRANSITIONS: dict[str, set[str]] = {
    S.DRAFT: {S.AWAITING_INFO, S.AWAITING_APPROVAL, S.REJECTED, S.ESCALATED},
    S.AWAITING_INFO: {S.AWAITING_APPROVAL, S.REJECTED, S.ESCALATED},
    S.AWAITING_APPROVAL: {S.FILED, S.AWAITING_INFO, S.REJECTED, S.ESCALATED},
    S.ESCALATED: {S.AWAITING_APPROVAL, S.AWAITING_INFO, S.FILED, S.REJECTED},
    S.FILED: {S.BANK_HOLD_REQUESTED, S.CLOSED},
    S.BANK_HOLD_REQUESTED: {S.CLOSED},
    S.REJECTED: set(),
    S.CLOSED: set(),
}
OPEN = (S.DRAFT, S.AWAITING_INFO, S.AWAITING_APPROVAL, S.ESCALATED)
QUEUE = (S.AWAITING_APPROVAL, S.ESCALATED, S.AWAITING_INFO)  # drafts are private until the victim consents
EDITABLE_BY_VICTIM = (S.DRAFT, S.AWAITING_INFO)
REASON_REQUIRED = (S.REJECTED, S.ESCALATED)

# What a complaint needs before a responder can approve it.
REQUIRED_FIELDS = ("phone", "fraud_time", "amount", "utr")
SUSPECT_FIELDS = ("scammer_upi", "scammer_phone", "evidence_links")

SCAM_TYPES = {  # labels, keywords, examples and "what to ask": backend/data/understanding.json (scam_types.py)
    "upi_collect": "UPI collect request / QR code",
    "fake_kyc": "Fake KYC / bill-payment link",
    "impersonation": "Bank / police / company impersonation",
    "digital_arrest": "Digital arrest call",
    "investment": "Investment / trading scam",
    "job_task": "Online job / task scam",
    "lottery_prize": "Lottery / prize / KBC",
    "shopping_seller": "Online buying / selling",
    "customer_care": "Fake customer care",
    "relative_impersonation": "Friend / relative in trouble",
    "loan_app": "Loan app / harassment",
    "sextortion": "Sextortion / blackmail",
    "phishing": "Phishing link",
    "card": "Card fraud",
    "other": "Other payment fraud",
}
CATEGORY_TO_TYPE = {
    "phishing": "phishing",
    "impersonation": "impersonation",
    "fake_advisor": "investment",
    "guaranteed_returns": "investment",
    "ponzi_scheme": "investment",
    "pump_and_dump": "investment",
}
UTR = re.compile(r"^\d{12}$")
UPI = re.compile(r"^[\w.\-]{2,64}@[a-zA-Z]{2,20}$")
FACT_FIELDS = (
    "fraud_time", "amount", "utr", "scammer_upi", "scammer_phone", "scam_type", "bank",
    "evidence_links", "victim_age", "ongoing_danger", "phone", "transcript", "language",
)  # fmt: skip


# ---------------------------------------------------------------- validation
def _bad(msg: str) -> HTTPException:
    return HTTPException(422, msg)


def clean_facts(raw: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Validate facts in code (the LLM may extract them, but never validates them)."""
    now = now or datetime.now(UTC)
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key not in FACT_FIELDS or value is None:
            continue
        if key == "fraud_time":
            when = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
            when = when if when.tzinfo else when.replace(tzinfo=UTC)
            if when > now + timedelta(minutes=5):
                raise _bad("fraud_time cannot be in the future")
            if when < now - timedelta(days=365):
                raise _bad("fraud_time is more than a year ago")
            out[key] = when
        elif key == "amount":
            amount = int(value)
            if not 0 < amount <= 10_000_000_000:
                raise _bad("amount must be a positive number of rupees")
            out[key] = amount
        elif key == "utr":
            utr = re.sub(r"\s", "", str(value))
            if not UTR.match(utr):
                raise _bad("UTR must be the 12-digit transaction reference")
            out[key] = utr
        elif key == "scammer_upi":
            upi = str(value).strip()
            if not UPI.match(upi):
                raise _bad("scammer_upi does not look like a UPI ID (name@bank)")
            out[key] = upi.lower()
        elif key in ("scammer_phone", "phone"):
            try:
                out[key] = normalize_phone(str(value))
            except InvalidPhone as exc:
                raise _bad(f"{key}: {exc}") from exc
        elif key == "scam_type":
            if value not in SCAM_TYPES:
                raise _bad(f"scam_type must be one of: {', '.join(SCAM_TYPES)}")
            out[key] = value
        elif key == "victim_age":
            age = int(value)
            if not 5 <= age <= 120:
                raise _bad("victim_age looks wrong")
            out[key] = age
        elif key == "evidence_links":
            out[key] = [str(v)[:500] for v in value][:10]
        elif key == "transcript":
            out[key] = redact(str(value))[0][:4000]  # OTP / card / Aadhaar numbers are masked
        elif key == "ongoing_danger":
            out[key] = bool(value)
        else:
            out[key] = str(value)[:80]
    return out


def missing_fields(inc: Incident) -> list[str]:
    missing = [f for f in REQUIRED_FIELDS if getattr(inc, f) in (None, "")]
    if not any(getattr(inc, f) for f in SUSPECT_FIELDS):
        missing.append("scammer_upi_or_phone")
    return missing


# ---------------------------------------------------------------- helpers
def refresh(inc: Incident, now: datetime | None = None) -> Incident:
    """Recompute the derived fields: golden-hour deadline, missing fields and the rules-only priority."""
    inc.golden_hour_deadline = priority.deadline_for(inc.fraud_time)
    inc.missing_fields = missing_fields(inc)
    p = priority.score(
        fraud_time=inc.fraud_time,
        amount=inc.amount,
        victim_age=inc.victim_age,
        vulnerable=inc.vulnerable,
        ongoing_danger=inc.ongoing_danger,
        now=now,
    )
    inc.priority_score, inc.priority_reasons = p.score, p.reasons
    return inc


def _next_case_no(db: Session) -> int:
    """The next case number from the `counters` row, which only counts up: a case deleted by STOP or
    account deletion never gives its number to someone else (the audit trail still names it)."""
    floor = max(settings.CASE_NO_START - 1, db.scalar(select(func.max(Incident.case_no))) or 0)
    bump = case((Counter.value + 1 > floor, Counter.value + 1), else_=floor + 1)
    value = db.execute(update(Counter).where(Counter.name == "case_no").values(value=bump).returning(Counter.value)).scalar()
    if value is not None:
        return int(value)
    try:  # first case on a fresh database (the migration seeds this row on Postgres)
        with db.begin_nested():
            db.add(Counter(name="case_no", value=floor + 1))
        return floor + 1
    except IntegrityError:
        return _next_case_no(db)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _actor(user: User | None) -> tuple[uuid.UUID | None, str]:
    return (user.id, user.role) if user else (None, "system")


def get(db: Session, incident_id: uuid.UUID) -> Incident:
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")
    return inc


def get_for(db: Session, incident_id: uuid.UUID, user: User) -> Incident:
    """The victim sees their own case; responders (cases:read) see every case."""
    inc = get(db, incident_id)
    if inc.user_id != user.id and not has_permission(user.role, "cases:read"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")
    return inc


# ---------------------------------------------------------------- lifecycle
def create(
    db: Session,
    *,
    user: User | None,
    facts: dict[str, Any] | None = None,
    channel: str = IncidentChannel.WEB.value,
    analysis_id: uuid.UUID | None = None,
    field_confidence: dict[str, float] | None = None,
    field_sources: dict[str, str] | None = None,
) -> Incident:
    facts = clean_facts(facts or {})
    field_sources = dict(field_sources or {})
    field_confidence = dict(field_confidence or {})
    if not facts.get("scam_type") and facts.get("transcript"):  # SMS / call / web: label the kind of scam
        from backend.services import scam_types

        tag = scam_types.classify([facts["transcript"]])
        if tag is not None:
            facts["scam_type"] = tag.scam_type
            how = "Rules" if tag.source == "rules" else "Example match"
            field_sources["scam_type"] = f"{how} from the victim's words: {tag.cue}"
            field_confidence["scam_type"] = 0.6 if tag.source == "rules" else 0.5
    inc = Incident(
        case_no=_next_case_no(db),
        user_id=user.id if user else None,
        analysis_id=analysis_id,
        channel=channel,
        language=(user.language if user else None) or "en",
        status=S.DRAFT.value,
        phone=user.phone if user else None,
        vulnerable=bool(user and (preferences.get(user)["elder_mode"] or user.user_type == "senior_citizen")),
        evidence_links=[],
        field_confidence=field_confidence,
        field_sources=field_sources,
        last_status_at=datetime.now(UTC),
    )
    for key, value in facts.items():
        setattr(inc, key, value)
    refresh(inc)
    for attempt in range(5):  # two cases created at the same moment can pick the same number
        try:
            with db.begin_nested():
                db.add(inc)
                db.flush()
            break
        except IntegrityError:
            if attempt == 4:
                raise
            inc.case_no = max(_next_case_no(db), inc.case_no + 1)  # always move past the number that collided
    actor_id, role = _actor(user)
    record_audit_in(db, "incident.created", actor_id, incident_id=inc.id, case_no=inc.case_no, channel=channel, role=role)
    db.commit()
    db.refresh(inc)
    return inc


def update_facts(db: Session, inc: Incident, user: User, changes: dict[str, Any]) -> Incident:
    """The victim fills in details while the case is a draft or waiting for info; a responder may edit
    an open case before approving it (edit + approve)."""
    is_owner = inc.user_id == user.id
    responder = has_permission(user.role, "cases:approve")
    allowed = EDITABLE_BY_VICTIM if (is_owner and not responder) else OPEN
    if not (is_owner or responder) or inc.status not in allowed:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Case {inc.case_no} cannot be edited while {inc.status}")
    facts = clean_facts(changes)
    source = "edited by responder" if (responder and not is_owner) else f"entered by victim ({inc.channel})"
    for key, value in facts.items():
        if getattr(inc, key) != value:
            inc.field_confidence = {**(inc.field_confidence or {}), key: 1.0}
            inc.field_sources = {**(inc.field_sources or {}), key: source}
        setattr(inc, key, value)
    refresh(inc)
    record_audit_in(db, "incident.updated", user.id, incident_id=inc.id, fields=sorted(facts), role=user.role)
    db.commit()
    db.refresh(inc)
    return inc


def transition(db: Session, inc: Incident, to: str, user: User | None, reason: str = "", **extra: Any) -> Incident:
    """Move a case to a new status. Commits the change and its audit entry together."""
    to = S(to)
    if to not in TRANSITIONS[S(inc.status)]:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Case {inc.case_no}: cannot go from {inc.status} to {to}")
    if to in REASON_REQUIRED and not reason.strip():
        raise _bad(f"A reason is required to mark a case {to}")
    if to == S.FILED and (user is None or user.role != Role.RESPONDER):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a responder can file a case")  # never the AI or system
    previous = inc.status
    inc.status = to.value
    inc.last_status_at, inc.sla_level = datetime.now(UTC), 0
    if to in (S.REJECTED, S.ESCALATED, S.AWAITING_INFO) and reason.strip():
        inc.status_reason = reason.strip()[:300]
    elif to != S.CLOSED:
        inc.status_reason = None
    refresh(inc)
    actor_id, role = _actor(user)
    record_audit_in(
        db, "incident.status", actor_id, incident_id=inc.id, case_no=inc.case_no,
        from_status=previous, to_status=to.value, reason=reason.strip()[:300], role=role, **extra,
    )  # fmt: skip
    db.commit()
    INCIDENT_TRANSITIONS.labels(to.value).inc()
    db.refresh(inc)
    from backend.services import notification_service

    notification_service.on_status_change(db, inc, previous)  # SMS / email to the victim, logged
    return inc


def submit(db: Session, inc: Incident, user: User, consent: bool) -> Incident:
    """The victim confirms the details and consents to a complaint being prepared for review."""
    if inc.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")
    if not consent:
        raise _bad("Consent is needed before a complaint can be prepared")
    if inc.status not in EDITABLE_BY_VICTIM:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Case {inc.case_no} was already submitted")
    inc.consent_at = inc.consent_at or datetime.now(UTC)
    refresh(inc)
    if inc.missing_fields:
        if inc.status == S.AWAITING_INFO:
            db.commit()
            return inc
        return transition(db, inc, S.AWAITING_INFO, user, "submitted with missing details", missing=inc.missing_fields)
    return transition(db, inc, S.AWAITING_APPROVAL, user, "victim confirmed details and consented")


def _check_responder(inc: Incident, user: User, permission: str = "cases:approve") -> None:
    if not has_permission(user.role, permission):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {permission}")
    if inc.user_id == user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot act on your own case")


def approve(db: Session, inc: Incident, responder: User, note: str = "", changes: dict[str, Any] | None = None) -> Incident:
    """A responder approves (optionally after editing fields): the case is filed with the mock NCRP, then
    a mock bank hold is requested."""
    from backend.services import filing_service

    _check_responder(inc, responder)
    if changes:
        inc = update_facts(db, inc, responder, changes)
    if inc.status not in (S.AWAITING_APPROVAL, S.ESCALATED):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Case {inc.case_no} is {inc.status}, not awaiting approval")
    if inc.consent_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The victim has not consented yet")
    refresh(inc)
    if inc.missing_fields:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Missing details: {', '.join(inc.missing_fields)}")
    record_audit_in(db, "incident.approved", responder.id, incident_id=inc.id, case_no=inc.case_no, note=note[:300])
    db.commit()
    return filing_service.file(db, inc, responder)


def reject(db: Session, inc: Incident, responder: User, reason: str) -> Incident:
    """Not a fraud case / duplicate / cannot be filed. The victim is told why and to call 1930 if worried."""
    _check_responder(inc, responder)
    return transition(db, inc, S.REJECTED, responder, reason)


def escalate(db: Session, inc: Incident, user: User, reason: str) -> Incident:
    """Hand the case to a senior officer (large amount, senior citizen, unclear facts)."""
    _check_responder(inc, user, "cases:escalate")
    return transition(db, inc, S.ESCALATED, user, reason)


def ask_victim(db: Session, inc: Incident, responder: User, question: str) -> Incident:
    """Send the case back to the victim with one question; they answer and submit again."""
    _check_responder(inc, responder)
    if not question.strip():
        raise _bad("Write the question for the victim")
    return transition(db, inc, S.AWAITING_INFO, responder, question)


def mark_review_started(db: Session, inc: Incident, responder: User) -> None:
    """The first time a responder opens a waiting case, the victim hears it is under review."""
    if inc.status not in (S.AWAITING_APPROVAL, S.ESCALATED) or not has_permission(responder.role, "cases:approve"):
        return
    seen = db.scalar(
        select(AuditLog.id).where(AuditLog.incident_id == inc.id, AuditLog.action == "incident.review_started").limit(1)
    )
    if seen:
        return
    record_audit_in(db, "incident.review_started", responder.id, incident_id=inc.id, case_no=inc.case_no)
    db.commit()
    from backend.services import notification_service

    notification_service.notify_victim(db, inc, "case_under_review")


def queue(db: Session, statuses: tuple[str, ...] = tuple(s.value for s in QUEUE), now: datetime | None = None) -> list[Incident]:
    """Submitted open cases, most urgent first (drafts stay private: the victim has not consented yet).
    Priority is recomputed now (minutes left change every minute)."""
    rows = list(db.scalars(select(Incident).where(Incident.status.in_(statuses)).limit(500)))
    for inc in rows:
        refresh(inc, now)
    far = datetime.max.replace(tzinfo=UTC)
    rows.sort(key=lambda i: (-i.priority_score, _aware(i.golden_hour_deadline) if i.golden_hour_deadline else far))
    return rows


def summary(inc: Incident) -> str:
    """Plain summary for the responder card, built by code from the case facts (no LLM involved)."""
    from backend.services.priority import inr

    who = f"A victim aged {inc.victim_age}" if inc.victim_age else ("A senior citizen" if inc.vulnerable else "A victim")
    label = SCAM_TYPES.get(inc.scam_type or "", "payment fraud")
    what = label[0].lower() + label[1:] if label[1:2].islower() else label  # keep "UPI ..." capitalised
    parts = [f"{who} reports {what}"]
    if inc.amount:
        parts[0] += f": {inr(inc.amount)} lost"
    if inc.fraud_time:
        parts[0] += " at " + inc.fraud_time.astimezone(UTC).strftime("%H:%M UTC, %d %b")
    parts[0] += "."
    if inc.scammer_upi or inc.scammer_phone:
        parts.append("Money or calls went to " + " / ".join(x for x in (inc.scammer_upi, inc.scammer_phone) if x) + ".")
    if inc.ongoing_danger:
        parts.append("The scammer may still be in contact.")
    parts.append(
        "Missing: " + ", ".join(inc.missing_fields) + "." if inc.missing_fields else "All details for filing are present."
    )
    return " ".join(parts)


def history(db: Session, inc: Incident) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.incident_id == inc.id).order_by(AuditLog.created_at, AuditLog.id)))


def forget_user(db: Session, user_id: uuid.UUID) -> None:
    """Account deletion. Cases never filed are deleted. Filed cases stay as a record of the complaint
    (it exists at NCRP and the bank anyway) but lose the link to the account and the transcript."""
    for inc in db.scalars(select(Incident).where(Incident.user_id == user_id)).all():
        if inc.ncrp_ack is None:
            from backend.models import Notification

            db.query(Notification).filter(Notification.incident_id == inc.id).delete()
            db.delete(inc)
        else:
            inc.user_id, inc.transcript = None, None
            record_audit_in(db, "incident.owner_deleted", None, incident_id=inc.id, case_no=inc.case_no)


# ---------------------------------------------------------------- views
def public_status(db: Session, case_no: int, phone: str) -> dict[str, Any]:
    """Status by case number + phone check. No personal data in the answer."""
    try:
        phone = normalize_phone(phone)
    except InvalidPhone:
        phone = ""
    inc = db.scalar(select(Incident).where(Incident.case_no == case_no))
    if inc is None or not phone or inc.phone != phone:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No case with that number for this phone")
    return {
        "case_no": inc.case_no,
        "status": inc.status,
        "ncrp_ack": inc.ncrp_ack,
        "bank_hold_requested": inc.bank_ref is not None,
        "updated_at": inc.updated_at,
    }


def _ask(scam_type: str | None) -> str | None:
    from backend.services import scam_types

    return scam_types.ask(scam_type)


def stats(db: Session, days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    """The responder console's overview: the open queue by status, cases past the golden hour, filed today,
    and cases per scam type over the last `days` days (labels only; nothing here changes a case)."""
    from sqlalchemy import func

    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)
    open_values = [s.value for s in OPEN]
    by_status = dict(
        db.execute(select(Incident.status, func.count()).where(Incident.status.in_(open_values)).group_by(Incident.status)).all()
    )
    past_golden = db.scalar(
        select(func.count()).where(Incident.status.in_(open_values), Incident.golden_hour_deadline.is_not(None),
                                   Incident.golden_hour_deadline < now)
    )  # fmt: skip
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    filed_today = db.scalar(select(func.count()).where(Incident.filed_at.is_not(None), Incident.filed_at >= day_start))
    rows = db.execute(
        select(Incident.scam_type, func.count()).where(Incident.created_at >= since).group_by(Incident.scam_type)
    ).all()
    types = sorted(
        ({"scam_type": t or "untagged", "label": SCAM_TYPES.get(t or "", "Not tagged yet"), "count": n} for t, n in rows),
        key=lambda r: -r["count"],
    )
    return {
        "open": sum(by_status.values()), "by_status": by_status, "past_golden_hour": past_golden or 0,
        "filed_today": filed_today or 0, "days": days, "by_scam_type": types,
        "total": sum(r["count"] for r in types),
    }  # fmt: skip


def to_dict(inc: Incident, now: datetime | None = None) -> dict[str, Any]:
    refresh(inc, now)  # time-dependent: minutes left in the golden hour
    return {
        "id": inc.id,
        "case_no": inc.case_no,
        "user_id": inc.user_id,
        "phone": inc.phone,
        "status": inc.status,
        "channel": inc.channel,
        "language": inc.language,
        "priority_score": inc.priority_score,
        "priority_reasons": inc.priority_reasons,
        "priority_summary": " · ".join(inc.priority_reasons),
        "fraud_time": inc.fraud_time,
        "golden_hour_deadline": inc.golden_hour_deadline,
        "amount": inc.amount,
        "utr": inc.utr,
        "scammer_upi": inc.scammer_upi,
        "scammer_phone": inc.scammer_phone,
        "scam_type": inc.scam_type,
        "scam_type_label": SCAM_TYPES.get(inc.scam_type or "", None),
        "scam_type_ask": _ask(inc.scam_type),
        "bank": inc.bank,
        "evidence_links": inc.evidence_links or [],
        "transcript": inc.transcript,
        "field_confidence": inc.field_confidence or {},
        "field_sources": inc.field_sources or {},
        "summary": summary(inc),
        "last_status_at": inc.last_status_at,
        "minutes_in_status": (
            int(((now or datetime.now(UTC)) - _aware(inc.last_status_at)).total_seconds() // 60) if inc.last_status_at else None
        ),
        "status_reason": inc.status_reason,
        "sla_level": inc.sla_level,
        "llm_used": inc.llm_used,
        "missing_fields": inc.missing_fields or [],
        "victim_age": inc.victim_age,
        "vulnerable": inc.vulnerable,
        "ongoing_danger": inc.ongoing_danger,
        "consented": inc.consent_at is not None,
        "ncrp_ack": inc.ncrp_ack,
        "bank_ref": inc.bank_ref,
        "chakshu_ref": inc.chakshu_ref,
        "filing_attempts": inc.filing_attempts,
        "last_error": inc.last_error,
        "filed_at": inc.filed_at,
        "analysis_id": inc.analysis_id,
        "created_at": inc.created_at,
        "updated_at": inc.updated_at,
    }
