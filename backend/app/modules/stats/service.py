import time

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.clock import now_tr
from app.core.config import get_settings
from app.core.pagination import PageParams, paginate_scalars
from app.modules.announcements.models import Announcement
from app.modules.auth.models import Student
from app.modules.clubs.models import Club, MembershipRequest
from app.modules.events.models import Event, EventRating, EventRegistration
from app.modules.stats import repository as repo

_cache: dict = {"at": 0.0, "data": None}


def clear_cache() -> None:
    _cache.update(at=0.0, data=None)


def home(db: Session) -> dict:
    ttl = get_settings().STATS_CACHE_SECONDS
    if ttl and _cache["data"] and time.time() - _cache["at"] < ttl:
        return _cache["data"]
    data = {
        "counts": {
            "clubs": repo.count_public_clubs(db),
            "upcoming_events": repo.count_upcoming_events(db, now_tr()),
            "students": repo.count_students(db),
        },
        "top_rated_events": repo.top_rated_events(db),
        "popular_events": repo.popular_events(db),
        "top_rated_clubs": repo.top_rated_clubs(db),
        "popular_clubs": repo.popular_clubs(db),
        "slides": repo.slides(db),
    }
    _cache.update(at=time.time(), data=data)
    return data


def my_clubs(db: Session, student: Student, p: PageParams):
    return paginate_scalars(db, repo.my_clubs_stmt(student.id), p)


# --- Önbellek geçersizleme (FR-25/FR-29: rakamlar tutarlı) ---
# Ana sayfayı etkileyen bir kayıt eklenir/değişir/silinirse işlem commit edildiği anda
# önbellek temizlenir; böylece yeni duyuru veya etkinlik 5 dk beklemeden görünür.
_WATCHED: tuple[type, ...] = (
    Announcement,
    Club,
    Event,
    EventRating,
    EventRegistration,
    MembershipRequest,
    Student,
)
_FLAG = "stats_dirty"


@event.listens_for(Session, "after_flush")
def _mark_dirty(session: Session, _ctx) -> None:
    for obj in (*session.new, *session.dirty, *session.deleted):
        if isinstance(obj, _WATCHED):
            session.info[_FLAG] = True
            return


@event.listens_for(Session, "after_bulk_update")
@event.listens_for(Session, "after_bulk_delete")
def _mark_dirty_bulk(ctx) -> None:
    ctx.session.info[_FLAG] = True


@event.listens_for(Session, "after_commit")
def _clear_on_commit(session: Session) -> None:
    if session.info.pop(_FLAG, False):
        clear_cache()


@event.listens_for(Session, "after_rollback")
def _reset_on_rollback(session: Session) -> None:
    session.info.pop(_FLAG, None)
