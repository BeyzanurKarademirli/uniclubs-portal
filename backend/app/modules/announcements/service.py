from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate_scalars
from app.core.patch import changes_of
from app.core.permissions import authorize_club_manager, can_manage_club
from app.modules.announcements import repository as repo
from app.modules.announcements.models import Announcement
from app.modules.announcements.schemas import AnnouncementCreate, AnnouncementUpdate
from app.modules.auth.models import User
from app.modules.clubs.models import Club

AUTO_ANNOUNCE_COOLDOWN = timedelta(hours=24)  # aynı kulüp + aynı duyuru için bekleme


def _now() -> datetime:
    return utcnow()


def _manages(
    db: Session, user: User | None, club_id: int | None, require_active: bool = False
) -> bool:
    if not user:
        return False
    if user.role == "admin":
        return True
    club = db.get(Club, club_id) if club_id else None
    return can_manage_club(user, club, require_active=require_active)


def list_(
    db: Session,
    user: User | None,
    p: PageParams,
    *,
    type=None,
    club_id=None,
    include_drafts: bool = False,
) -> tuple[list[Announcement], int]:
    stmt = repo.list_stmt(
        role=user.role if user else None,
        user_id=user.id if user else None,
        type=type,
        club_id=club_id,
        include_drafts=include_drafts,
    )
    return paginate_scalars(db, stmt, p)


def get(db: Session, ann_id: int, user: User | None) -> Announcement:
    a = repo.get(db, ann_id)
    visible = a and a.is_published and (a.club_id is None or repo.club_is_public(db, a.club_id))
    if not a or (not visible and not _manages(db, user, a.club_id)):
        raise AppError(404, "not_found", "Duyuru bulunamadı")
    return a


def create(db: Session, user: User, data: AnnouncementCreate) -> Announcement:
    t, club_id = data.announcement_type, data.club_id
    if user.role == "club_manager":
        if t in ("school", "general"):
            raise AppError(
                403, "forbidden", "Okul/genel duyuruyu yalnızca sistem yöneticisi yayınlar"
            )
        club = repo.managed_club(db, user.id)
        if not club:
            raise AppError(404, "not_found", "Kulüp bulunamadı")
        authorize_club_manager(user, club)  # pasif kulüp yöneticisi duyuru yazamaz (#26)
        club_id = club.id
    elif t in ("club", "core_team"):
        if not club_id or not repo.club_exists(db, club_id):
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
    a = repo.get(db, ann_id)
    if not a:
        raise AppError(404, "not_found", "Duyuru bulunamadı")
    if not _manages(db, user, a.club_id) or (user.role != "admin" and a.club_id is None):
        raise AppError(403, "forbidden", "Bu duyuruyu düzenleyemezsiniz")
    if user.role != "admin" and not _manages(db, user, a.club_id, require_active=True):
        raise AppError(
            403, "club_inactive", "Kulüp pasif; bu işlemi yalnızca sistem yöneticisi yapabilir"
        )
    return a


def update(db: Session, user: User, ann_id: int, data: AnnouncementUpdate) -> Announcement:
    a = _editable(db, user, ann_id)
    ch = changes_of(data)
    if ch.get("is_published") and not a.is_published:
        a.published_at = _now()
    for k, v in ch.items():
        setattr(a, k, v)
    db.commit()
    return a


def delete(db: Session, user: User, ann_id: int) -> None:
    from app.core.images import schedule_delete

    a = _editable(db, user, ann_id)
    schedule_delete(db, a.image)  # dosya commit sonrası silinir
    db.delete(a)
    db.commit()


def auto_announce(db: Session, club: Club, core_team: bool) -> None:
    """FR-08: üye/çekirdek ekip alımı açılınca otomatik duyuru."""
    what = "çekirdek ekip alımı" if core_team else "üye alımı"
    title = f"{club.name}: {what} başladı!"
    if repo.recent_exists(db, club.id, title, _now() - AUTO_ANNOUNCE_COOLDOWN):
        return  # alım düğmesi tekrar tekrar açılıp kapatılınca duyuru seli oluşmaz (#16)
    db.add(
        Announcement(
            club_id=club.id,
            title=title,
            content=f"{club.name} kulübü {what} yapıyor. Kulüp sayfasından katılabilirsiniz.",
            announcement_type="core_team" if core_team else "club",
            is_core_team=core_team,
            published_at=_now(),
        )
    )
