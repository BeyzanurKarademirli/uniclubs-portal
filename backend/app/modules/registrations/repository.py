"""Kayıt ve bekleme listesi veri erişimi (ADR-005)."""

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.database import count
from app.modules.auth.models import Student
from app.modules.events.models import Event, EventRegistration, EventWaitlist


def registered_count(db: Session, event_id: int) -> int:
    return count(
        db,
        select(func.count())
        .select_from(EventRegistration)
        .where(EventRegistration.event_id == event_id, EventRegistration.status == "registered"),
    )


def get_registration(db: Session, event_id: int, student_id: int) -> EventRegistration | None:
    return db.scalar(
        select(EventRegistration).where(
            EventRegistration.event_id == event_id, EventRegistration.student_id == student_id
        )
    )


def active_registration(db: Session, event_id: int, student_id: int) -> EventRegistration | None:
    return db.scalar(
        select(EventRegistration).where(
            EventRegistration.event_id == event_id,
            EventRegistration.student_id == student_id,
            EventRegistration.status == "registered",
        )
    )


def get_waitlist_row(db: Session, event_id: int, student_id: int) -> EventWaitlist | None:
    return db.scalar(
        select(EventWaitlist).where(
            EventWaitlist.event_id == event_id, EventWaitlist.student_id == student_id
        )
    )


def waiting_row(db: Session, event_id: int, student_id: int) -> EventWaitlist | None:
    return db.scalar(
        select(EventWaitlist).where(
            EventWaitlist.event_id == event_id,
            EventWaitlist.student_id == student_id,
            EventWaitlist.status == "waiting",
        )
    )


def first_waiting(db: Session, event_id: int, limit: int) -> list[EventWaitlist]:
    return list(
        db.scalars(
            select(EventWaitlist)
            .where(EventWaitlist.event_id == event_id, EventWaitlist.status == "waiting")
            .order_by(EventWaitlist.joined_at, EventWaitlist.id)
            .limit(limit)
        )
    )


def ahead_of(db: Session, me: EventWaitlist) -> int:
    return count(
        db,
        select(func.count())
        .select_from(EventWaitlist)
        .where(
            EventWaitlist.event_id == me.event_id,
            EventWaitlist.status == "waiting",
            (EventWaitlist.joined_at < me.joined_at)
            | ((EventWaitlist.joined_at == me.joined_at) & (EventWaitlist.id < me.id)),
        ),
    )


def student_user_id(db: Session, student_id: int) -> int:
    return db.get_one(Student, student_id).user_id


def my_registrations_stmt(student_id: int) -> Select[EventRegistration, Event]:
    return (
        select(EventRegistration, Event)
        .join(Event, Event.id == EventRegistration.event_id)
        .where(EventRegistration.student_id == student_id, EventRegistration.status == "registered")
        .order_by(Event.starts_at, Event.id)
    )


def attendees_stmt(event_id: int) -> Select[EventRegistration, Student]:
    return (
        select(EventRegistration, Student)
        .join(Student, Student.id == EventRegistration.student_id)
        .where(EventRegistration.event_id == event_id, EventRegistration.status == "registered")
        .order_by(Student.full_name, Student.id)
    )
