from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.errors import AppError
from app.modules.announcements.models import Announcement
from app.modules.announcements.schemas import AnnouncementCreate, AnnouncementUpdate
from app.modules.auth.models import User
from app.modules.clubs.models import Club


def _now() -> datetime:
    return utcnow()


def _manages(db: Session, user: User | None, club_id: int | None) -> bool:
    if not user:
        return False
    if user.role == "admin":
        return True
    return bool(
        club_id and db.scalar(select(Club.id).where(Club.id == club_id, Club.manager_id == user.id))
    )


def list_(db: Session, user: User | None, *, type=None, club_id=None, page=1, size=20):
    stmt = select(Announcement)
    if user and user.role == "admin":
        pass
    elif user and user.role == "club_manager":
        own = select(Club.id).where(Club.manager_id == user.id)
        stmt = stmt.where(or_(Announcement.is_published.is_(True), Announcement.club_id.in_(own)))
    else:
        stmt = stmt.where(Announcement.is_published.is_(True))
    if type:
        stmt = stmt.where(Announcement.announcement_type == type)
    if club_id:
        stmt = stmt.where(Announcement.club_id == club_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(Announcement.published_at.desc(), Announcement.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return list(rows), total


def get(db: Session, ann_id: int, user: User | None) -> Announcement:
    a = db.get(Announcement, ann_id)
    if not a or (not a.is_published and not _manages(db, user, a.club_id)):
        raise AppError(404, "not_found", "Duyuru bulunamadı")
    return a


def create(db: Session, user: User, data: AnnouncementCreate) -> Announcement:
    t, club_id = data.announcement_type, data.club_id
    if user.role == "club_manager":
        if t in ("school", "general"):
            raise AppError(
                403, "forbidden", "Okul/genel duyuruyu yalnızca sistem yöneticisi yayınlar"
            )
        club_id = db.scalar(select(Club.id).where(Club.manager_id == user.id))
        if not club_id:
            raise AppError(404, "not_found", "Kulüp bulunamadı")
    elif t in ("club", "core_team"):
        if not club_id or not db.get(Club, club_id):
            raise AppError(422, "club_required", "Bu tür duyuru için geçerli club_id gerekli")
    else:
        club_id = None
    a = Announcement(
        club_id=club_id,
        title=data.title,
        content=data.content,
        announcement_type=t,
        is_core_team=t == "core_team",
        is_published=data.is_published,
        published_at=_now(),
    )
    db.add(a)
    db.commit()
    return a


def _editable(db: Session, user: User, ann_id: int) -> Announcement:
    a = db.get(Announcement, ann_id)
    if not a:
        raise AppError(404, "not_found", "Duyuru bulunamadı")
    if not _manages(db, user, a.club_id) or (user.role != "admin" and a.club_id is None):
        raise AppError(403, "forbidden", "Bu duyuruyu düzenleyemezsiniz")
    return a


def update(db: Session, user: User, ann_id: int, data: AnnouncementUpdate) -> Announcement:
    a = _editable(db, user, ann_id)
    ch = data.model_dump(exclude_unset=True)
    if ch.get("is_published") and not a.is_published:
        a.published_at = _now()
    for k, v in ch.items():
        setattr(a, k, v)
    db.commit()
    return a


def delete(db: Session, user: User, ann_id: int) -> None:
    from app.core.images import delete_image

    a = _editable(db, user, ann_id)
    delete_image(a.image)
    db.delete(a)
    db.commit()


def auto_announce(db: Session, club: Club, core_team: bool) -> None:
    """FR-08: üye/çekirdek ekip alımı açılınca otomatik duyuru."""
    what = "çekirdek ekip alımı" if core_team else "üye alımı"
    db.add(
        Announcement(
            club_id=club.id,
            title=f"{club.name}: {what} başladı!",
            content=f"{club.name} kulübü {what} yapıyor. Kulüp sayfasından katılabilirsiniz.",
            announcement_type="core_team" if core_team else "club",
            is_core_team=core_team,
            published_at=_now(),
        )
    )
