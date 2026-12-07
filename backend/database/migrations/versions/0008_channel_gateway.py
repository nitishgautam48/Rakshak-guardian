"""channel gateway: requests, SMS thread, dialog sessions

Revision ID: 0008
Revises: 0007

Adds channel_requests (internal request format, persisted before processing; idempotency key),
sms_messages (the SMS thread / outbox) and dialog_sessions (guided-dialog history).
Create Date: 2026-12-05 18:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "channel_requests",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("caller", sa.String(length=40), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("audio_url", sa.String(length=500), nullable=True),
        sa.Column("digits", sa.String(length=40), nullable=True),
        sa.Column("language_hint", sa.String(length=8), nullable=True),
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("intent", sa.String(length=30), nullable=True),
        sa.Column("analysis_id", sa.Uuid(), nullable=True),
        sa.Column("incident_id", sa.Uuid(), nullable=True),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["analysis_id"],
            ["scam_analyses.id"],
            name=op.f("fk_channel_requests_analysis_id_scam_analyses"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["incidents.id"], name=op.f("fk_channel_requests_incident_id_incidents"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_requests")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_channel_requests_idempotency_key")),
    )
    op.create_index(op.f("ix_channel_requests_caller"), "channel_requests", ["caller"], unique=False)
    op.create_index(op.f("ix_channel_requests_created_at"), "channel_requests", ["created_at"], unique=False)
    op.create_index(op.f("ix_channel_requests_status"), "channel_requests", ["status"], unique=False)
    op.create_table(
        "sms_messages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("direction", sa.String(length=3), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("encoding", sa.String(length=5), nullable=False),
        sa.Column("parts", sa.Integer(), nullable=False),
        sa.Column("template_id", sa.String(length=40), nullable=True),
        sa.Column("request_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["channel_requests.id"],
            name=op.f("fk_sms_messages_request_id_channel_requests"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sms_messages")),
    )
    op.create_index(op.f("ix_sms_messages_created_at"), "sms_messages", ["created_at"], unique=False)
    op.create_index(op.f("ix_sms_messages_phone"), "sms_messages", ["phone"], unique=False)
    op.create_table(
        "dialog_sessions",
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("intent", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("questions_asked", sa.Integer(), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["incidents.id"], name=op.f("fk_dialog_sessions_incident_id_incidents"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dialog_sessions")),
    )
    op.create_index(op.f("ix_dialog_sessions_created_at"), "dialog_sessions", ["created_at"], unique=False)
    op.create_index(op.f("ix_dialog_sessions_phone"), "dialog_sessions", ["phone"], unique=False)
    op.create_index(op.f("ix_dialog_sessions_status"), "dialog_sessions", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_dialog_sessions_status"), table_name="dialog_sessions")
    op.drop_index(op.f("ix_dialog_sessions_phone"), table_name="dialog_sessions")
    op.drop_index(op.f("ix_dialog_sessions_created_at"), table_name="dialog_sessions")
    op.drop_table("dialog_sessions")
    op.drop_index(op.f("ix_sms_messages_phone"), table_name="sms_messages")
    op.drop_index(op.f("ix_sms_messages_created_at"), table_name="sms_messages")
    op.drop_table("sms_messages")
    op.drop_index(op.f("ix_channel_requests_status"), table_name="channel_requests")
    op.drop_index(op.f("ix_channel_requests_created_at"), table_name="channel_requests")
    op.drop_index(op.f("ix_channel_requests_caller"), table_name="channel_requests")
    op.drop_table("channel_requests")
