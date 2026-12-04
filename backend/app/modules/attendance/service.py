import time
from datetime import datetime, timedelta
from functools import lru_cache
from io import BytesIO

import qrcode
from fastapi import Request
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.permissions import authorize_club_manager
from app.modules.attendance import repository as repo
from app.modules.audit import service as audit
from app.modules.auth.models import Student, User
from app.modules.badges import service as badges
from app.modules.certificates.repository import attended_student_ids
from app.modules.events.models import Event, EventRegistration
from app.modules.events.repository import club_is_public, has_participants
from app.modules.events.repository import lock as lock_event
from app.modules.events.service import now_tr, start_of

CLOSE_GRACE_MIN = 60  # Q3: en geç bitişten 60 dk sonra kapanır


def _signer() -> URLSafeSerializer:
    return URLSafeSerializer(get_settings().SECRET_KEY, salt="attendance-v1")


def make_token(event_id: int, now: float | None = None) -> str:
    """İmzalı, tek etkinliğe bağlı, kısa ömürlü (ATTENDANCE_TOKEN_TTL, varsayılan 120 sn) jeton.

    Jeton bir öğrenciye bağlı DEĞİLDİR (tasarım, FR-19): QR'ı gören biri TTL içinde başkasına
    iletebilir. Bilinçli kabul (NOTES.md): kayıtsız öğrenci yoklama veremez, jeton yalnız bu
    etkinlik için ve en fazla 2 dakika geçerlidir.
    """
    return _signer().dumps({"e": event_id, "t": int(now if now is not None else time.time())})


def verify_token(token: str, event_id: int, now: float | None = None) -> bool:
    try:
        data = _signer().loads(token)
    except BadSignature:
        return False
    if data.get("e") != event_id:
        return False
    age = (now if now is not None else time.time()) - data["t"]
    return 0 <= age <= get_settings().ATTENDANCE_TOKEN_TTL


@lru_cache(maxsize=512)
def _qr_png(event_id: int, frontend_url: str) -> bytes:
    url = f"{frontend_url.rstrip('/')}/events/{event_id}/register"
    buf = BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return buf.getvalue()


def registration_qr_png(db: Session, event_id: int) -> bytes:
    """Kimliksiz uç: yalnızca var olan, onaylı ve herkese açık (aktif kulüp) etkinlik için üretilir
    (rastgele kimliklerle CPU harcatılamaz); üretilen PNG önbelleğe alınır."""
    e = repo.get_event(db, event_id)
    if not e or not e.is_approved or not club_is_public(e):
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    return _qr_png(event_id, get_settings().FRONTEND_URL)


def _event(db: Session, event_id: int, *, lock: bool = False) -> Event:
    """Yoklama uçları için etkinlik: onaylı olmalı YA DA yeniden onaya düşmüş ama kayıtlısı/
    yoklaması/sertifikası olan etkinlik olmalı (B2); aksi halde yoklama yarıda kesilirdi."""
    e = lock_event(db, event_id) if lock else repo.get_event(db, event_id)
    if not e or not (e.is_approved or has_participants(db, e.id)):
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    return e


def authorize(db: Session, user: User, e: Event) -> None:
    """Yoklama yönetimi yazma işlemidir: admin ya da kendi AKTİF kulübünün yöneticisi (#26)."""
    authorize_club_manager(user, repo.get_club(db, e.club_id))


def is_open(e: Event, now: datetime | None = None) -> bool:
    return bool(e.attendance_open_until and (now or now_tr()) <= e.attendance_open_until)


def open_attendance(db: Session, user: User, event_id: int, request: Request) -> Event:
    e = _event(db, event_id, lock=True)
    authorize(db, user, e)
    now = now_tr()
    end = start_of(e) + timedelta(minutes=e.duration_minutes)
    if now < start_of(e) or now > end + timedelta(minutes=CLOSE_GRACE_MIN):
        raise AppError(
            409, "attendance_window", "Yoklama yalnızca etkinlik sırasında/sonrası 60 dk açılır"
        )
    e.attendance_open_until = end + timedelta(minutes=CLOSE_GRACE_MIN)
    audit.log(
        db, user, "attendance.open", "event", e.id, e.title, request,
        {"open_until": e.attendance_open_until.isoformat()},
    )  # fmt: skip
    db.commit()
    return e


def close_attendance(db: Session, user: User, event_id: int, request: Request) -> int:
    from app.modules.certificates.service import issue_for_event

    e = _event(db, event_id, lock=True)
    authorize(db, user, e)
    e.attendance_open_until = None
    db.flush()
    n = issue_for_event(db, e)  # idempotent: yoklamalılara bir kez
    badges.award_attendance(db, set(attended_student_ids(db, e.id)))
    audit.log(db, user, "attendance.close", "event", e.id, e.title, request, {"certificates": n})
    db.commit()
    return n


def current_token(db: Session, user: User, event_id: int) -> str:
    e = _event(db, event_id)
    authorize(db, user, e)
    if not is_open(e):
        raise AppError(409, "attendance_closed", "Yoklama açık değil")
    return make_token(event_id)


def check_in(db: Session, student: Student, event_id: int, token: str) -> EventRegistration:
    e = _event(db, event_id, lock=True)
    if not verify_token(token, event_id):
        raise AppError(403, "invalid_token", "QR geçersiz veya süresi dolmuş")
    if not is_open(e):
        raise AppError(409, "attendance_closed", "Yoklama açık değil")
    reg = repo.active_registration(db, event_id, student.id)
    if not reg:
        raise AppError(403, "not_registered", "Bu etkinliğe kayıtlı değilsiniz")
    if not reg.attended:  # idempotent: ikinci okutmada attended_at değişmez
        reg.attended, reg.attended_at = True, utcnow()
    db.commit()
    return reg


def manual_mark(
    db: Session, user: User, event_id: int, student_id: int, attended: bool, request: Request
) -> EventRegistration:
    from app.modules.certificates.service import issue_one, revoke_one

    e = _event(db, event_id, lock=True)
    authorize(db, user, e)
    if now_tr() < start_of(e):
        # başlamamış etkinlikte işaretleme sahte katılım ve erken sertifika üretirdi
        raise AppError(409, "event_not_started", "Etkinlik başlamadan yoklama işaretlenemez")
    reg = repo.active_registration(db, event_id, student_id)
    if not reg:
        raise AppError(404, "not_found", "Kayıt bulunamadı")
    if reg.attended != attended:
        reg.attended = attended
        reg.attended_at = utcnow() if attended else None
        audit.log(
            db,
            user,
            "attendance.manual",
            "student",
            student_id,
            e.title,
            request,
            {"event_id": event_id, "attended": attended},
        )
        if not is_open(e):  # yoklama kapalıysa sertifika durumu hemen eşitlenir
            db.flush()
            if attended:
                issue_one(db, e, student_id)
                badges.award_attendance(db, {student_id})
            else:
                revoke_one(db, e, student_id)
    db.commit()
    return reg
