"""Delivery log of every message sent about a golden-hour case (docs/PROJECT_PLAN.md §7, §11)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, CreatedAt, UUIDPrimaryKey


class Notification(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "notifications"

    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    audience: Mapped[str] = mapped_column(String(12), nullable=False, default="victim")  # victim | responder
    channel: Mapped[str] = mapped_column(String(10), nullable=False)  # sms | email
    recipient: Mapped[str] = mapped_column(String(254), nullable=False)
    template_id: Mapped[str] = mapped_column(String(40), nullable=False)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # rendered text + variables
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="queued", index=True)  # queued|sent|failed
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
