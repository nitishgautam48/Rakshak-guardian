"""Time-based case rules (docs/PROJECT_PLAN.md §8): nobody may sit on a golden-hour case.

Runs every minute (Celery beat). For a case waiting for a responder (awaiting_approval / escalated):
- no responder action for SLA_BACKUP_MINUTES (10) -> alert the backup responder(s);
- no action for SLA_VICTIM_MINUTES (20), or the golden hour is about to end -> tell the victim to call
  1930 now, with their complaint details in one line.
These rules only send messages. They NEVER file, approve, reject or close a case.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import Incident
from backend.models.enums import IncidentStatus
from backend.services import incident_service, notification_service
from backend.services.audit_service import record_audit_in

WAITING = (IncidentStatus.AWAITING_APPROVAL.value, IncidentStatus.ESCALATED.value)
GOLDEN_HOUR_LOW_MINUTES = 10


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def check(db: Session, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(UTC)
    sent = {"backup": 0, "victim": 0}
    for inc in db.scalars(select(Incident).where(Incident.status.in_(WAITING), Incident.sla_level < 2)).all():
        if inc.last_status_at is None:
            continue
        waited = (now - _aware(inc.last_status_at)).total_seconds() / 60
        incident_service.refresh(inc, now)
        if inc.sla_level < 1 and waited >= settings.SLA_BACKUP_MINUTES:
            for r in notification_service.responders_to_alert(db):
                contact = ("sms", r.phone) if r.phone else ("email", r.email) if r.email else None
                if contact:
                    notification_service.queue_message(
                        db, inc, "case_sla_backup", audience="responder", channel=contact[0], recipient=contact[1],
                        minutes=int(waited), priority=" · ".join(inc.priority_reasons),
                    )  # fmt: skip
                    sent["backup"] += 1
            inc.sla_level = 1
            record_audit_in(db, "incident.sla_backup_alerted", None, incident_id=inc.id, minutes=int(waited))
            db.commit()
        low = inc.golden_hour_deadline is not None and (
            _aware(inc.golden_hour_deadline) - now <= timedelta(minutes=GOLDEN_HOUR_LOW_MINUTES)
        )
        if inc.sla_level < 2 and (waited >= settings.SLA_VICTIM_MINUTES or low):
            notification_service.notify_victim(db, inc, "case_sla_victim", draft=notification_service.short_draft(inc))
            inc.sla_level = 2
            record_audit_in(db, "incident.sla_victim_told", None, incident_id=inc.id, minutes=int(waited), golden_hour_low=low)
            db.commit()
            sent["victim"] += 1
    return sent
