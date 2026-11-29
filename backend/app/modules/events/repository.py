"""Etkinlik veri erişimi (ADR-005: router → service → repository)."""

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, func, select, update
from sqlalchemy.orm import Session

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
        stmt = stmt.where(Event.is_approved.is_(True))
    if archive:
        stmt = stmt.where(status_clause("past", now))
    elif status:
        stmt = stmt.where(status_clause(status, now))
    if club_id:
        stmt = stmt.where(Event.club_id == club_id)
    if q:
        stmt = stmt.where(func.lower(Event.title).contains(q.lower()))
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
            .where(Event.is_approved.is_(True), status_clause("upcoming", now))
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
