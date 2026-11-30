"""Ana sayfa istatistikleri veri erişimi (ADR-005)."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import count
from app.modules.announcements.models import Announcement
from app.modules.auth.models import Student, User
from app.modules.clubs.models import Club, MembershipRequest
from app.modules.events import repository as event_repo
from app.modules.events.models import Event, EventRating, EventRegistration


def count_public_clubs(db: Session) -> int:
    return count(db, select(func.count()).select_from(Club).where(*_public_clubs()))


def count_upcoming_events(db: Session, now: datetime) -> int:
    return event_repo.count_upcoming_approved(db, now)


def count_students(db: Session) -> int:
    """B10: yalnızca etkin öğrenci hesapları (silinmiş/anonim ve yönetici profilleri hariç)."""
    return count(
        db,
        select(func.count())
        .select_from(Student)
        .join(User, User.id == Student.user_id)
        .where(User.role == "student", User.is_active.is_(True)),
    )


def my_clubs_stmt(student_id: int):
    return (
        select(Club)
        .join(MembershipRequest, MembershipRequest.club_id == Club.id)
        .where(
            MembershipRequest.student_id == student_id,
            MembershipRequest.status == "approved",
            *_public_clubs(),
        )
        .order_by(Club.name, Club.id)
    )


def top_rated_events(db: Session):
    rows = db.execute(
        select(Event.id, Event.title, Event.club_id, func.avg(EventRating.score), func.count())
        .join(EventRating, EventRating.event_id == Event.id)
        .join(Club, Club.id == Event.club_id)
        .where(Event.is_approved.is_(True), *_public_clubs())
        .group_by(Event.id)
        .order_by(func.avg(EventRating.score).desc(), func.count().desc(), Event.id)
        .limit(3)
    ).all()
    return [
        {"id": i, "title": t, "club_id": c, "average_rating": round(float(a), 1), "rating_count": n}
        for i, t, c, a, n in rows
    ]


def popular_events(db: Session):
    rows = db.execute(
        select(Event.id, Event.title, Event.club_id, func.count(EventRegistration.id))
        .join(EventRegistration, EventRegistration.event_id == Event.id)
        .join(Club, Club.id == Event.club_id)
        .where(
            Event.is_approved.is_(True), EventRegistration.status == "registered", *_public_clubs()
        )
        .group_by(Event.id)
        .order_by(func.count(EventRegistration.id).desc(), Event.id)
        .limit(3)
    ).all()
    return [{"id": i, "title": t, "club_id": c, "registrations": n} for i, t, c, n in rows]


def _public_clubs():
    return Club.is_active.is_(True), Club.is_approved.is_(True)


def top_rated_clubs(db: Session):
    rows = db.execute(
        select(Club.id, Club.name, func.avg(EventRating.score), func.count())
        .join(Event, Event.club_id == Club.id)
        .join(EventRating, EventRating.event_id == Event.id)
        .where(*_public_clubs(), Event.is_approved.is_(True))
        .group_by(Club.id)
        .order_by(func.avg(EventRating.score).desc(), func.count().desc(), Club.id)
        .limit(3)
    ).all()
    return [
        {"id": i, "name": n, "average_rating": round(float(a), 1), "rating_count": c}
        for i, n, a, c in rows
    ]


def popular_clubs(db: Session):
    rows = db.execute(
        select(Club.id, Club.name, func.count(MembershipRequest.id))
        .join(MembershipRequest, MembershipRequest.club_id == Club.id)
        .where(*_public_clubs(), MembershipRequest.status == "approved")
        .group_by(Club.id)
        .order_by(func.count(MembershipRequest.id).desc(), Club.id)
        .limit(3)
    ).all()
    return [{"id": i, "name": n, "members": c} for i, n, c in rows]


def slides(db: Session):
    rows = db.scalars(
        select(Announcement)
        .where(
            Announcement.is_published.is_(True),
            Announcement.club_id.is_(None)
            | Announcement.club_id.in_(select(Club.id).where(*_public_clubs())),
        )
        .order_by(Announcement.published_at.desc(), Announcement.id.desc())
        .limit(20)  # FR-25: slayt en yeni 20 öğeyle sınırlı
    ).all()
    return [
        {
            "id": a.id,
            "title": a.title,
            "type": a.announcement_type,
            "image": a.image,
            "club_id": a.club_id,
            "published_at": a.published_at,
        }
        for a in rows
    ]
