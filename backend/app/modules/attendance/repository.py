"""Yoklama veri erişimi (ADR-005)."""

from sqlalchemy.orm import Session

from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration
from app.modules.registrations import repository as reg_repo


def get_event(db: Session, event_id: int) -> Event | None:
    return db.get(Event, event_id)


def get_club(db: Session, club_id: int) -> Club | None:
    return db.get(Club, club_id)


def active_registration(db: Session, event_id: int, student_id: int) -> EventRegistration | None:
    return reg_repo.active_registration(db, event_id, student_id)
