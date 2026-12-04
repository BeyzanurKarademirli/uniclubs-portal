from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.pagination import PageParams, paginate_scalars
from app.modules.auth.models import Student
from app.modules.badges import service as badges
from app.modules.events.models import EventRating
from app.modules.events.repository import club_is_public
from app.modules.events.service import compute_status
from app.modules.ratings import repository as repo


def rate(db: Session, student: Student, event_id: int, score: int, comment: str) -> EventRating:
    e = repo.get_event(db, event_id)
    if not e or not e.is_approved:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    if compute_status(e) != "past":
        raise AppError(409, "event_not_finished", "Etkinlik bitmeden puan verilemez")
    if not repo.attended(db, event_id, student.id):
        raise AppError(
            403, "not_attended", "Yalnızca yoklaması işaretli katılımcılar puan verebilir"
        )
    r = repo.get_rating(db, event_id, student.id)
    if r:  # kişi başına tek puan: güncellenir
        r.score, r.comment = score, comment
    else:
        r = EventRating(event_id=event_id, student_id=student.id, score=score, comment=comment)
        db.add(r)
    try:
        db.flush()
    except IntegrityError:
        # eşzamanlı ilk puan: benzersiz kısıt (etkinlik, öğrenci) yarışı kaybedeni; kazananın kaydı
        # güncellenir (kişi başına tek puan, son yazılan kazanır) ve istek 500 vermez
        db.rollback()
        r = repo.get_rating(db, event_id, student.id)
        if r is None:
            raise
        r.score, r.comment = score, comment
        db.flush()
    badges.award_critic(db, student.id)
    db.commit()
    return r


def stats(db: Session, event_ids: list[int]) -> dict[int, tuple[float | None, int]]:
    return repo.stats(db, event_ids)


def list_ratings(db: Session, event_id: int, p: PageParams) -> dict:
    e = repo.get_event(db, event_id)
    if not e or not e.is_approved or not club_is_public(e):  # pasif/onaysız kulüp: herkese kapalı
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    # KVKK (NFR-05): yorum sahibinin kimliği yanıtta yok
    items, total = paginate_scalars(db, repo.list_stmt(event_id), p)
    avg, n = stats(db, [event_id]).get(event_id, (None, 0))
    return {
        "average": avg,
        "count": n,
        "items": items,
        "total": total,
        "page": p.page,
        "size": p.size,
    }


def my_rating(db: Session, student: Student, event_id: int) -> EventRating | None:
    return repo.get_rating(db, event_id, student.id)
