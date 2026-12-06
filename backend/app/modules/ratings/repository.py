"""Puanlama veri erişimi (ADR-005)."""

from typing import Any

from sqlalchemy import Date, Select, func, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.sql import expression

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


class tr_day(expression.FunctionElement):  # noqa: N801 - SQL işlevi gibi okunur
    """UTC-naive zaman damgasının Türkiye günü (UTC+3, yaz saati yok); `rated_on` ile aynı."""

    type = Date()
    inherit_cache = True


@compiles(tr_day, "postgresql")
def _tr_day_pg(element, compiler, **kw) -> str:
    return f"CAST({compiler.process(element.clauses, **kw)} + INTERVAL '3 hours' AS DATE)"


@compiles(tr_day)
def _tr_day_default(element, compiler, **kw) -> str:
    return f"date({compiler.process(element.clauses, **kw)}, '+3 hours')"


def list_stmt(event_id: int) -> Select[Any]:
    """R4-X-013: sıra yalnız GÜN düzeyindedir (yeni gün önce), gün içinde puan ve yorum
    metnine göre; son eşitlik bozucu öğrenci kimliğidir (yorum zamanıyla ilişkisiz). Böylece
    gün içi göreli yorum sırası yoklama/kayıt sırasıyla eşleştirilemez."""
    return (
        select(EventRating)
        .where(EventRating.event_id == event_id)
        .order_by(
            tr_day(EventRating.rated_at).desc(),
            EventRating.score.desc(),
            EventRating.comment,
            EventRating.student_id,
        )
    )
