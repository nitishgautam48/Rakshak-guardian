"""Golden-hour case API schemas. Values are validated again in incident_service.clean_facts."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from backend.schemas.common import clean


class IncidentFacts(BaseModel):
    fraud_time: datetime | None = None
    amount: int | None = Field(default=None, gt=0, le=10_000_000_000)
    utr: str | None = Field(default=None, max_length=20)
    scammer_upi: str | None = Field(default=None, max_length=100)
    scammer_phone: str | None = Field(default=None, max_length=20)
    scam_type: str | None = Field(default=None, max_length=40)
    bank: clean(80) | None = None
    evidence_links: list[str] | None = Field(default=None, max_length=10)
    victim_age: int | None = Field(default=None, ge=5, le=120)
    ongoing_danger: bool | None = None
    transcript: clean(4000) | None = None


class IncidentCreate(IncidentFacts):
    phone: str | None = Field(default=None, max_length=20)  # defaults to the account's phone


class SubmitIn(BaseModel):
    consent: bool


class ApproveIn(BaseModel):
    note: clean(300, min_length=0) = ""
    changes: IncidentFacts | None = None  # edit + approve in one step


class ReasonIn(BaseModel):
    reason: clean(300)


class AskIn(BaseModel):
    question: clean(200)


class NotificationOut(BaseModel):
    template_id: str
    audience: str
    channel: str
    status: str
    attempts: int
    text: str
    last_error: str | None
    created_at: datetime
    sent_at: datetime | None


class AuditEntry(BaseModel):
    action: str
    at: datetime
    user_id: uuid.UUID | None
    details: dict[str, Any]


class IncidentOut(BaseModel):
    id: uuid.UUID
    case_no: int
    user_id: uuid.UUID | None
    phone: str | None
    status: str
    channel: str
    language: str
    priority_score: int
    priority_reasons: list[str]
    priority_summary: str
    fraud_time: datetime | None
    golden_hour_deadline: datetime | None
    amount: int | None
    utr: str | None
    scammer_upi: str | None
    scammer_phone: str | None
    scam_type: str | None
    scam_type_label: str | None
    scam_type_ask: str | None = None  # what a responder should ask about this kind of scam
    bank: str | None
    evidence_links: list[str]
    transcript: str | None
    field_confidence: dict[str, float]
    field_sources: dict[str, str]
    summary: str
    last_status_at: datetime | None
    minutes_in_status: int | None
    status_reason: str | None
    sla_level: int
    llm_used: bool | None = None  # False: facts from the rules only (the LLM was off, down or not needed)
    missing_fields: list[str]
    victim_age: int | None
    vulnerable: bool
    ongoing_danger: bool
    consented: bool
    ncrp_ack: str | None
    bank_ref: str | None
    chakshu_ref: str | None
    filing_attempts: int
    last_error: str | None
    filed_at: datetime | None
    analysis_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    history: list[AuditEntry] | None = None
    notifications: list[NotificationOut] | None = None


class PublicStatus(BaseModel):
    case_no: int
    status: str
    ncrp_ack: str | None
    bank_hold_requested: bool
    updated_at: datetime
