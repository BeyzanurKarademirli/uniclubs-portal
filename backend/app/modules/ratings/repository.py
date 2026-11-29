"""Puanlama veri erişimi (ADR-005)."""

from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.modules.events.models import Event, EventRating, EventRegistration


def get_event(db: Session, event_id: int) -> Event | None:
    return db.get(Event, event_id)


def attended(db: Session, event_id: int, student_id: int) -> bool:
    return bool(
        db.scalar(
            select(EventRegistration.id).where(
                EventRegistration.event_id == event_id,
                EventRegistration.student_id == student_id,
                EventRegistration.status == "registered",
                EventRegistration.attended.is_(True),
            )
        )
    )


def get_rating(db: Session, event_id: int, student_id: int) -> EventRating | None:
    return db.scalar(
        select(EventRating).where(
            EventRating.event_id == event_id, EventRating.student_id == student_id
        )
    )


def stats(db: Session, event_ids: list[int]) -> dict[int, tuple[float | None, int]]:
    if not event_ids:
        return {}
    rows = db.execute(
        select(EventRating.event_id, func.avg(EventRating.score), func.count())
        .where(EventRating.event_id.in_(event_ids))
        .group_by(EventRating.event_id)
    ).all()
    return {i: (round(float(a), 1), n) for i, a, n in rows}


def list_stmt(event_id: int) -> Select[Any]:
    return (
        select(EventRating)
        .where(EventRating.event_id == event_id)
        .order_by(EventRating.rated_at.desc(), EventRating.id.desc())
    )
