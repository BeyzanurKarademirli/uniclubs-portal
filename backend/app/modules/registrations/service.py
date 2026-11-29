from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.database import count
from app.core.errors import AppError, conflict
from app.modules.auth.models import Student, User
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration, EventWaitlist
from app.modules.events.service import compute_status, sync_statuses
from app.modules.notifications.service import notify


def _now() -> datetime:
    return utcnow()


def lock_event(db: Session, event_id: int) -> Event:
    """Kontenjan yarışına karşı yazma kilidi: işlemin İLK ifadesi olmalı.

    SQLite'ta yazıcı kilidi, PostgreSQL'de satır kilidi alır (taşınabilir).
    """
    db.execute(update(Event).where(Event.id == event_id).values(id=Event.id))
    e = db.get(Event, event_id, populate_existing=True)
    if not e or not e.is_approved:
        db.rollback()
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    return e


def _registered_count(db: Session, event_id: int) -> int:
    return count(
        db,
        select(func.count())
        .select_from(EventRegistration)
        .where(EventRegistration.event_id == event_id, EventRegistration.status == "registered"),
    )


def _upsert_registration(db: Session, event_id: int, student_id: int) -> EventRegistration:
    reg = db.scalar(
        select(EventRegistration).where(
            EventRegistration.event_id == event_id, EventRegistration.student_id == student_id
        )
    )
    if reg:
        reg.status, reg.registered_at = "registered", _now()
        reg.attended, reg.attended_at = False, None
    else:
        reg = EventRegistration(event_id=event_id, student_id=student_id)
        db.add(reg)
    return reg


def _ensure_open(db: Session, e: Event) -> None:
    if compute_status(e) != "upcoming":
        db.rollback()
        raise AppError(409, "event_started", "Etkinlik başladı; bu işlem kapalı")


def promote_waiting(db: Session, e: Event) -> list[int]:
    """Boş kontenjan kadar bekleyeni sırayla kayda alır (çağıran işlemi commit eder)."""
    promoted: list[int] = []
    free = e.max_participants - _registered_count(db, e.id)
    if free <= 0:
        return promoted
    waiting = db.scalars(
        select(EventWaitlist)
        .where(EventWaitlist.event_id == e.id, EventWaitlist.status == "waiting")
        .order_by(EventWaitlist.joined_at, EventWaitlist.id)
        .limit(free)
    ).all()
    for w in waiting:
        w.status, w.promoted_at = "promoted", _now()
        _upsert_registration(db, e.id, w.student_id)
        promoted.append(w.student_id)
        user_id = db.get_one(Student, w.student_id).user_id
        notify(
            db,
            user_id,
            "waitlist_promoted",
            f"Bekleme listesinden kayıt oldunuz: {e.title}",
            "Bir kontenjan açıldı ve sıradaki sizdiniz.",
            f"/events/{e.id}",
            dedupe_key=f"promoted:{e.id}:{w.id}:{w.promoted_at.isoformat()}",
        )
    return promoted  # M20: bildirim bu listeden üretilecek


def register(db: Session, student: Student, event_id: int) -> EventRegistration:
    sync_statuses(db)
    e = lock_event(db, event_id)
    _ensure_open(db, e)
    existing = db.scalar(
        select(EventRegistration).where(
            EventRegistration.event_id == event_id,
            EventRegistration.student_id == student.id,
            EventRegistration.status == "registered",
        )
    )
    if existing:
        db.rollback()
        raise conflict("Bu etkinliğe zaten kayıtlısınız", "already_registered")
    if _registered_count(db, event_id) >= e.max_participants:
        db.rollback()
        raise conflict("Kontenjan dolu; bekleme listesine girebilirsiniz", "event_full")
    reg = _upsert_registration(db, event_id, student.id)
    w = db.scalar(
        select(EventWaitlist).where(
            EventWaitlist.event_id == event_id,
            EventWaitlist.student_id == student.id,
            EventWaitlist.status == "waiting",
        )
    )
    if w:
        w.status = "left"
    db.commit()
    return reg


def cancel(db: Session, student: Student, event_id: int) -> list[int]:
    sync_statuses(db)
    e = lock_event(db, event_id)
    _ensure_open(db, e)
    reg = db.scalar(
        select(EventRegistration).where(
            EventRegistration.event_id == event_id,
            EventRegistration.student_id == student.id,
            EventRegistration.status == "registered",
        )
    )
    if not reg:
        db.rollback()
        raise AppError(404, "not_found", "Kayıt bulunamadı")
    reg.status = "cancelled"
    db.flush()
    promoted = promote_waiting(db, e)
    db.commit()
    return promoted


def join_waitlist(db: Session, student: Student, event_id: int) -> int:
    sync_statuses(db)
    e = lock_event(db, event_id)
    _ensure_open(db, e)
    if db.scalar(
        select(EventRegistration.id).where(
            EventRegistration.event_id == event_id,
            EventRegistration.student_id == student.id,
            EventRegistration.status == "registered",
        )
    ):
        db.rollback()
        raise conflict("Bu etkinliğe zaten kayıtlısınız", "already_registered")
    if _registered_count(db, event_id) < e.max_participants:
        db.rollback()
        raise conflict("Kontenjan var; doğrudan kayıt olabilirsiniz", "event_not_full")
    w = db.scalar(
        select(EventWaitlist).where(
            EventWaitlist.event_id == event_id, EventWaitlist.student_id == student.id
        )
    )
    if w and w.status == "waiting":
        db.rollback()
        raise conflict("Zaten bekleme listesindesiniz", "already_waiting")
    if w:
        w.status, w.joined_at, w.promoted_at = "waiting", _now(), None
    else:
        db.add(EventWaitlist(event_id=event_id, student_id=student.id, joined_at=_now()))
    db.flush()
    pos = position(db, event_id, student.id)
    assert pos is not None  # az önce eklendi
    db.commit()
    return pos


def leave_waitlist(db: Session, student: Student, event_id: int) -> None:
    w = db.scalar(
        select(EventWaitlist).where(
            EventWaitlist.event_id == event_id,
            EventWaitlist.student_id == student.id,
            EventWaitlist.status == "waiting",
        )
    )
    if not w:
        raise AppError(404, "not_found", "Bekleme kaydı bulunamadı")
    w.status = "left"
    db.commit()


def position(db: Session, event_id: int, student_id: int) -> int | None:
    me = db.scalar(
        select(EventWaitlist).where(
            EventWaitlist.event_id == event_id,
            EventWaitlist.student_id == student_id,
            EventWaitlist.status == "waiting",
        )
    )
    if not me:
        return None
    ahead = count(
        db,
        select(func.count())
        .select_from(EventWaitlist)
        .where(
            EventWaitlist.event_id == event_id,
            EventWaitlist.status == "waiting",
            (EventWaitlist.joined_at < me.joined_at)
            | ((EventWaitlist.joined_at == me.joined_at) & (EventWaitlist.id < me.id)),
        ),
    )
    return ahead + 1


def my_registrations(db: Session, student: Student):
    return list(
        db.execute(
            select(EventRegistration, Event)
            .join(Event, Event.id == EventRegistration.event_id)
            .where(
                EventRegistration.student_id == student.id, EventRegistration.status == "registered"
            )
            .order_by(Event.event_date, Event.event_time)
        )
    )


def event_registrations(db: Session, user: User, event_id: int):
    e = db.get(Event, event_id)
    if not e:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    club = db.get(Club, e.club_id)
    if user.role != "admin" and not (club and club.manager_id == user.id):
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    return db.execute(
        select(EventRegistration, Student)
        .join(Student, Student.id == EventRegistration.student_id)
        .where(EventRegistration.event_id == event_id, EventRegistration.status == "registered")
        .order_by(Student.full_name)
    ).all()
