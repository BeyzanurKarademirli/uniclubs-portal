from datetime import datetime

from fastapi import Request
from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import count
from app.core.errors import AppError, conflict
from app.core.security import hash_password
from app.modules.admin.schemas import StudentCreate, StudentUpdate
from app.modules.audit import service as audit
from app.modules.audit.models import AuditLog
from app.modules.auth.models import Student, User
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration
from app.modules.notifications.models import NotificationPreference
from app.modules.notifications.service import notify


def _count(db: Session, model, *where) -> int:
    return count(db, select(func.count()).select_from(model).where(*where))


def stats(db: Session) -> dict:
    recent = db.execute(
        select(Student.full_name, Event.title, EventRegistration.registered_at)
        .join(EventRegistration, EventRegistration.student_id == Student.id)
        .join(Event, Event.id == EventRegistration.event_id)
        .where(EventRegistration.status == "registered")
        .order_by(EventRegistration.registered_at.desc(), EventRegistration.id.desc())
        .limit(10)
    ).all()
    return {
        "users": {
            "total": _count(db, User),
            "students": _count(db, User, User.role == "student"),
            "club_managers": _count(db, User, User.role == "club_manager"),
            "admins": _count(db, User, User.role == "admin"),
        },
        "clubs": {
            "total": _count(db, Club),
            "approved": _count(db, Club, Club.is_approved.is_(True)),
            "pending": _count(db, Club, Club.is_approved.is_(False)),
        },
        "events": {
            "total": _count(db, Event),
            "approved": _count(db, Event, Event.is_approved.is_(True)),
            "pending": _count(db, Event, Event.is_approved.is_(False)),
        },
        "registrations": _count(db, EventRegistration, EventRegistration.status == "registered"),
        "attendances": _count(db, EventRegistration, EventRegistration.attended.is_(True)),
        "certificates": _count(db, Certificate),
        "recent_registrations": [
            {"student": n, "event": t, "registered_at": at} for n, t, at in recent
        ],
    }


def pending(db: Session) -> dict:
    clubs = db.scalars(select(Club).where(Club.is_approved.is_(False)).order_by(Club.id)).all()
    events = db.scalars(select(Event).where(Event.is_approved.is_(False)).order_by(Event.id)).all()
    return {
        "clubs": [{"id": c.id, "name": c.name, "category": c.category} for c in clubs],
        "events": [
            {
                "id": e.id,
                "title": e.title,
                "club_id": e.club_id,
                "event_date": e.event_date,
                "event_time": e.event_time,
            }
            for e in events
        ],
    }


def reject_event(db: Session, admin: User, event_id: int, reason: str, request: Request) -> None:
    e = db.get(Event, event_id)
    if not e:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    if e.is_approved:
        raise conflict("Onaylanmış etkinlik reddedilemez", "already_approved")
    club = db.get(Club, e.club_id)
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
    db.delete(e)
    db.commit()


# ---------- öğrenci CRUD (FR-45) ----------
def list_students(db: Session, q: str | None, page: int, size: int):
    stmt = select(Student)
    if q:
        like = q.lower()
        stmt = stmt.where(
            func.lower(Student.full_name).contains(like)
            | func.lower(Student.email).contains(like)
            | func.lower(func.coalesce(Student.student_id, "")).contains(like)
        )
    total = count(db, select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(Student.full_name, Student.id).offset((page - 1) * size).limit(size)
    ).all()
    return list(rows), total


def get_student(db: Session, student_id: int) -> Student:
    s = db.get(Student, student_id)
    if not s:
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
        audit.log(db, admin, "student.create", "student", user.student.id, email, request)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("E-posta veya öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    return user.student


def update_student(db: Session, admin: User, student_id: int, data: StudentUpdate, request):
    s = get_student(db, student_id)
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(s, k, v)
    audit.log(db, admin, "student.update", "student", s.id, s.email, request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("Öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    return s


def delete_student(db: Session, admin: User, student_id: int, request: Request) -> None:
    s = get_student(db, student_id)
    user = db.get_one(User, s.user_id)
    if user.role != "student":
        raise AppError(409, "not_student", "Yalnızca öğrenci hesapları silinebilir")
    audit.log(db, admin, "student.delete", "student", s.id, s.email, request)
    db.flush()
    # DB düzeyinde ON DELETE CASCADE: kayıt, üyelik, sertifika, bildirim vb. birlikte silinir
    db.execute(sa_delete(User).where(User.id == user.id))
    db.commit()
    db.expire_all()


# ---------- audit log (FR-46) ----------
def list_audit(
    db: Session,
    *,
    actor_id: int | None,
    action: str | None,
    target_type: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    page: int,
    size: int,
):
    stmt = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_id)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type)
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at <= date_to)
    total = count(db, select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    items = []
    for a, email in rows:
        a.actor_email = email  # type: ignore[attr-defined]  # yanıt şeması için geçici alan
        items.append(a)
    return items, total
