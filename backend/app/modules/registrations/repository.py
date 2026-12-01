"""Kayıt ve bekleme listesi veri erişimi (ADR-005)."""

from sqlalchemy import Integer, Select, and_, false, func, literal, null, or_, select, union_all
from sqlalchemy.orm import Session, aliased

from app.core.database import count
from app.core.pagination import AnySelect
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


def _position_expr():
    """Bekleme satırının sıradaki yeri (1'den başlar); tek sorguda, satır başına ek sorgu yok."""
    other = aliased(EventWaitlist)
    ahead = (
        select(func.count())
        .where(
            other.event_id == EventWaitlist.event_id,
            other.status == "waiting",
            or_(
                other.joined_at < EventWaitlist.joined_at,
                and_(other.joined_at == EventWaitlist.joined_at, other.id < EventWaitlist.id),
            ),
        )
        .correlate(EventWaitlist)
        .scalar_subquery()
    )
    return ahead + 1


def my_registrations_stmt(student_id: int) -> AnySelect:
    """B2: aktif kayıtlar + bekleme sıraları tek listede: (status, attended, position, Event)."""
    regs = select(
        EventRegistration.event_id.label("event_id"),
        literal("registered").label("status"),
        EventRegistration.attended.label("attended"),
        null().cast(Integer).label("position"),
    ).where(EventRegistration.student_id == student_id, EventRegistration.status == "registered")
    waits = select(
        EventWaitlist.event_id.label("event_id"),
        literal("waiting").label("status"),
        false().label("attended"),
        _position_expr().label("position"),
    ).where(EventWaitlist.student_id == student_id, EventWaitlist.status == "waiting")
    u = union_all(regs, waits).subquery()
    return (
        select(u.c.status, u.c.attended, u.c.position, Event)
        .join(Event, Event.id == u.c.event_id)
        .order_by(Event.starts_at, Event.id)
    )


def attendees_stmt(event_id: int, q: str | None = None) -> Select[EventRegistration, Student]:
    stmt = (
        select(EventRegistration, Student)
        .join(Student, Student.id == EventRegistration.student_id)
        .where(EventRegistration.event_id == event_id, EventRegistration.status == "registered")
    )
    if q:
        like = q.lower()
        stmt = stmt.where(
            func.lower(Student.full_name).contains(like)
            | func.lower(func.coalesce(Student.student_id, "")).contains(like)
            | func.lower(Student.department).contains(like)
        )
    return stmt.order_by(Student.full_name, Student.id)


def attended_count(db: Session, event_id: int) -> int:
    return count(
        db,
        select(func.count())
        .select_from(EventRegistration)
        .where(
            EventRegistration.event_id == event_id,
            EventRegistration.status == "registered",
            EventRegistration.attended.is_(True),
        ),
    )


def registered_counts(db: Session, event_ids: list[int]) -> dict[int, int]:
    if not event_ids:
        return {}
    rows = db.execute(
        select(EventRegistration.event_id, func.count())
        .where(EventRegistration.event_id.in_(event_ids), EventRegistration.status == "registered")
        .group_by(EventRegistration.event_id)
    ).all()
    return {e: n for e, n in rows}


def my_statuses(
    db: Session, student_id: int, event_ids: list[int]
) -> dict[int, tuple[str, int | None, bool]]:
    """Görüntüleyen öğrencinin her etkinlikteki durumu: (registered|waiting, sıra, yoklama)."""
    if not event_ids:
        return {}
    out: dict[int, tuple[str, int | None, bool]] = {}
    for eid, attended in db.execute(
        select(EventRegistration.event_id, EventRegistration.attended).where(
            EventRegistration.student_id == student_id,
            EventRegistration.event_id.in_(event_ids),
            EventRegistration.status == "registered",
        )
    ):
        out[eid] = ("registered", None, bool(attended))
    for eid, pos in db.execute(
        select(EventWaitlist.event_id, _position_expr()).where(
            EventWaitlist.student_id == student_id,
            EventWaitlist.event_id.in_(event_ids),
            EventWaitlist.status == "waiting",
        )
    ):
        out.setdefault(eid, ("waiting", int(pos), False))
    return out


def upcoming_registrations(db: Session, student_id: int, now) -> list[EventRegistration]:
    """Başlamamış etkinliklerdeki aktif kayıtlar (hesap kapanınca bırakılır)."""
    return list(
        db.scalars(
            select(EventRegistration)
            .join(Event, Event.id == EventRegistration.event_id)
            .where(
                EventRegistration.student_id == student_id,
                EventRegistration.status == "registered",
                Event.starts_at > now,
            )
            .order_by(EventRegistration.event_id)
        )
    )


def waiting_rows(db: Session, student_id: int) -> list[EventWaitlist]:
    return list(
        db.scalars(
            select(EventWaitlist).where(
                EventWaitlist.student_id == student_id, EventWaitlist.status == "waiting"
            )
        )
    )


def student_id_of_user(db: Session, user_id: int) -> int | None:
    return db.scalar(select(Student.id).where(Student.user_id == user_id))
