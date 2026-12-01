from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.errors import AppError, conflict
from app.core.pagination import PageParams, paginate_rows
from app.modules.auth.models import Student, User
from app.modules.events import repository as event_repo
from app.modules.events.models import Event, EventRegistration, EventWaitlist
from app.modules.events.service import compute_status
from app.modules.notifications.service import notify
from app.modules.registrations import repository as repo


def _now() -> datetime:
    return utcnow()


@dataclass
class RegisterResult:
    """Kayıt isteğinin sonucu: kontenjan doluysa öğrenci bekleme listesine girer (§11.3/1)."""

    status: str  # "registered" | "waiting"
    attended: bool = False
    position: int | None = None


def lock_event(db: Session, event_id: int, *, joining: bool = False) -> Event:
    """Kontenjan yarışına karşı yazma kilidi: işlemin İLK yazma ifadesi olmalı.

    `joining`: kayıt/bekleme için kulüp de aktif ve onaylı olmalı (N4); iptal her zaman serbest.
    """
    e = event_repo.lock(db, event_id)
    if not e or not e.is_approved or (joining and not event_repo.club_is_public(e)):
        db.rollback()
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    return e


def _upsert_registration(db: Session, event_id: int, student_id: int) -> EventRegistration:
    reg = repo.get_registration(db, event_id, student_id)
    if reg:
        reg.status, reg.registered_at = "registered", _now()
        reg.attended, reg.attended_at = False, None
    else:
        reg = EventRegistration(event_id=event_id, student_id=student_id)
        db.add(reg)
    return reg


def _ensure_open(db: Session, e: Event) -> None:
    if compute_status(e) != "upcoming":
        db.rollback()
        raise AppError(409, "event_started", "Etkinlik başladı; bu işlem kapalı")


def promote_waiting(db: Session, e: Event) -> list[int]:
    """Boş kontenjan kadar bekleyeni sırayla kayda alır (çağıran işlemi commit eder)."""
    promoted: list[int] = []
    free = e.max_participants - repo.registered_count(db, e.id)
    if free <= 0 or compute_status(e) != "upcoming":
        return promoted
    for w in repo.first_waiting(db, e.id, free):
        w.status, w.promoted_at = "promoted", _now()
        _upsert_registration(db, e.id, w.student_id)
        promoted.append(w.student_id)
        notify(
            db,
            repo.student_user_id(db, w.student_id),
            "waitlist_promoted",
            f"Bekleme listesinden kayıt oldunuz: {e.title}",
            "Bir kontenjan açıldı ve sıradaki sizdiniz.",
            f"/events/{e.id}",
            dedupe_key=f"promoted:{e.id}:{w.id}:{w.promoted_at.isoformat()}",
        )
    return promoted


def _enqueue(db: Session, event_id: int, student_id: int) -> int:
    """Bekleme listesine ekler (veya ayrılmış kaydı yeniden sıraya alır); sırayı döndürür."""
    w = repo.get_waitlist_row(db, event_id, student_id)
    if w and w.status == "waiting":
        db.rollback()
        raise conflict("Zaten bekleme listesindesiniz", "already_waiting")
    if w:
        w.status, w.joined_at, w.promoted_at = "waiting", _now(), None
    else:
        db.add(EventWaitlist(event_id=event_id, student_id=student_id, joined_at=_now()))
    db.flush()
    pos = position(db, event_id, student_id)
    assert pos is not None  # az önce eklendi
    return pos


def register(db: Session, student: Student, event_id: int) -> RegisterResult:
    e = lock_event(db, event_id, joining=True)
    _ensure_open(db, e)
    if repo.active_registration(db, event_id, student.id):
        db.rollback()
        raise conflict("Bu etkinliğe zaten kayıtlısınız", "already_registered")
    if repo.registered_count(db, event_id) >= e.max_participants:
        # TC-06: dolu etkinliğe kayıt isteyen öğrenci otomatik olarak bekleme listesine girer
        pos = _enqueue(db, event_id, student.id)
        db.commit()
        return RegisterResult(status="waiting", position=pos)
    reg = _upsert_registration(db, event_id, student.id)
    w = repo.waiting_row(db, event_id, student.id)
    if w:
        w.status = "left"
    db.commit()
    return RegisterResult(status=reg.status, attended=reg.attended)


def cancel(db: Session, student: Student, event_id: int) -> list[int]:
    e = lock_event(db, event_id)
    _ensure_open(db, e)
    reg = repo.active_registration(db, event_id, student.id)
    if not reg:
        db.rollback()
        raise AppError(404, "not_found", "Kayıt bulunamadı")
    reg.status = "cancelled"
    db.flush()
    promoted = promote_waiting(db, e)
    db.commit()
    return promoted


def join_waitlist(db: Session, student: Student, event_id: int) -> int:
    e = lock_event(db, event_id, joining=True)
    _ensure_open(db, e)
    if repo.active_registration(db, event_id, student.id):
        db.rollback()
        raise conflict("Bu etkinliğe zaten kayıtlısınız", "already_registered")
    if repo.registered_count(db, event_id) < e.max_participants:
        db.rollback()
        raise conflict("Kontenjan var; doğrudan kayıt olabilirsiniz", "event_not_full")
    pos = _enqueue(db, event_id, student.id)
    db.commit()
    return pos


def leave_waitlist(db: Session, student: Student, event_id: int) -> None:
    w = repo.waiting_row(db, event_id, student.id)
    if not w:
        raise AppError(404, "not_found", "Bekleme kaydı bulunamadı")
    w.status = "left"
    db.commit()


def position(db: Session, event_id: int, student_id: int) -> int | None:
    me = repo.waiting_row(db, event_id, student_id)
    if not me:
        return None
    e = event_repo.get(db, event_id)
    if not e or compute_status(e) != "upcoming":
        return None  # etkinlik başladı: bekleme listesi kapalı (§11.3/4)
    return repo.ahead_of(db, me) + 1


def my_registrations(db: Session, student: Student, p: PageParams):
    return paginate_rows(db, repo.my_registrations_stmt(student.id), p)


def event_registrations(
    db: Session, user: User, event_id: int, p: PageParams, q: str | None = None
):
    e = event_repo.get(db, event_id)
    if not e:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    club = event_repo.get_club(db, e.club_id)
    if user.role != "admin" and not (club and club.manager_id == user.id):
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    rows, total = paginate_rows(db, repo.attendees_stmt(event_id, q), p)
    return rows, total, repo.registered_count(db, event_id), repo.attended_count(db, event_id)


def release_all(db: Session, student: Student) -> list[int]:
    """Hesap kapanırken (B1, N1): başlamamış etkinliklerdeki kayıtlar iptal edilir, her
    boşalan koltuk sıradaki bekleyene geçer (FR-17); bekleme sıraları bırakılır.

    Geçmiş kayıtlar ve sertifikalar adsız olarak kalır (§13). Çağıran commit eder.
    """
    from app.core.clock import now_tr

    promoted: list[int] = []
    for reg in repo.upcoming_registrations(db, student.id, now_tr()):
        e = event_repo.lock(db, reg.event_id)  # kontenjan yarışına karşı satır kilidi
        reg.status = "cancelled"
        db.flush()
        if e is not None:
            promoted += promote_waiting(db, e)
    for w in repo.waiting_rows(db, student.id):
        w.status = "left"
    return promoted
