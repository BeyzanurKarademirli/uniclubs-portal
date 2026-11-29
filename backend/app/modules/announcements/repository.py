"""Duyuru veri erişimi (ADR-005)."""

from typing import Any

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from app.modules.announcements.models import Announcement
from app.modules.clubs.models import Club


def get(db: Session, ann_id: int) -> Announcement | None:
    return db.get(Announcement, ann_id)


def club_exists(db: Session, club_id: int) -> bool:
    return db.get(Club, club_id) is not None


def manages(db: Session, user_id: int, club_id: int) -> bool:
    return bool(db.scalar(select(Club.id).where(Club.id == club_id, Club.manager_id == user_id)))


def managed_club_id(db: Session, user_id: int) -> int | None:
    return db.scalar(select(Club.id).where(Club.manager_id == user_id))


def list_stmt(
    *, role: str | None, user_id: int | None, type: str | None, club_id: int | None
) -> Select[Any]:
    stmt = select(Announcement)
    if role == "admin":
        pass
    elif role == "club_manager":
        own = select(Club.id).where(Club.manager_id == user_id)
        stmt = stmt.where(or_(Announcement.is_published.is_(True), Announcement.club_id.in_(own)))
    else:
        stmt = stmt.where(Announcement.is_published.is_(True))
    if type:
        stmt = stmt.where(Announcement.announcement_type == type)
    if club_id:
        stmt = stmt.where(Announcement.club_id == club_id)
    return stmt.order_by(Announcement.published_at.desc(), Announcement.id.desc())
