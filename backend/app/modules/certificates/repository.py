"""Sertifika veri erişimi (ADR-005)."""

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.modules.auth.models import Student
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration


def exists(db: Session, student_id: int, event_id: int) -> bool:
    return bool(
        db.scalar(
            select(Certificate.id).where(
                Certificate.student_id == student_id, Certificate.event_id == event_id
            )
        )
    )


def get_for(db: Session, student_id: int, event_id: int) -> Certificate | None:
    return db.scalar(
        select(Certificate).where(
            Certificate.student_id == student_id, Certificate.event_id == event_id
        )
    )


def by_code(db: Session, code: str) -> Certificate | None:
    return db.scalar(select(Certificate).where(Certificate.code == code))


def attended_student_ids(db: Session, event_id: int) -> list[int]:
    return list(
        db.scalars(
            select(EventRegistration.student_id).where(
                EventRegistration.event_id == event_id,
                EventRegistration.status == "registered",
                EventRegistration.attended.is_(True),
            )
        )
    )


def render_context(db: Session, c: Certificate) -> tuple[Student, Event, Club]:
    e = db.get_one(Event, c.event_id)
    return db.get_one(Student, c.student_id), e, db.get_one(Club, e.club_id)


def owner_of(db: Session, c: Certificate) -> Student:
    return db.get_one(Student, c.student_id)


def student_of_user(db: Session, user_id: int) -> Student | None:
    return db.scalar(select(Student).where(Student.user_id == user_id))


def mine_stmt(student_id: int) -> Select[Certificate, Event]:
    return (
        select(Certificate, Event)
        .join(Event, Event.id == Certificate.event_id)
        .where(Certificate.student_id == student_id)
        .order_by(Certificate.issued_at.desc(), Certificate.id.desc())
    )


def verify_row(db: Session, code: str):
    return db.execute(
        select(Student.full_name, Event.title, Event.event_date, Event.event_time)
        .select_from(Certificate)
        .join(Student, Student.id == Certificate.student_id)
        .join(Event, Event.id == Certificate.event_id)
        .where(Certificate.code == code)
    ).first()


def codes_of_student(db: Session, student_id: int) -> list[str]:
    return list(db.scalars(select(Certificate.code).where(Certificate.student_id == student_id)))


def holder_user_ids(db: Session, event_id: int) -> list[int]:
    """Etkinliğin sertifika sahiplerinin (etkin hesaplı) kullanıcı kimlikleri; bildirim için."""
    from app.modules.auth.models import User

    return list(
        db.scalars(
            select(User.id)
            .join(Student, Student.user_id == User.id)
            .join(Certificate, Certificate.student_id == Student.id)
            .where(Certificate.event_id == event_id, User.is_active.is_(True))
            .order_by(User.id)
        )
    )
