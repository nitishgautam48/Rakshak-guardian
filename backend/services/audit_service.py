"""Persistent audit trail. Failures to audit never break the request."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from backend.database.session import SessionLocal
from backend.models import AuditLog
from backend.utils.logging import get_logger, request_id_ctx
from backend.utils.metrics import AUTH_EVENTS

log = get_logger(__name__)


def _to_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def record_audit(action: str, user_id: Any = None, **fields: Any) -> None:
    if action.startswith("auth."):
        AUTH_EVENTS.labels(action.removeprefix("auth.")).inc()
    fields.setdefault("request_id", request_id_ctx.get())
    if fields.get("user_agent"):
        fields["user_agent"] = fields["user_agent"][:300]
    db = SessionLocal()
    try:
        db.add(AuditLog(action=action, user_id=_to_uuid(user_id), details=fields.pop("details", {}) or {}, **fields))
        db.commit()
    except Exception as exc:
        db.rollback()
        log.warning("audit write failed (%s): %s", action, exc)
    finally:
        db.close()


def record_audit_in(db: Session, action: str, user_id: Any = None, *, incident_id: Any = None, **details: Any) -> None:
    """Add an audit row to the caller's session, so it commits (or rolls back) with the change it records.

    Used for golden-hour case events: a status change and its audit entry are one transaction.
    """
    db.add(
        AuditLog(
            action=action,
            user_id=_to_uuid(user_id),
            incident_id=_to_uuid(incident_id),
            request_id=request_id_ctx.get(),
            details=details,
        )
    )
