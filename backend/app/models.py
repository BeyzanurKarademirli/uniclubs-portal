"""Tüm modelleri içe aktarır (Alembic autogenerate ve create_all için)."""

from app.modules.announcements.models import Announcement  # noqa: F401
from app.modules.audit.models import AuditLog  # noqa: F401
from app.modules.auth.models import (  # noqa: F401
    EmailVerificationToken,
    LoginAttempt,
    PasswordResetToken,
    RevokedSession,
    Student,
    User,
)
from app.modules.badges.models import Badge, StudentBadge  # noqa: F401
from app.modules.certificates.models import Certificate  # noqa: F401
from app.modules.clubs.models import (  # noqa: F401
    Club,
    CoreTeamApplication,
    MembershipRequest,
)
from app.modules.events.models import (  # noqa: F401
    Event,
    EventRating,
    EventRegistration,
    EventWaitlist,
)
from app.modules.meetings.models import MeetingSummary  # noqa: F401
from app.modules.messages.models import Message, MessageReport  # noqa: F401
from app.modules.notifications.models import (  # noqa: F401
    EmailOutbox,
    Notification,
    NotificationPreference,
)
from app.modules.teams.models import ProjectTeam, TeamJoinRequest  # noqa: F401
