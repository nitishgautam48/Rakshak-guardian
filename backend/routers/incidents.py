"""Golden-hour cases.

Victim: create (or from "Report this scam"), fill in details, submit with consent, see status.
Responder (cases:approve, separation of duties: admins cannot): queue, open, edit, approve (files with
the mock NCRP + mock bank), ask the victim, reject (reason required). Escalate needs cases:escalate.
Every action is audited and the victim gets a message on every status change.
"""

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select

from backend.api.deps import DB, ConsentedUser, CurrentUser, require_permission
from backend.config import settings
from backend.models import Incident, User
from backend.schemas.incident import (
    ApproveIn,
    AskIn,
    IncidentCreate,
    IncidentFacts,
    IncidentOut,
    PublicStatus,
    ReasonIn,
    SubmitIn,
)
from backend.security.rate_limit import limiter
from backend.services import incident_service as svc
from backend.services import notification_service

router = APIRouter(prefix="/incidents", tags=["Golden-hour cases"])
Responder = Depends(require_permission("cases:approve"))
Reader = Depends(require_permission("cases:read"))


def _out(db, inc, with_history: bool = False) -> dict:
    data = svc.to_dict(inc)
    if with_history:
        data["history"] = [
            {"action": a.action, "at": a.created_at, "user_id": a.user_id, "details": a.details} for a in svc.history(db, inc)
        ]
        data["notifications"] = [
            {
                "template_id": n.template_id, "audience": n.audience, "channel": n.channel, "status": n.status,
                "attempts": n.attempts, "text": n.payload.get("text", ""), "last_error": n.last_error,
                "created_at": n.created_at, "sent_at": n.sent_at,
            }
            for n in notification_service.for_incident(db, inc)
        ]  # fmt: skip
    return data


@router.post("", response_model=IncidentOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.RATE_LIMIT_AUTH)
def create_incident(request: Request, data: IncidentCreate, user: ConsentedUser, db: DB):
    """Report a loss: opens a draft case with whatever is known. Missing details can be added later."""
    facts = data.model_dump(exclude_none=True)
    sources = {k: "entered by victim (web)" for k in facts}
    return _out(db, svc.create(db, user=user, facts=facts, field_confidence=dict.fromkeys(facts, 1.0), field_sources=sources))


@router.get("/mine", response_model=list[IncidentOut])
def my_incidents(user: CurrentUser, db: DB):
    rows = db.scalars(select(Incident).where(Incident.user_id == user.id).order_by(Incident.created_at.desc()).limit(20))
    return [_out(db, i) for i in rows]


@router.get("/queue", response_model=list[IncidentOut])
def responder_queue(db: DB, _: User = Reader, include_closed: bool = False):
    """Open cases, most urgent first (rules-only priority, recomputed now). `include_closed` adds the last
    50 filed / rejected / closed cases for reference."""
    rows = svc.queue(db)
    if include_closed:
        done = db.scalars(
            select(Incident)
            .where(Incident.status.not_in([s.value for s in svc.OPEN]))
            .order_by(Incident.updated_at.desc())
            .limit(50)
        )
        rows += list(done)
    return [_out(db, i) for i in rows]


@router.get("/stats")
def responder_stats(db: DB, _: User = Reader, days: int = Query(default=30, ge=1, le=365)):
    """The responder console's overview: open cases by status, past the golden hour, filed today, and
    cases per scam type over the last `days` days."""
    return svc.stats(db, days=days)


@router.get("/status", response_model=PublicStatus)
@limiter.limit(settings.RATE_LIMIT_AUTH)
def public_status(request: Request, db: DB, case_no: int = Query(..., ge=1), phone: str = Query(..., max_length=20)):
    """Case status by case number + the phone number it was reported from. No personal data returned."""
    return svc.public_status(db, case_no, phone)


@router.get("/{incident_id}", response_model=IncidentOut)
def get_incident(incident_id: uuid.UUID, user: CurrentUser, db: DB):
    """The case card: summary, fields with their source text and confidence, audit trail, messages sent.
    The first time a responder opens a waiting case, the victim is told it is under review."""
    inc = svc.get_for(db, incident_id, user)
    if inc.user_id != user.id:
        svc.mark_review_started(db, inc, user)
    return _out(db, inc, with_history=True)


@router.patch("/{incident_id}", response_model=IncidentOut)
def update_incident(incident_id: uuid.UUID, data: IncidentFacts, user: CurrentUser, db: DB):
    """Victim: while draft / awaiting info. Responder: any open case (edit before approving)."""
    inc = svc.get_for(db, incident_id, user)
    return _out(db, svc.update_facts(db, inc, user, data.model_dump(exclude_none=True)), with_history=True)


@router.post("/{incident_id}/submit", response_model=IncidentOut)
def submit_incident(incident_id: uuid.UUID, data: SubmitIn, user: ConsentedUser, db: DB):
    """Victim confirms the details and consents. Complete cases wait for a responder; incomplete ones
    are marked awaiting_info."""
    return _out(db, svc.submit(db, svc.get_for(db, incident_id, user), user, data.consent))


@router.post("/{incident_id}/approve", response_model=IncidentOut)
def approve_incident(incident_id: uuid.UUID, data: ApproveIn, db: DB, responder: User = Responder):
    """RESPONDER only (admins get 403: separation of duties). Optional `changes` = edit + approve. Files
    with the mock NCRP, then asks the mock bank for a hold. Outages are retried; if NCRP still fails the
    case is not filed and 503 is returned."""
    changes = data.changes.model_dump(exclude_none=True) if data.changes else None
    return _out(db, svc.approve(db, svc.get(db, incident_id), responder, data.note, changes), with_history=True)


@router.post("/{incident_id}/reject", response_model=IncidentOut)
def reject_incident(incident_id: uuid.UUID, data: ReasonIn, db: DB, responder: User = Responder):
    """Reason required; the victim is told the reason and to call 1930 if they lost money."""
    return _out(db, svc.reject(db, svc.get(db, incident_id), responder, data.reason), with_history=True)


@router.post("/{incident_id}/escalate", response_model=IncidentOut)
def escalate_incident(incident_id: uuid.UUID, data: ReasonIn, db: DB, user: User = Depends(require_permission("cases:escalate"))):
    return _out(db, svc.escalate(db, svc.get(db, incident_id), user, data.reason), with_history=True)


@router.post("/{incident_id}/ask", response_model=IncidentOut)
def ask_victim(incident_id: uuid.UUID, data: AskIn, db: DB, responder: User = Responder):
    """Send the case back to the victim with one question (they get it by SMS); it returns to the queue
    when they submit again."""
    return _out(db, svc.ask_victim(db, svc.get(db, incident_id), responder, data.question), with_history=True)
