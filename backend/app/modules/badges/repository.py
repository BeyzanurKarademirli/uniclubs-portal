from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.pagination import PageParams, paginate_rows
from app.modules.auth.models import Student
from app.modules.badges.models import Badge, StudentBadge
from app.modules.badges.schemas import BadgeOut
from app.modules.events.models import Event, EventRegistration


def list_earned(db: Session, student_id: int, page: PageParams) -> tuple[list[BadgeOut], int]:
    rows, total = paginate_rows(
        db,
        select(Badge.code, Badge.name, Badge.description, Badge.icon, StudentBadge.awarded_at)
        .join(StudentBadge, StudentBadge.badge_id == Badge.id)
        .where(StudentBadge.student_id == student_id)
        .order_by(StudentBadge.awarded_at.desc(), StudentBadge.id.desc()),
        page,
    )
    return [BadgeOut.model_validate(row._mapping) for row in rows], total


def closed_attendance_counts(
    db: Session, student_ids: set[int], now: datetime
) -> list[tuple[int, int]]:
    if db.get_bind().dialect.name == "postgresql":
        # Serialize overlapping milestones while staying compatible with FK key-share locks.
        db.scalars(
            select(Student.id)
            .where(Student.id.in_(student_ids))
            .order_by(Student.id)
            .with_for_update(key_share=True)
        ).all()
    rows = db.execute(
        select(EventRegistration.student_id, func.count())
        .join(Event, Event.id == EventRegistration.event_id)
        .where(
            EventRegistration.student_id.in_(student_ids),
            EventRegistration.status == "registered",
            EventRegistration.attended.is_(True),
            or_(Event.attendance_open_until.is_(None), Event.attendance_open_until < now),
        )
        .group_by(EventRegistration.student_id)
    )
    return [(student_id, count) for student_id, count in rows]


def award(db: Session, earned: dict[int, list[str]], awarded_at: datetime) -> None:
    codes = {code for student_codes in earned.values() for code in student_codes}
    if not codes:
        return
    badge_ids = dict(db.execute(select(Badge.code, Badge.id).where(Badge.code.in_(codes))).all())
    rows = [
        {"student_id": student_id, "badge_id": badge_ids[code], "awarded_at": awarded_at}
        for student_id, student_codes in sorted(earned.items())
        for code in student_codes
        if code in badge_ids
    ]
    if rows:
        insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
        db.execute(
            insert(StudentBadge).on_conflict_do_nothing(index_elements=["student_id", "badge_id"]),
            rows,
        )
