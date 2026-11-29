from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.auth.models import Student
from app.modules.events.models import Event, EventRating, EventRegistration
from app.modules.events.service import compute_status


def rate(db: Session, student: Student, event_id: int, score: int, comment: str) -> EventRating:
    e = db.get(Event, event_id)
    if not e or not e.is_approved:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    if compute_status(e) != "past":
        raise AppError(409, "event_not_finished", "Etkinlik bitmeden puan verilemez")
    attended = db.scalar(
        select(EventRegistration.id).where(
            EventRegistration.event_id == event_id,
            EventRegistration.student_id == student.id,
            EventRegistration.status == "registered",
            EventRegistration.attended.is_(True),
        )
    )
    if not attended:
        raise AppError(
            403, "not_attended", "Yalnızca yoklaması işaretli katılımcılar puan verebilir"
        )
    r = db.scalar(
        select(EventRating).where(
            EventRating.event_id == event_id, EventRating.student_id == student.id
        )
    )
    if r:  # kişi başına tek puan: güncellenir
        r.score, r.comment = score, comment
    else:
        r = EventRating(event_id=event_id, student_id=student.id, score=score, comment=comment)
        db.add(r)
    db.commit()
    return r


def stats(db: Session, event_ids: list[int]) -> dict[int, tuple[float | None, int]]:
    if not event_ids:
        return {}
    rows = db.execute(
        select(EventRating.event_id, func.avg(EventRating.score), func.count())
        .where(EventRating.event_id.in_(event_ids))
        .group_by(EventRating.event_id)
    ).all()
    return {i: (round(float(a), 1), n) for i, a, n in rows}


def list_ratings(db: Session, event_id: int):
    if not db.get(Event, event_id):
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    # KVKK (NFR-05): yorum sahibinin kimliği yanıtta yok
    rows = db.scalars(
        select(EventRating)
        .where(EventRating.event_id == event_id)
        .order_by(EventRating.rated_at.desc())
    ).all()
    avg, n = stats(db, [event_id]).get(event_id, (None, 0))
    return {"average": avg, "count": n, "items": rows}
