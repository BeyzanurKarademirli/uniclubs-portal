from dataclasses import dataclass
from datetime import date, time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.clubs.models import Club
from app.modules.events.models import Event

MAX_CLUBS = 20
MAX_EVENTS = 30


@dataclass(frozen=True)
class PublicClub:
    name: str
    description: str


@dataclass(frozen=True)
class PublicEvent:
    title: str
    club_name: str
    event_date: date
    event_time: time
    location: str


@dataclass(frozen=True)
class PublicContext:
    clubs: tuple[PublicClub, ...]
    events: tuple[PublicEvent, ...]


def public_context(db: Session) -> PublicContext:
    public_club = (Club.is_active.is_(True), Club.is_approved.is_(True))
    clubs = db.execute(
        select(Club.name, func.substr(Club.description, 1, 100))
        .where(*public_club)
        .order_by(Club.name, Club.id)
        .limit(MAX_CLUBS)
    )
    events = db.execute(
        select(Event.title, Club.name, Event.event_date, Event.event_time, Event.location)
        .join(Club, Club.id == Event.club_id)
        .where(Event.is_approved.is_(True), *public_club)
        .order_by(Event.event_date.desc(), Event.event_time.desc(), Event.id.desc())
        .limit(MAX_EVENTS)
    )
    return PublicContext(
        clubs=tuple(PublicClub(name, description) for name, description in clubs),
        events=tuple(
            PublicEvent(title, club_name, event_date, event_time, location)
            for title, club_name, event_date, event_time, location in events
        ),
    )
