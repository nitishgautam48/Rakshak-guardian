from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from backend.schemas.analysis import AnalysisSummary
from backend.schemas.common import ORMModel


class AlertOut(ORMModel):
    id: uuid.UUID
    alert_type: str
    severity: str
    title: str
    message: str
    is_read: bool
    analysis_id: uuid.UUID | None
    created_at: datetime


class AlertList(BaseModel):
    unread_count: int
    total: int
    items: list[AlertOut]


class ScanHistory(BaseModel):
    total_scans: int
    by_level: dict[str, int]
    threats_caught: int
    recent: list[AnalysisSummary]


class WeekPoint(BaseModel):
    week_start: date
    scans: int
    threats: int


class DashboardOut(BaseModel):
    user_name: str
    scam_detection_history: ScanHistory
    recent_alerts: list[AlertOut]
    weekly_checks: list[WeekPoint]
