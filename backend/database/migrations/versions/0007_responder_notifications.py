"""responder workflow and case notifications

Revision ID: 0007
Revises: 0006

Adds incidents.field_sources / last_status_at / status_reason / sla_level (responder desk, SLA timers)
and the notifications table (delivery log of every case message).
Create Date: 2026-12-05 15:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("incidents", sa.Column("field_sources", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))
    op.alter_column("incidents", "field_sources", server_default=None)
    op.add_column("incidents", sa.Column("last_status_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("incidents", sa.Column("status_reason", sa.String(length=300), nullable=True))
    op.add_column("incidents", sa.Column("sla_level", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("incidents", "sla_level", server_default=None)
    op.create_index(op.f("ix_incidents_last_status_at"), "incidents", ["last_status_at"], unique=False)
    op.create_table(
        "notifications",
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("audience", sa.String(length=12), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("recipient", sa.String(length=254), nullable=False),
        sa.Column("template_id", sa.String(length=40), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["incidents.id"], name=op.f("fk_notifications_incident_id_incidents"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
    )
    op.create_index(op.f("ix_notifications_created_at"), "notifications", ["created_at"], unique=False)
    op.create_index(op.f("ix_notifications_incident_id"), "notifications", ["incident_id"], unique=False)
    op.create_index(op.f("ix_notifications_status"), "notifications", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_notifications_status"), table_name="notifications")
    op.drop_index(op.f("ix_notifications_incident_id"), table_name="notifications")
    op.drop_index(op.f("ix_notifications_created_at"), table_name="notifications")
    op.drop_table("notifications")
    op.drop_index(op.f("ix_incidents_last_status_at"), table_name="incidents")
    op.drop_column("incidents", "sla_level")
    op.drop_column("incidents", "status_reason")
    op.drop_column("incidents", "last_status_at")
    op.drop_column("incidents", "field_sources")
