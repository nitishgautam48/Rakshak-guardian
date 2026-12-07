"""golden-hour incidents

Revision ID: 0006
Revises: 0005

Adds the incidents table (golden-hour fraud cases, docs/PROJECT_PLAN.md §7) and audit_logs.incident_id,
so every status change of a case can be listed from the audit trail.
Create Date: 2026-12-05 12:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column("case_no", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("analysis_id", sa.Uuid(), nullable=True),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("priority_score", sa.Integer(), nullable=False),
        sa.Column("priority_reasons", sa.JSON(), nullable=False),
        sa.Column("fraud_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("golden_hour_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("amount", sa.BigInteger(), nullable=True),
        sa.Column("utr", sa.String(length=12), nullable=True),
        sa.Column("scammer_upi", sa.String(length=100), nullable=True),
        sa.Column("scammer_phone", sa.String(length=20), nullable=True),
        sa.Column("scam_type", sa.String(length=40), nullable=True),
        sa.Column("bank", sa.String(length=80), nullable=True),
        sa.Column("evidence_links", sa.JSON(), nullable=False),
        sa.Column("transcript", sa.Text(), nullable=True),
        sa.Column("field_confidence", sa.JSON(), nullable=False),
        sa.Column("missing_fields", sa.JSON(), nullable=False),
        sa.Column("victim_age", sa.Integer(), nullable=True),
        sa.Column("vulnerable", sa.Boolean(), nullable=False),
        sa.Column("ongoing_danger", sa.Boolean(), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ncrp_ack", sa.String(length=40), nullable=True),
        sa.Column("bank_ref", sa.String(length=40), nullable=True),
        sa.Column("chakshu_ref", sa.String(length=40), nullable=True),
        sa.Column("filing_attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("filed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["analysis_id"], ["scam_analyses.id"], name=op.f("fk_incidents_analysis_id_scam_analyses"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_incidents_user_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incidents")),
    )
    op.create_index(op.f("ix_incidents_case_no"), "incidents", ["case_no"], unique=True)
    op.create_index(op.f("ix_incidents_created_at"), "incidents", ["created_at"], unique=False)
    op.create_index(op.f("ix_incidents_phone"), "incidents", ["phone"], unique=False)
    op.create_index(op.f("ix_incidents_priority_score"), "incidents", ["priority_score"], unique=False)
    op.create_index(op.f("ix_incidents_status"), "incidents", ["status"], unique=False)
    op.create_index(op.f("ix_incidents_user_id"), "incidents", ["user_id"], unique=False)
    op.add_column("audit_logs", sa.Column("incident_id", sa.Uuid(), nullable=True))
    op.create_index(op.f("ix_audit_logs_incident_id"), "audit_logs", ["incident_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_logs_incident_id"), table_name="audit_logs")
    op.drop_column("audit_logs", "incident_id")
    op.drop_index(op.f("ix_incidents_user_id"), table_name="incidents")
    op.drop_index(op.f("ix_incidents_status"), table_name="incidents")
    op.drop_index(op.f("ix_incidents_priority_score"), table_name="incidents")
    op.drop_index(op.f("ix_incidents_phone"), table_name="incidents")
    op.drop_index(op.f("ix_incidents_created_at"), table_name="incidents")
    op.drop_index(op.f("ix_incidents_case_no"), table_name="incidents")
    op.drop_table("incidents")
