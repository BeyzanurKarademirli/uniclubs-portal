from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.errors import AppError, conflict
from app.core.pagination import PageParams, paginate_rows
from app.core.permissions import can_manage_club
from app.modules.auth import repository as auth_repo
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

    `joining`: kayıt/bekleme için etkinlik onaylı, kulüp de aktif ve onaylı olmalı (N4); iptal ve
    bekleme listesinden çıkış her zaman serbesttir (yeniden onaya düşen etkinlikte de).
    """
    e = event_repo.lock(db, event_id)
    if not e or (joining and not (e.is_approved and event_repo.club_is_public(e))):
        db.rollback()
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    return e


def _lock_active_user(db: Session, student: Student) -> None:
    """Kayıt/bekleme girişi: kullanıcıyı PAYLAŞIMLI kilitler (hesap kapatma FOR UPDATE alır) ve
    kilit sonrası `is_active`'i yeniden okur; kapanan hesaba kayıt/bekleme satırı eklenmez.
    Kilit sırası kullanıcı -> etkinlik; kilitler `lock_event`ten ÖNCE alınmalıdır."""
    u = auth_repo.lock_user(db, student.user_id)
    if not u or not u.is_active:
        db.rollback()
        raise AppError(401, "unauthenticated", "Giriş gerekli")


def _upsert_registration(db: Session, event_id: int, student_id: int) -> EventRegistration:
    reg = repo.get_registration(db, event_id, student_id)
    if reg:
        reg.status, reg.registered_at = "registered", _now()
        if not reg.attended:  # R4-X-004: yoklama kanıtı yeniden kayıtta silinmez
            reg.attended_at = None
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
    _lock_active_user(db, student)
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
    if reg.attended or repo.has_certificate(db, event_id, student.id):
        # R4-X-004: yoklama/sertifika kaydı olan katılım iptal edilemez (kanıt korunur)
        db.rollback()
        raise conflict("Yoklaması alınmış kayıt iptal edilemez", "attendance_recorded")
    reg.status = "cancelled"
    db.flush()
    promoted = promote_waiting(db, e)
    db.commit()
    return promoted


def join_waitlist(db: Session, student: Student, event_id: int) -> int:
    _lock_active_user(db, student)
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
    """Etkinlik kilidi alınır ve koşullu UPDATE yapılır: eşzamanlı yükseltmeyle (promote) çakışırsa
    satır artık `waiting` değildir ve 404 döner; yükselen kaydın üzerine `left` yazılmaz."""
    if not event_repo.lock(db, event_id):
        db.rollback()
        raise AppError(404, "not_found", "Bekleme kaydı bulunamadı")
    if repo.leave_waiting(db, event_id, student.id) != 1:
        db.rollback()
        raise AppError(404, "not_found", "Bekleme kaydı bulunamadı")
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
    if not can_manage_club(user, club, require_active=False):  # okuma: pasif kulüp de görür
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    rows, total = paginate_rows(db, repo.attendees_stmt(event_id, q), p)
    return rows, total, repo.registered_count(db, event_id), repo.attended_count(db, event_id)


def release_all(db: Session, student: Student) -> list[int]:
    """Hesap kapanırken (B1, N1): başlamamış etkinliklerdeki kayıtlar iptal edilir, her
    boşalan koltuk sıradaki bekleyene geçer (FR-17); bekleme sıraları bırakılır. Yoklaması ya
    da sertifikası olan kayıt (R4-X-004) tarihten bağımsız olarak iptal edilmez: adsız kalır.

    Geçmiş kayıtlar ve sertifikalar adsız olarak kalır (§13). Çağıran commit eder ve kullanıcı
    satırını önceden kilitlemiş olmalıdır (`close_account`). Etkinlikler artan kimlikle kilitlenir,
    kayıtlar kilitlerden SONRA yeniden okunur: eşzamanlı bir yükseltmenin (promote) yeni açtığı
    kayıt kaçmaz.
    """
    from app.core.clock import now_tr

    now = now_tr()
    event_ids = sorted(
        {
            *repo.upcoming_registration_event_ids(db, student.id, now),
            *repo.waiting_event_ids(db, student.id),
        }
    )
    locked = {eid: event_repo.lock(db, eid) for eid in event_ids}
    for w in repo.waiting_rows(
        db, student.id
    ):  # önce bekleme sıraları: kendi koltuğuna yükselmesin
        w.status = "left"
    db.flush()
    promoted: list[int] = []
    for reg in repo.upcoming_registrations(db, student.id, now):
        reg.status = "cancelled"
        db.flush()
        e = locked.get(reg.event_id) or event_repo.lock(db, reg.event_id)
        if e is not None:
            promoted += promote_waiting(db, e)
    return promoted


def promote_open_seats(db: Session, now=None) -> int:
    """Bakım işi (B3): kontenjanı boş ama bekleyeni olan başlamamış etkinliklerde bekleyenleri
    yükseltir. `first_waiting`, kullanıcı satırı başka işlemde kilitliyse (çıkış, parola, kapanış)
    o bekleyeni atlar; koltuk boş kalmasın diye bekleyen sonraki turda sırasını koruyarak yükselir.

    Her etkinlik KENDİ işleminde ve etkinlik kilidi altında işlenir (kilit sırası: kullanıcı ->
    etkinlik; önceki bakım adımlarının kilitleri commit ile bırakılmış olmalıdır). Terfi eden
    sayısı döner; bir etkinlikteki hata diğerlerini düşürmez.
    """
    import logging

    from app.core.clock import now_tr

    log = logging.getLogger("uniclubs.jobs")
    now = now or now_tr()
    total = 0
    for eid in repo.events_with_open_seats(db, now):
        try:
            e = event_repo.lock(db, eid)  # işlemin ilk yazması: etkinlik satır kilidi
            if e is not None:
                total += len(promote_waiting(db, e))
            db.commit()
        except Exception:  # noqa: BLE001 — bir etkinlik diğerlerini düşürmesin
            db.rollback()
            log.exception("Bakım: bekleyen yükseltilemedi (event_id=%s)", eid)
    return total


def release_inactive(db: Session, now=None) -> int:
    """Bakım işi: hesabı kapalı kullanıcıların başlamamış etkinlikteki kayıt/bekleme artıklarını
    temizler ve koltukları sıradakine verir. Temizlenen öğrenci sayısını döner."""
    from app.core.clock import now_tr

    n = 0
    for sid in repo.inactive_students_with_presence(db, now or now_tr()):
        st = db.get(Student, sid)
        if st is None:
            continue
        auth_repo.lock_user(db, st.user_id, exclusive=True)
        release_all(db, st)
        n += 1
    return n
