from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.auth.models import User
from app.modules.clubs.models import Club
from app.modules.meetings.models import MeetingSummary
from app.modules.meetings.schemas import MeetingCreate, MeetingUpdate


def _club(db: Session, club_id: int) -> Club:
    c = db.get(Club, club_id)
    if not c:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    return c


def _can_manage(user: User | None, club: Club) -> bool:
    return bool(user and (user.role == "admin" or club.manager_id == user.id))


def list_(db: Session, user: User | None, club_id: int) -> list[MeetingSummary]:
    club = _club(db, club_id)
    stmt = select(MeetingSummary).where(MeetingSummary.club_id == club_id)
    if not _can_manage(user, club):
        if not (club.is_active and club.is_approved):
            raise AppError(404, "not_found", "Kulüp bulunamadı")
        stmt = stmt.where(MeetingSummary.is_public.is_(True))  # FR-35
    return list(
        db.scalars(stmt.order_by(MeetingSummary.meeting_date.desc(), MeetingSummary.id.desc()))
    )


def create(db: Session, user: User, club_id: int, data: MeetingCreate) -> MeetingSummary:
    club = _club(db, club_id)
    if not _can_manage(user, club):
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    m = MeetingSummary(club_id=club_id, created_by=user.id, **data.model_dump())
    db.add(m)
    db.commit()
    return m


def _owned(db: Session, user: User, meeting_id: int) -> MeetingSummary:
    m = db.get(MeetingSummary, meeting_id)
    if not m:
        raise AppError(404, "not_found", "Toplantı özeti bulunamadı")
    if not _can_manage(user, _club(db, m.club_id)):
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    return m


def update(db: Session, user: User, meeting_id: int, data: MeetingUpdate) -> MeetingSummary:
    m = _owned(db, user, meeting_id)
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.commit()
    return m


def delete(db: Session, user: User, meeting_id: int) -> None:
    m = _owned(db, user, meeting_id)
    db.delete(m)
    db.commit()
