"""failure paths: callbacks, call matches, llm_used

Revision ID: 0009
Revises: 0008

Adds callbacks (missed / dropped / offline calls and Path-2 verdicts to call back), call_matches
(a call's "check a message" waiting for the forwarded SMS), channel_requests.call_id / llm_used and
incidents.llm_used (False when a case or reply was produced by the rules alone).
Create Date: 2026-12-05 14:31:19.524095+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "call_matches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("call_request_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("spoken_link", sa.String(length=300), nullable=True),
        sa.Column("sms_request_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["call_request_id"],
            ["channel_requests.id"],
            name=op.f("fk_call_matches_call_request_id_channel_requests"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sms_request_id"],
            ["channel_requests.id"],
            name=op.f("fk_call_matches_sms_request_id_channel_requests"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_call_matches")),
    )
    op.create_index(op.f("ix_call_matches_created_at"), "call_matches", ["created_at"], unique=False)
    op.create_index(op.f("ix_call_matches_phone"), "call_matches", ["phone"], unique=False)
    op.create_index(op.f("ix_call_matches_status"), "call_matches", ["status"], unique=False)
    op.create_table(
        "callbacks",
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("script", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("request_id", sa.Integer(), nullable=True),
        sa.Column("incident_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["incidents.id"], name=op.f("fk_callbacks_incident_id_incidents"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["request_id"], ["channel_requests.id"], name=op.f("fk_callbacks_request_id_channel_requests"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_callbacks")),
    )
    op.create_index(op.f("ix_callbacks_created_at"), "callbacks", ["created_at"], unique=False)
    op.create_index(op.f("ix_callbacks_due_at"), "callbacks", ["due_at"], unique=False)
    op.create_index(op.f("ix_callbacks_phone"), "callbacks", ["phone"], unique=False)
    op.create_index(op.f("ix_callbacks_status"), "callbacks", ["status"], unique=False)
    op.add_column("channel_requests", sa.Column("call_id", sa.String(length=64), nullable=True))
    op.add_column("channel_requests", sa.Column("llm_used", sa.Boolean(), nullable=True))
    op.create_index(op.f("ix_channel_requests_call_id"), "channel_requests", ["call_id"], unique=False)
    op.add_column("incidents", sa.Column("llm_used", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("incidents", "llm_used")
    op.drop_index(op.f("ix_channel_requests_call_id"), table_name="channel_requests")
    op.drop_column("channel_requests", "llm_used")
    op.drop_column("channel_requests", "call_id")
    op.drop_index(op.f("ix_callbacks_status"), table_name="callbacks")
    op.drop_index(op.f("ix_callbacks_phone"), table_name="callbacks")
    op.drop_index(op.f("ix_callbacks_due_at"), table_name="callbacks")
    op.drop_index(op.f("ix_callbacks_created_at"), table_name="callbacks")
    op.drop_table("callbacks")
    op.drop_index(op.f("ix_call_matches_status"), table_name="call_matches")
    op.drop_index(op.f("ix_call_matches_phone"), table_name="call_matches")
    op.drop_index(op.f("ix_call_matches_created_at"), table_name="call_matches")
    op.drop_table("call_matches")
