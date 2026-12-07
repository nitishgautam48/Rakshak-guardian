"""Dashboard metrics: what the user checked, what was dangerous, recent alerts and weekly checks.

The old XP level, learning progress and habit-based safety score were removed in step 1
(gamification/habits/learning disabled; their tables stay until the step-8 cleanup).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import SafetyAlert, ScamAnalysis, User

DANGEROUS = ("high", "critical")


def week_start(d: date | None = None) -> date:
    d = d or date.today()
    return d - timedelta(days=d.weekday())


def scan_history(db: Session, user_id: uuid.UUID) -> dict[str, Any]:
    rows = db.execute(
        select(ScamAnalysis.risk_level, func.count()).where(ScamAnalysis.user_id == user_id).group_by(ScamAnalysis.risk_level)
    ).all()
    by_level = {lvl: 0 for lvl in ("low", "medium", "high", "critical")} | {lvl: n for lvl, n in rows}
    recent = db.scalars(
        select(ScamAnalysis).where(ScamAnalysis.user_id == user_id).order_by(ScamAnalysis.created_at.desc()).limit(10)
    ).all()
    return {
        "total_scans": sum(by_level.values()),
        "by_level": by_level,
        "threats_caught": sum(by_level[lvl] for lvl in DANGEROUS),
        "recent": recent,
    }


def weekly_checks(db: Session, user_id: uuid.UUID, weeks: int = 8) -> list[dict[str, Any]]:
    """Checks per week (oldest first) and how many of them were dangerous."""
    start = week_start() - timedelta(weeks=weeks - 1)
    since = datetime.combine(start, time.min, tzinfo=UTC)
    rows = db.execute(
        select(ScamAnalysis.created_at, ScamAnalysis.risk_level).where(
            ScamAnalysis.user_id == user_id, ScamAnalysis.created_at >= since
        )
    ).all()
    points = [{"week_start": start + timedelta(weeks=i), "scans": 0, "threats": 0} for i in range(weeks)]
    for created, level in rows:
        created = created if created.tzinfo else created.replace(tzinfo=UTC)
        i = (created.date() - start).days // 7
        if 0 <= i < weeks:
            points[i]["scans"] += 1
            points[i]["threats"] += int(level in DANGEROUS)
    return points


def dashboard(db: Session, user: User) -> dict[str, Any]:
    alerts = db.scalars(
        select(SafetyAlert).where(SafetyAlert.user_id == user.id).order_by(SafetyAlert.created_at.desc()).limit(5)
    ).all()
    return {
        "user_name": user.name,
        "scam_detection_history": scan_history(db, user.id),
        "recent_alerts": alerts,
        "weekly_checks": weekly_checks(db, user.id),
    }
