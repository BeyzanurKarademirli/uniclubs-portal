from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import count
from app.core.textsearch import contains_folded
from app.modules.clubs.models import Club


def get(db: Session, club_id: int) -> Club | None:
    return db.get(Club, club_id)


def list_clubs(
    db: Session,
    *,
    only_public: bool,
    category: str | None,
    is_recruiting: bool | None,
    q: str | None,
    page: int,
    size: int,
) -> tuple[list[Club], int]:
    stmt = select(Club)
    if only_public:
        stmt = stmt.where(Club.is_active.is_(True), Club.is_approved.is_(True))
    if category:
        stmt = stmt.where(Club.category == category)
    if is_recruiting is not None:
        stmt = stmt.where(Club.is_recruiting.is_(is_recruiting))
    if q:
        stmt = stmt.where(contains_folded(Club.name, q))
    total = count(db, select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Club.name).offset((page - 1) * size).limit(size)).all()
    return list(rows), total


def member_counts(db: Session, club_ids: list[int]) -> dict[int, int]:
    from app.modules.clubs.models import MembershipRequest

    if not club_ids:
        return {}
    rows = db.execute(
        select(MembershipRequest.club_id, func.count())
        .where(MembershipRequest.club_id.in_(club_ids), MembershipRequest.status == "approved")
        .group_by(MembershipRequest.club_id)
    ).all()
    return {c: n for c, n in rows}


def memberships_of(db: Session, user_id: int, club_ids: list[int]) -> set[int]:
    from app.modules.auth.models import Student
    from app.modules.clubs.models import MembershipRequest

    if not club_ids:
        return set()
    return set(
        db.scalars(
            select(MembershipRequest.club_id)
            .join(Student, Student.id == MembershipRequest.student_id)
            .where(
                Student.user_id == user_id,
                MembershipRequest.club_id.in_(club_ids),
                MembershipRequest.status == "approved",
            )
        )
    )


def manager_emails(db: Session, manager_ids: list[int]) -> dict[int, str]:
    from app.modules.auth.models import User

    if not manager_ids:
        return {}
    return {
        i: e for i, e in db.execute(select(User.id, User.email).where(User.id.in_(manager_ids)))
    }


def image_urls(db: Session, club_id: int) -> list[str]:
    """Kulübün logosu ile etkinlik ve duyuru görselleri (kulüp silinirken dosyalar temizlenir)."""
    from app.modules.announcements.models import Announcement
    from app.modules.events.models import Event

    urls = [
        *db.scalars(select(Club.logo).where(Club.id == club_id)),
        *db.scalars(select(Event.image).where(Event.club_id == club_id)),
        *db.scalars(select(Announcement.image).where(Announcement.club_id == club_id)),
    ]
    return [u for u in urls if u]


def user_by_email(db: Session, email: str):
    from app.modules.auth.models import User

    return db.scalar(select(User).where(User.email == email.lower()))


def club_of_manager(db: Session, user_id: int) -> Club | None:
    return db.scalar(select(Club).where(Club.manager_id == user_id))


def categories(db: Session) -> list[str]:
    return list(
        db.scalars(
            select(Club.category)
            .where(Club.is_active.is_(True), Club.is_approved.is_(True))
            .distinct()
            .order_by(Club.category)
        )
    )
