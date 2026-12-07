"""Channel gateway: every inbound SMS / call event, the SMS thread, dialog history, call-backs and
call <-> SMS matches.

docs/PROJECT_PLAN.md §6.1, §7, §9, §10.2, §11. A request row is written BEFORE any processing, so nothing a
victim sends is lost even if the analysis or the AI fails afterwards.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, CreatedAt, UUIDPrimaryKey, utcnow


class ChannelRequest(CreatedAt, Base):
    """The internal request format (one row per inbound message / call event)."""

    __tablename__ = "channel_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)  # voice | sms | web
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # chat_sim | sms_provider | asterisk | ...
    caller: Mapped[str] = mapped_column(String(40), nullable=False, index=True)  # +91XXXXXXXXXX or ext:1001
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="message")
    text: Mapped[str | None] = mapped_column(Text, nullable=True)  # masked (OTP / card / Aadhaar hidden)
    audio_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    digits: Mapped[str | None] = mapped_column(String(40), nullable=True)
    language_hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True, unique=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="received", index=True)
    intent: Mapped[str | None] = mapped_column(String(30), nullable=True)
    analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("scam_analyses.id", ondelete="SET NULL"), nullable=True
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    call_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)  # voice: one id per call
    llm_used: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # False = answered by the rules only

    @property
    def request_id(self) -> str:
        return f"R-{self.id:06d}"


class SmsMessage(CreatedAt, Base):
    """The SMS thread with 1930X: what the person sent and every reply (the chat box shows this)."""

    __tablename__ = "sms_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)  # in | out | sys (call log line)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    encoding: Mapped[str] = mapped_column(String(5), nullable=False, default="gsm7")  # gsm7 | ucs2
    parts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    template_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    request_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("channel_requests.id", ondelete="SET NULL"), nullable=True)


class DialogSession(UUIDPrimaryKey, CreatedAt, Base):
    """Guided-dialog history (the live state is in Redis; this row survives a Redis restart)."""

    __tablename__ = "dialog_sessions"

    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    intent: Mapped[str] = mapped_column(String(20), nullable=False)  # report_loss | update_case
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active", index=True)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    state: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    questions_asked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Callback(UUIDPrimaryKey, CreatedAt, Base):
    """A call back to the victim: after a missed call, a dropped call, a forwarded message (Path 2) or a
    call recorded while the service was down. Asterisk (step 5) claims due rows and dials; until then
    VOICE_CALLBACK_MODE=simulate shows the call in the /phone thread."""

    __tablename__ = "callbacks"

    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)  # missed_call | call_drop | abandoned | verdict | offline
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="scheduled", index=True)
    # scheduled | calling | done | failed | cancelled
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="hi")
    script: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # lines to speak, in order
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    request_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("channel_requests.id", ondelete="SET NULL"), nullable=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True)


class CallMatch(CreatedAt, Base):
    """Path 2 (§10.2): the caller chose "check a message"; an SMS forwarded from the same number within
    CALL_MATCH_MINUTES is matched to the call, checked, and the verdict spoken on a call back."""

    __tablename__ = "call_matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    call_request_id: Mapped[int] = mapped_column(Integer, ForeignKey("channel_requests.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="waiting", index=True)
    # waiting | reminded | matched | expired
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="hi")
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    spoken_link: Mapped[str | None] = mapped_column(String(300), nullable=True)  # waiting for "press 1 if correct"
    sms_request_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("channel_requests.id", ondelete="SET NULL"), nullable=True
    )
