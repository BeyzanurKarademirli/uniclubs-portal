from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import count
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
        stmt = stmt.where(func.lower(Club.name).contains(q.lower()))
    total = count(db, select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Club.name).offset((page - 1) * size).limit(size)).all()
    return list(rows), total
