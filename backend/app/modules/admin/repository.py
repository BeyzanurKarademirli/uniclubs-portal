"""Sistem yöneticisi paneli veri erişimi (ADR-005)."""

from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, contains_eager, selectinload

from app.core.database import count
from app.modules.audit.models import AuditLog
from app.modules.auth.models import Student, User
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration


def count_of(db: Session, model: type, *where: Any) -> int:
    return count(db, select(func.count()).select_from(model).where(*where))


def system_counts(db: Session) -> dict:
    return {
        "users": {
            "total": count_of(db, User, User.is_active.is_(True)),
            "students": count_of(db, User, User.role == "student", User.is_active.is_(True)),
            "club_managers": count_of(db, User, User.role == "club_manager"),
            "admins": count_of(db, User, User.role == "admin"),
        },
        "clubs": {
            "total": count_of(db, Club),
            "approved": count_of(db, Club, Club.is_approved.is_(True)),
            "pending": count_of(db, Club, Club.is_approved.is_(False)),
        },
        "events": {
            "total": count_of(db, Event),
            "approved": count_of(db, Event, Event.is_approved.is_(True)),
            "pending": count_of(db, Event, Event.is_approved.is_(False)),
        },
        "registrations": count_of(db, EventRegistration, EventRegistration.status == "registered"),
        "attendances": count_of(db, EventRegistration, EventRegistration.attended.is_(True)),
        "certificates": count_of(db, Certificate),
    }


def recent_registrations(db: Session, limit: int = 10):
    return db.execute(
        select(Student.full_name, Event.title, EventRegistration.registered_at)
        .join(EventRegistration, EventRegistration.student_id == Student.id)
        .join(Event, Event.id == EventRegistration.event_id)
        .where(EventRegistration.status == "registered")
        .order_by(EventRegistration.registered_at.desc(), EventRegistration.id.desc())
        .limit(limit)
    ).all()


def pending_clubs(db: Session) -> list[Club]:
    return list(db.scalars(select(Club).where(Club.is_approved.is_(False)).order_by(Club.id)))


def pending_events(db: Session) -> list[Event]:
    return list(
        db.scalars(
            select(Event)
            .where(Event.is_approved.is_(False))
            .options(selectinload(Event.club))  # kulüp adı için tek ek sorgu (N+1 yok)
            .order_by(Event.id)
        )
    )


def get_event(db: Session, event_id: int) -> Event | None:
    return db.get(Event, event_id)


def get_club(db: Session, club_id: int) -> Club | None:
    return db.get(Club, club_id)


def students_stmt(q: str | None) -> Select[Any]:
    """B10: silinmiş (anonim, pasif) hesaplar listede yok; rol yanıtta `role` alanıyla gelir."""
    stmt = (
        select(Student)
        .join(User, User.id == Student.user_id)
        .where(User.is_active.is_(True))
        .options(contains_eager(Student.user))
    )
    if q:
        like = q.lower()
        stmt = stmt.where(
            func.lower(Student.full_name).contains(like, autoescape=True)
            | func.lower(Student.email).contains(like, autoescape=True)
            | func.lower(func.coalesce(Student.student_id, "")).contains(like, autoescape=True)
        )
    return stmt.order_by(Student.full_name, Student.id)


def get_student(db: Session, student_id: int) -> Student | None:
    return db.get(Student, student_id)


def get_user(db: Session, user_id: int) -> User:
    return db.get_one(User, user_id)


def audit_stmt(
    *,
    actor_id: int | None,
    action: str | None,
    target_type: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> Select[AuditLog, str]:
    stmt = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_id)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type)
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at <= date_to)
    return stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
