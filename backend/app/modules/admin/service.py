from datetime import datetime

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict
from app.core.pagination import PageParams, paginate_rows, paginate_scalars
from app.core.patch import changes_of
from app.core.security import hash_password
from app.core.validation import to_utc_naive
from app.modules.admin import repository as repo
from app.modules.admin.schemas import StudentCreate, StudentUpdate
from app.modules.audit import service as audit
from app.modules.auth.models import Student, User
from app.modules.notifications.models import NotificationPreference
from app.modules.notifications.service import notify


def stats(db: Session) -> dict:
    data = repo.system_counts(db)
    data["recent_registrations"] = [
        {"student": n, "event": t, "registered_at": at}
        for n, t, at in repo.recent_registrations(db)
    ]
    return data


def pending(db: Session) -> dict:
    return {
        "clubs": [
            {"id": c.id, "name": c.name, "category": c.category} for c in repo.pending_clubs(db)
        ],
        "events": [
            {
                "id": e.id,
                "title": e.title,
                "club_id": e.club_id,
                "club_name": e.club.name if e.club else None,
                "event_date": e.event_date,
                "event_time": e.event_time,
            }
            for e in repo.pending_events(db)
        ],
    }


def reject_event(db: Session, admin: User, event_id: int, reason: str, request: Request) -> None:
    e = repo.get_event(db, event_id)
    if not e:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    if e.is_approved:
        raise conflict("Onaylanmış etkinlik reddedilemez", "already_approved")
    from app.modules.events.repository import has_participation_records

    if has_participation_records(db, event_id=e.id):
        # silme ile aynı kural (§13, FR-22): yoklaması/sertifikası olan etkinlik silinemez
        raise AppError(
            409,
            "has_certificates",
            "Yoklaması veya sertifikası olan etkinlik reddedilip silinemez; arşivde kalır",
        )
    club = repo.get_club(db, e.club_id)
    audit.log(db, admin, "event.reject", "event", e.id, e.title, request, {"reason": reason})
    if club and club.manager_id:
        notify(
            db,
            club.manager_id,
            "event_rejected",
            f"Etkinliğiniz reddedildi: {e.title}",
            reason,
            "/club-admin/events",
        )
    from app.core.images import schedule_delete
    from app.modules.events.service import notify_cancelled

    notify_cancelled(db, e)  # düzenleme sonrası yeniden onaya düşen etkinliğin kayıtlıları olabilir
    schedule_delete(db, e.image)  # dosya commit sonrası silinir
    db.delete(e)
    db.commit()


# ---------- öğrenci CRUD (FR-45) ----------
def list_students(db: Session, q: str | None, p: PageParams):
    return paginate_scalars(db, repo.students_stmt(q), p)


def get_student(db: Session, student_id: int) -> Student:
    s = repo.get_student(db, student_id)
    if not s or not s.user.is_active:  # silinmiş (anonim) hesap yönetimde görünmez
        raise AppError(404, "not_found", "Öğrenci bulunamadı")
    return s


def create_student(db: Session, admin: User, data: StudentCreate, request: Request) -> Student:
    email = data.email.lower()
    user = User(email=email, hashed_password=hash_password(data.password), role="student")
    user.student = Student(
        full_name=data.full_name,
        student_id=data.student_id,
        department=data.department,
        faculty=data.faculty,
        grade=data.grade,
        email=email,
    )
    db.add(user)
    try:
        db.flush()
        db.add(NotificationPreference(user_id=user.id))
        audit.log(
            db, admin, "student.create", "student", user.student.id, f"user={user.id}", request
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("E-posta veya öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    return user.student


def update_student(db: Session, admin: User, student_id: int, data: StudentUpdate, request):
    s = get_student(db, student_id)
    for k, v in changes_of(data, nullable=frozenset({"student_id", "grade"})).items():
        setattr(s, k, v)
    audit.log(db, admin, "student.update", "student", s.id, f"user={s.user_id}", request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("Öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    return s


def delete_student(db: Session, admin: User, student_id: int, request: Request) -> None:
    s = get_student(db, student_id)
    user = repo.get_user(db, s.user_id)
    if user.role != "student":
        raise AppError(409, "not_student", "Yalnızca öğrenci hesapları silinebilir")
    # öz-silmeyle aynı yol (N1): gelecek kayıtlar bırakılır, kişisel veri anonimleşir,
    # sertifika doğrulama kaydı adsız kalır (§13). Kalıcı silme yapılmaz.
    audit.log(db, admin, "student.delete", "student", s.id, f"user={s.user_id}", request)
    from app.modules.auth.service import close_account

    close_account(db, user)
    db.commit()


# ---------- audit log (FR-46) ----------
def list_audit(
    db: Session,
    p: PageParams,
    *,
    actor_id: int | None,
    action: str | None,
    target_type: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
):
    stmt = repo.audit_stmt(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        date_from=to_utc_naive(date_from),  # saat dilimli girdi UTC naive'e (kayıtlar UTC naive)
        date_to=to_utc_naive(date_to),
    )
    rows, total = paginate_rows(db, stmt, p)
    items = []
    for a, email in rows:
        a.actor_email = email  # type: ignore[attr-defined]  # yanıt şeması için geçici alan
        items.append(a)
    return items, total
