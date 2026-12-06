"""Etkinlik veri erişimi (ADR-005: router → service → repository)."""

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, func, select, update
from sqlalchemy.orm import Session

from app.core.textsearch import contains_folded
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventWaitlist


def get(db: Session, event_id: int) -> Event | None:
    return db.get(Event, event_id)


def get_club(db: Session, club_id: int) -> Club | None:
    return db.get(Club, club_id)


def club_managed_by(db: Session, user_id: int) -> Club | None:
    return db.scalar(select(Club).where(Club.manager_id == user_id))


def lock(db: Session, event_id: int) -> Event | None:
    """Kontenjan yarışına karşı yazma kilidi; işlemdeki İLK yazma ifadesi olmalı.

    SQLite'ta yazıcı kilidi, PostgreSQL'de satır kilidi alır (taşınabilir, NFR-12).
    """
    db.execute(update(Event).where(Event.id == event_id).values(id=Event.id))
    return db.get(Event, event_id, populate_existing=True)


def status_clause(status: str, now: datetime) -> ColumnElement[bool]:
    if status == "upcoming":
        return Event.starts_at > now
    if status == "ongoing":
        return (Event.starts_at <= now) & (Event.ends_at > now)
    return Event.ends_at <= now  # past


def club_is_public(e: Event) -> bool:
    """Etkinliğin kulübü aktif ve onaylı mı (N4: pasif kulübün etkinliği herkese görünmez)."""
    c = e.club
    return bool(c and c.is_active and c.is_approved)


def list_stmt(
    *,
    approved_only: bool,
    now: datetime,
    club_id: int | None = None,
    status: str | None = None,
    q: str | None = None,
    archive: bool = False,
) -> Select[Any]:
    stmt = select(Event)
    if approved_only or archive:
        public_clubs = select(Club.id).where(Club.is_active.is_(True), Club.is_approved.is_(True))
        stmt = stmt.where(Event.is_approved.is_(True), Event.club_id.in_(public_clubs))
    if archive:
        stmt = stmt.where(status_clause("past", now))
    elif status:
        stmt = stmt.where(status_clause(status, now))
    if club_id:
        stmt = stmt.where(Event.club_id == club_id)
    if q:
        stmt = stmt.where(contains_folded(Event.title, q))
    order = Event.starts_at.desc() if archive else Event.starts_at.asc()
    return stmt.order_by(order, Event.id)


def approved_near(db: Session, d: date) -> list[Event]:
    """Çakışma adayları: ±1 gün içindeki onaylı etkinlikler."""
    return list(
        db.scalars(
            select(Event).where(
                Event.is_approved.is_(True),
                Event.event_date.between(d - timedelta(days=1), d + timedelta(days=1)),
            )
        )
    )


def count_upcoming_approved(db: Session, now: datetime) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Event)
            .where(
                Event.is_approved.is_(True),
                status_clause("upcoming", now),
                Event.club_id.in_(
                    select(Club.id).where(Club.is_active.is_(True), Club.is_approved.is_(True))
                ),
            )
        )
        or 0
    )


def stale_status(db: Session, now: datetime) -> list[Event]:
    """Saklanan `status` sütunu zamanla eskimiş etkinlikler (yalnızca bakım işi yazar)."""
    return list(
        db.scalars(
            select(Event).where(
                ((Event.status == "upcoming") & (Event.starts_at <= now))
                | ((Event.status == "ongoing") & (Event.ends_at <= now))
            )
        )
    )


def close_waitlist(db: Session, event_id: int) -> int:
    r = db.execute(
        update(EventWaitlist)
        .where(EventWaitlist.event_id == event_id, EventWaitlist.status == "waiting")
        .values(status="left")
    )
    return int(getattr(r, "rowcount", 0) or 0)


def expired_attendance(db: Session, now: datetime) -> list[Event]:
    """Yoklama penceresi kendiliğinden kapanmış ama sertifikaları henüz üretilmemiş etkinlikler."""
    return list(
        db.scalars(
            select(Event).where(
                Event.attendance_open_until.is_not(None), Event.attendance_open_until < now
            )
        )
    )


def has_participation_records(
    db: Session, *, event_id: int | None = None, club_id: int | None = None
) -> bool:
    """Sertifikası veya işaretli yoklaması olan etkinlik/kulüp var mı (N2)."""
    from app.modules.certificates.models import Certificate
    from app.modules.events.models import EventRegistration

    ev = (
        select(Event.id).where(Event.id == event_id)
        if event_id
        else select(Event.id).where(Event.club_id == club_id)
    )
    cert = db.scalar(select(Certificate.id).where(Certificate.event_id.in_(ev)).limit(1))
    if cert:
        return True
    return bool(
        db.scalar(
            select(EventRegistration.id)
            .where(EventRegistration.event_id.in_(ev), EventRegistration.attended.is_(True))
            .limit(1)
        )
    )


def has_participants(db: Session, event_id: int) -> bool:
    """Etkinliğin kayıtlısı, bekleyeni ya da yoklama/sertifika kaydı var mı.

    Yeniden onaya düşmüş (gizli) etkinlikte bu kişilere erişim açık kalır (B2): kayıtlı öğrenci
    etkinliği görür, yoklama uçları çalışır.
    """
    from app.modules.events.models import EventRegistration

    if has_participation_records(db, event_id=event_id):
        return True
    reg = db.scalar(
        select(EventRegistration.id)
        .where(EventRegistration.event_id == event_id, EventRegistration.status == "registered")
        .limit(1)
    )
    if reg:
        return True
    return bool(
        db.scalar(
            select(EventWaitlist.id)
            .where(EventWaitlist.event_id == event_id, EventWaitlist.status == "waiting")
            .limit(1)
        )
    )


def has_student_ties(db: Session, event_id: int, user_id: int) -> bool:
    """Bu kullanıcının öğrenci profili etkinliğe kayıtlı ya da bekliyor mu."""
    from app.modules.auth.models import Student
    from app.modules.events.models import EventRegistration

    sid = db.scalar(select(Student.id).where(Student.user_id == user_id))
    if sid is None:
        return False
    if db.scalar(
        select(EventRegistration.id)
        .where(
            EventRegistration.event_id == event_id,
            EventRegistration.student_id == sid,
            EventRegistration.status == "registered",
        )
        .limit(1)
    ):
        return True
    return bool(
        db.scalar(
            select(EventWaitlist.id)
            .where(
                EventWaitlist.event_id == event_id,
                EventWaitlist.student_id == sid,
                EventWaitlist.status == "waiting",
            )
            .limit(1)
        )
    )


def admin_user_ids(db: Session) -> list[int]:
    from app.modules.auth.models import User

    return list(
        db.scalars(
            select(User.id).where(User.role == "admin", User.is_active.is_(True)).order_by(User.id)
        )
    )


def club_names(db: Session, club_ids: list[int]) -> dict[int, str]:
    if not club_ids:
        return {}
    return {i: n for i, n in db.execute(select(Club.id, Club.name).where(Club.id.in_(club_ids)))}
