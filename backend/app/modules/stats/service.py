import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.announcements.models import Announcement
from app.modules.auth.models import Student
from app.modules.clubs.models import Club, MembershipRequest
from app.modules.events.models import Event, EventRating, EventRegistration
from app.modules.events.service import sync_statuses

_cache: dict = {"at": 0.0, "data": None}


def clear_cache() -> None:
    _cache.update(at=0.0, data=None)


def _top_rated_events(db: Session):
    rows = db.execute(
        select(Event.id, Event.title, Event.club_id, func.avg(EventRating.score), func.count())
        .join(EventRating, EventRating.event_id == Event.id)
        .where(Event.is_approved.is_(True))
        .group_by(Event.id)
        .order_by(func.avg(EventRating.score).desc(), func.count().desc(), Event.id)
        .limit(3)
    ).all()
    return [
        {"id": i, "title": t, "club_id": c, "average_rating": round(float(a), 1), "rating_count": n}
        for i, t, c, a, n in rows
    ]


def _popular_events(db: Session):
    rows = db.execute(
        select(Event.id, Event.title, Event.club_id, func.count(EventRegistration.id))
        .join(EventRegistration, EventRegistration.event_id == Event.id)
        .where(Event.is_approved.is_(True), EventRegistration.status == "registered")
        .group_by(Event.id)
        .order_by(func.count(EventRegistration.id).desc(), Event.id)
        .limit(3)
    ).all()
    return [{"id": i, "title": t, "club_id": c, "registrations": n} for i, t, c, n in rows]


def _public_clubs():
    return Club.is_active.is_(True), Club.is_approved.is_(True)


def _top_rated_clubs(db: Session):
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


def _popular_clubs(db: Session):
    rows = db.execute(
        select(Club.id, Club.name, func.count(MembershipRequest.id))
        .join(MembershipRequest, MembershipRequest.club_id == Club.id)
        .where(*_public_clubs(), MembershipRequest.status == "approved")
        .group_by(Club.id)
        .order_by(func.count(MembershipRequest.id).desc(), Club.id)
        .limit(3)
    ).all()
    return [{"id": i, "name": n, "members": c} for i, n, c in rows]


def _slides(db: Session):
    rows = db.scalars(
        select(Announcement)
        .where(Announcement.is_published.is_(True))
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


def home(db: Session) -> dict:
    ttl = get_settings().STATS_CACHE_SECONDS
    if ttl and _cache["data"] and time.time() - _cache["at"] < ttl:
        return _cache["data"]
    sync_statuses(db)
    data = {
        "counts": {
            "clubs": db.scalar(select(func.count()).select_from(Club).where(*_public_clubs())),
            "upcoming_events": db.scalar(
                select(func.count())
                .select_from(Event)
                .where(Event.is_approved.is_(True), Event.status == "upcoming")
            ),
            "students": db.scalar(select(func.count()).select_from(Student)),
        },
        "top_rated_events": _top_rated_events(db),
        "popular_events": _popular_events(db),
        "top_rated_clubs": _top_rated_clubs(db),
        "popular_clubs": _popular_clubs(db),
        "slides": _slides(db),
    }
    _cache.update(at=time.time(), data=data)
    return data


def my_clubs(db: Session, student: Student):
    return list(
        db.scalars(
            select(Club)
            .join(MembershipRequest, MembershipRequest.club_id == Club.id)
            .where(
                MembershipRequest.student_id == student.id,
                MembershipRequest.status == "approved",
                *_public_clubs(),
            )
            .order_by(Club.name)
        )
    )
