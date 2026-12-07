"""Import every model so Base.metadata is complete (used by Alembic)."""

from backend.models.activity import AuditLog, ChatHistory, SafetyAlert  # noqa: F401
from backend.models.channel import Callback, CallMatch, ChannelRequest, DialogSession, SmsMessage  # noqa: F401
from backend.models.family import EmergencyContact, HelpRequest, ReadinessItem  # noqa: F401
from backend.models.incident import Counter, Incident  # noqa: F401
from backend.models.knowledge import KnowledgeDocument  # noqa: F401
from backend.models.notification import Notification  # noqa: F401
from backend.models.scan import AnalysisFeedback, ScamAnalysis, UploadedFile  # noqa: F401
from backend.models.user import AuthToken, User  # noqa: F401
