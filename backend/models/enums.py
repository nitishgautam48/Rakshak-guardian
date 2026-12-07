"""String enums shared by models and schemas."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    USER = "user"
    RESPONDER = "responder"  # district cyber cell / 1930 operator: reviews and approves cases
    ADMIN = "admin"


class Language(StrEnum):
    EN = "en"
    HI = "hi"
    GU = "gu"
    MR = "mr"
    TA = "ta"
    BN = "bn"
    TE = "te"
    KN = "kn"
    ML = "ml"
    PA = "pa"
    OR = "or"
    AS = "as"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SourceType(StrEnum):
    TEXT = "text"
    MESSAGE = "message"
    SOCIAL = "social"
    LINK = "link"
    IMAGE = "image"
    PDF = "pdf"
    VOICE = "voice"


class AlertType(StrEnum):
    HIGH_RISK_SCAN = "high_risk_scan"
    PHISHING_LINK = "phishing_link"
    FAMILY_ALERT = "family_alert"
    TRENDING = "trending"
    SECURITY = "security"


class AlertSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class TokenPurpose(StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"


class IncidentStatus(StrEnum):
    """Golden-hour case lifecycle (docs/PROJECT_PLAN.md §7)."""

    DRAFT = "draft"
    AWAITING_INFO = "awaiting_info"
    AWAITING_APPROVAL = "awaiting_approval"
    FILED = "filed"
    BANK_HOLD_REQUESTED = "bank_hold_requested"
    CLOSED = "closed"
    REJECTED = "rejected"
    ESCALATED = "escalated"


class IncidentChannel(StrEnum):
    WEB = "web"
    SMS = "sms"
    VOICE = "voice"
