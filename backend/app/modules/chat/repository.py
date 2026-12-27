from dataclasses import dataclass
from datetime import date, datetime, time

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.modules.announcements.models import Announcement
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration

MAX_CLUBS = 20
MAX_EVENTS = 30
MAX_ANNOUNCEMENTS = 10


@dataclass(frozen=True)
class PublicClub:
    name: str
    description: str
    recruiting: bool = False
    core_team_recruiting: bool = False


@dataclass(frozen=True)
class PublicEvent:
    title: str
    club_name: str
    event_date: date
    event_time: time
    location: str
    description: str = ""
    duration_minutes: int = 120
    max_participants: int = 50
    registered_count: int = 0  # yalnız sayı; etkinlik sayfasında da herkese açık


@dataclass(frozen=True)
class PublicAnnouncement:
    title: str
    content: str
    club_name: str | None  # None: portal geneli duyuru
    published_at: datetime  # UTC (app.core.clock)


@dataclass(frozen=True)
class PublicContext:
    clubs: tuple[PublicClub, ...]
    events: tuple[PublicEvent, ...]
    announcements: tuple[PublicAnnouncement, ...] = ()


def public_context(db: Session) -> PublicContext:
    public_club = (Club.is_active.is_(True), Club.is_approved.is_(True))
    clubs = db.execute(
        select(
            Club.name,
            func.substr(Club.description, 1, 100),
            Club.is_recruiting,
            Club.is_core_team_recruiting,
        )
        .where(*public_club)
        .order_by(Club.name, Club.id)
        .limit(MAX_CLUBS)
    )
    registered = (
        select(func.count())
        .where(EventRegistration.event_id == Event.id, EventRegistration.status == "registered")
        .correlate(Event)
        .scalar_subquery()
    )
    events = db.execute(
        select(
            Event.title,
            Club.name,
            Event.event_date,
            Event.event_time,
            Event.location,
            func.substr(Event.description, 1, 150),
            Event.duration_minutes,
            Event.max_participants,
            registered,
        )
        .join(Club, Club.id == Event.club_id)
        .where(Event.is_approved.is_(True), *public_club)
        .order_by(Event.event_date.desc(), Event.event_time.desc(), Event.id.desc())
        .limit(MAX_EVENTS)
    )
    # Görünürlük kuralı duyuru listesindekiyle aynı: yayımlanmış ve (portal geneli veya açık kulüp).
    announcements = db.execute(
        select(
            Announcement.title,
            func.substr(Announcement.content, 1, 200),
            Club.name,
            Announcement.published_at,
        )
        .outerjoin(Club, Club.id == Announcement.club_id)
        .where(
            Announcement.is_published.is_(True),
            or_(Announcement.club_id.is_(None), public_club[0] & public_club[1]),
        )
        .order_by(Announcement.published_at.desc(), Announcement.id.desc())
        .limit(MAX_ANNOUNCEMENTS)
    )
    return PublicContext(
        clubs=tuple(PublicClub(*row) for row in clubs),
        events=tuple(PublicEvent(*row) for row in events),
        announcements=tuple(
            PublicAnnouncement(title, content, club_name, published_at)
            for title, content, club_name, published_at in announcements
        ),
    )
