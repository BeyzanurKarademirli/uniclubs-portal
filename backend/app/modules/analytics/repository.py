from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import Integer, RowMapping, case, cast, extract, func, select
from sqlalchemy.orm import Session

from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRating, EventRegistration, EventWaitlist

RATING_SCORES = range(1, 6)
WAIT_STATUSES = ("waiting", "promoted", "left")


def monthly_totals(
    db: Session,
    club_id: int,
    manager_id: int | None,
    date_from: date | None,
    date_to: date | None,
    now: datetime,
) -> Sequence[RowMapping]:
    scope = select(Event.id, Event.event_date, Event.ends_at).where(
        Event.club_id == club_id, Event.is_approved.is_(True)
    )
    if manager_id is not None:
        # Yetki, raporu okuyan SQL anlık görüntüsünde de geçerli olmalı (yönetici devri).
        scope = scope.where(Event.club.has(Club.manager_id == manager_id))
    if date_from is not None:
        scope = scope.where(Event.event_date >= date_from)
    if date_to is not None:
        scope = scope.where(Event.event_date <= date_to)
    events = scope.cte("analytics_events")

    # Her kaynak önce etkinlikte tek satıra düşer. Kayıt, puan ve sıra satırları çarpılmaz.
    registrations = (
        select(
            EventRegistration.event_id,
            func.count().label("registered_count"),
            func.count().filter(EventRegistration.attended.is_(True)).label("attended_count"),
        )
        .join(events, events.c.id == EventRegistration.event_id)
        .where(EventRegistration.status == "registered")
        .group_by(EventRegistration.event_id)
        .subquery()
    )
    ratings = (
        select(
            EventRating.event_id,
            *(
                func.count().filter(EventRating.score == score).label(f"rating_{score}")
                for score in RATING_SCORES
            ),
        )
        .join(events, events.c.id == EventRating.event_id)
        .group_by(EventRating.event_id)
        .subquery()
    )
    waitlist = (
        select(
            EventWaitlist.event_id,
            *(
                func.count().filter(EventWaitlist.status == status).label(f"{status}_count")
                for status in WAIT_STATUSES
            ),
        )
        .join(events, events.c.id == EventWaitlist.event_id)
        .group_by(EventWaitlist.event_id)
        .subquery()
    )

    year = cast(extract("year", events.c.event_date), Integer).label("year")
    month = cast(extract("month", events.c.event_date), Integer).label("month")
    registered = func.coalesce(registrations.c.registered_count, 0)
    attended = func.coalesce(registrations.c.attended_count, 0)
    finished = events.c.ends_at <= now
    counts = [ratings.c[f"rating_{score}"] for score in RATING_SCORES]
    counts.extend(waitlist.c[f"{status}_count"] for status in WAIT_STATUSES)
    stmt = (
        select(
            year,
            month,
            func.count().label("event_count"),
            func.sum(registered).label("registered_count"),
            func.sum(attended).label("attended_count"),
            func.sum(case((finished, registered), else_=0)).label("completed_registered_count"),
            func.sum(case((finished, registered - attended), else_=0)).label("no_show_count"),
            *(func.coalesce(func.sum(column), 0).label(column.key) for column in counts),
        )
        .select_from(events)
        .outerjoin(registrations, registrations.c.event_id == events.c.id)
        .outerjoin(ratings, ratings.c.event_id == events.c.id)
        .outerjoin(waitlist, waitlist.c.event_id == events.c.id)
        .group_by(year, month)
        .order_by(year, month)
    )
    return db.execute(stmt).mappings().all()
