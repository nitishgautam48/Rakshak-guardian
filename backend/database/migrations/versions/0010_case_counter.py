"""case number counter

Revision ID: 0010
Revises: 0009

Adds counters (name -> value, only counts up). Case numbers come from the "case_no" row, so a case
deleted by STOP or account deletion never gives its number to another victim. Seeded from the highest
number ever used: the incidents table and, on PostgreSQL, the "incident.created" audit entries.
Create Date: 2026-12-06 09:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CASE_NO_START = 4821


def upgrade() -> None:
    op.create_table(
        "counters",
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("value", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_counters")),
    )
    bind = op.get_bind()
    top = bind.execute(sa.text("SELECT max(case_no) FROM incidents")).scalar() or 0
    if bind.dialect.name == "postgresql":
        used = bind.execute(
            sa.text(
                "SELECT max((details->>'case_no')::bigint) FROM audit_logs "
                "WHERE action = 'incident.created' AND (details->>'case_no') ~ '^[0-9]+$'"
            )
        ).scalar()
        top = max(top, used or 0)
    bind.execute(sa.text("INSERT INTO counters (name, value) VALUES ('case_no', :v)"), {"v": max(top, CASE_NO_START - 1)})


def downgrade() -> None:
    op.drop_table("counters")
