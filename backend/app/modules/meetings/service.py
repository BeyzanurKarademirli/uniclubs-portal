from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.pagination import PageParams, paginate_scalars
from app.core.patch import changes_of
from app.modules.auth.models import User
from app.modules.clubs.models import Club
from app.modules.meetings import repository as repo
from app.modules.meetings.models import MeetingSummary
from app.modules.meetings.schemas import MeetingCreate, MeetingUpdate


def _club(db: Session, club_id: int) -> Club:
    c = repo.get_club(db, club_id)
    if not c:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    return c


def _can_manage(user: User | None, club: Club) -> bool:
    return bool(user and (user.role == "admin" or club.manager_id == user.id))


def list_(
    db: Session, user: User | None, club_id: int, p: PageParams
) -> tuple[list[MeetingSummary], int]:
    club = _club(db, club_id)
    manager = _can_manage(user, club)
    if not manager and not (club.is_active and club.is_approved):
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    return paginate_scalars(db, repo.list_stmt(club_id, public_only=not manager), p)


def create(db: Session, user: User, club_id: int, data: MeetingCreate) -> MeetingSummary:
    club = _club(db, club_id)
    if not _can_manage(user, club):
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    m = MeetingSummary(club_id=club_id, created_by=user.id, **data.model_dump())
    db.add(m)
    db.commit()
    return m


def _owned(db: Session, user: User, meeting_id: int) -> MeetingSummary:
    m = repo.get(db, meeting_id)
    if not m:
        raise AppError(404, "not_found", "Toplantı özeti bulunamadı")
    if not _can_manage(user, _club(db, m.club_id)):
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    return m


def update(db: Session, user: User, meeting_id: int, data: MeetingUpdate) -> MeetingSummary:
    m = _owned(db, user, meeting_id)
    for k, v in changes_of(data).items():
        setattr(m, k, v)
    db.commit()
    return m


def delete(db: Session, user: User, meeting_id: int) -> None:
    m = _owned(db, user, meeting_id)
    db.delete(m)
    db.commit()
