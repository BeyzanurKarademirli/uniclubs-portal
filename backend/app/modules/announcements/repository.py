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


def managed_club(db: Session, user_id: int) -> Club | None:
    return db.scalar(select(Club).where(Club.manager_id == user_id))


def list_stmt(
    *,
    role: str | None,
    user_id: int | None,
    type: str | None,
    club_id: int | None,
    include_drafts: bool = False,
) -> Select[Any]:
    """B4: varsayılan yalnızca yayımlanmış duyurular (pasif kulübünkiler hariç, N4).

    `include_drafts`: admin tüm taslakları, kulüp yöneticisi kendi kulübünün taslaklarını görür.
    """
    stmt = select(Announcement)
    public_clubs = select(Club.id).where(Club.is_active.is_(True), Club.is_approved.is_(True))
    published = Announcement.is_published.is_(True) & (
        Announcement.club_id.is_(None) | Announcement.club_id.in_(public_clubs)
    )
    if include_drafts and role == "admin":
        pass
    elif include_drafts and role == "club_manager":
        own = select(Club.id).where(Club.manager_id == user_id)
        stmt = stmt.where(or_(published, Announcement.club_id.in_(own)))
    else:
        stmt = stmt.where(published)
    if type:
        stmt = stmt.where(Announcement.announcement_type == type)
    if club_id:
        stmt = stmt.where(Announcement.club_id == club_id)
    return stmt.order_by(Announcement.published_at.desc(), Announcement.id.desc())


def recent_exists(db: Session, club_id: int, title: str, since) -> bool:
    return bool(
        db.scalar(
            select(Announcement.id).where(
                Announcement.club_id == club_id,
                Announcement.title == title,
                Announcement.published_at >= since,
            )
        )
    )


def club_is_public(db: Session, club_id: int) -> bool:
    c = db.get(Club, club_id)
    return bool(c and c.is_active and c.is_approved)
