"""Golden-hour fraud case (docs/PROJECT_PLAN.md §7).

A case starts as a draft (from "Report this scam", and later from SMS / voice), collects the facts a
complaint needs, waits for a human responder's approval and only then is filed with the (mock) NCRP
portal and the (mock) bank. The AI never files, never decides priority and never closes a case.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, CreatedAt, UUIDPrimaryKey, utcnow
from backend.models.enums import IncidentChannel, IncidentStatus


class Incident(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "incidents"

    case_no: Mapped[int] = mapped_column(Integer, nullable=False, unique=True, index=True)  # short, spoken: "case 4821"
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("scam_analyses.id", ondelete="SET NULL"), nullable=True
    )
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)  # E.164
    channel: Mapped[str] = mapped_column(String(10), nullable=False, default=IncidentChannel.WEB.value)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=IncidentStatus.DRAFT.value, index=True)

    # Rules-only priority (backend/services/priority.py); recomputed on every change and when listed.
    priority_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    priority_reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Facts of the fraud (all optional until the case is submitted).
    fraud_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    golden_hour_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # whole rupees
    utr: Mapped[str | None] = mapped_column(String(12), nullable=True)  # 12-digit UPI / IMPS reference
    scammer_upi: Mapped[str | None] = mapped_column(String(100), nullable=True)
    scammer_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    scam_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bank: Mapped[str | None] = mapped_column(String(80), nullable=True)  # the victim's bank / wallet
    evidence_links: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)  # masked (OTP / card / Aadhaar hidden)
    field_confidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    field_sources: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # field -> text it came from
    missing_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Vulnerability and danger inputs for the priority rules.
    victim_age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vulnerable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # elder mode / senior citizen
    ongoing_danger: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # money still going

    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Filing results (mock NCRP / bank / Chakshu reference numbers).
    ncrp_ack: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bank_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    chakshu_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    filing_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    filed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Responder workflow (step 3).
    last_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    status_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)  # reject reason / question asked
    sla_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 1 = backup alerted, 2 = victim told
    llm_used: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # False = facts from rules only (LLM off / down)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Counter(Base):
    """Numbers that only ever count up (case numbers): a deleted case's number is never given again."""

    __tablename__ = "counters"

    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
