from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict
from app.modules.audit import service as audit
from app.modules.auth.models import Student, User
from app.modules.clubs.models import (
    CORE_TEAM_DEPARTMENTS,
    Club,
    CoreTeamApplication,
    MembershipRequest,
)
from app.modules.notifications.service import notify


def _public_club(db: Session, club_id: int) -> Club:
    club = db.get(Club, club_id)
    if not club or not (club.is_active and club.is_approved):
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    return club


def authorize_club(db: Session, user: User, club_id: int) -> Club:
    """Admin tüm kulüplere, kulüp yöneticisi yalnızca kendi kulübüne erişir."""
    club = db.get(Club, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    if user.role != "admin" and club.manager_id != user.id:
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    return club


def join(db: Session, student: Student, club_id: int) -> MembershipRequest:
    _public_club(db, club_id)
    m = MembershipRequest(student_id=student.id, club_id=club_id, status="approved")
    db.add(m)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("Zaten bu kulübün üyesisiniz", "already_member") from None
    return m


def leave(db: Session, student: Student, club_id: int) -> None:
    m = db.scalar(
        select(MembershipRequest).where(
            MembershipRequest.club_id == club_id, MembershipRequest.student_id == student.id
        )
    )
    if not m:
        raise AppError(404, "not_found", "Üyelik bulunamadı")
    db.delete(m)
    db.commit()


def list_members(db: Session, user: User, club_id: int):
    authorize_club(db, user, club_id)
    rows = db.execute(
        select(Student, MembershipRequest.status)
        .join(MembershipRequest, MembershipRequest.student_id == Student.id)
        .where(MembershipRequest.club_id == club_id, MembershipRequest.status == "approved")
        .order_by(Student.full_name)
    ).all()
    return [
        {"student_id": s.id, "full_name": s.full_name, "department": s.department, "status": st}
        for s, st in rows
    ]


def remove_member(db: Session, user: User, club_id: int, student_id: int, request: Request) -> None:
    authorize_club(db, user, club_id)
    m = db.scalar(
        select(MembershipRequest).where(
            MembershipRequest.club_id == club_id, MembershipRequest.student_id == student_id
        )
    )
    if not m:
        raise AppError(404, "not_found", "Üye bulunamadı")
    audit.log(db, user, "member.remove", "student", student_id, f"club={club_id}", request)
    db.delete(m)
    db.commit()


def core_apply(db: Session, student: Student, club_id: int, department: str) -> CoreTeamApplication:
    club = _public_club(db, club_id)
    if department not in CORE_TEAM_DEPARTMENTS:
        raise AppError(
            422, "invalid_department", f"Birim şunlardan biri olmalı: {CORE_TEAM_DEPARTMENTS}"
        )
    if not club.is_core_team_recruiting:
        raise AppError(409, "not_recruiting", "Kulüp çekirdek ekip alımı yapmıyor")
    app = CoreTeamApplication(student_id=student.id, club_id=club_id, department=department)
    db.add(app)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("Bu birime zaten başvurdunuz", "duplicate_application") from None
    return app


def list_applications(db: Session, user: User, club_id: int):
    authorize_club(db, user, club_id)
    return list(
        db.scalars(
            select(CoreTeamApplication)
            .where(CoreTeamApplication.club_id == club_id)
            .order_by(CoreTeamApplication.applied_at.desc())
        )
    )


def decide(db: Session, user: User, app_id: int, approve: bool, request: Request):
    app = db.get(CoreTeamApplication, app_id)
    if not app:
        raise AppError(404, "not_found", "Başvuru bulunamadı")
    authorize_club(db, user, app.club_id)
    if app.status != "pending":
        raise conflict("Başvuru zaten karara bağlandı", "already_decided")
    app.status = "approved" if approve else "rejected"
    audit.log(db, user, f"core_team.{app.status}", "core_team_application", app.id, "", request)
    st = db.get_one(Student, app.student_id)
    club = db.get_one(Club, app.club_id)
    verdict = "onaylandı" if approve else "reddedildi"
    notify(
        db,
        st.user_id,
        "core_team_result",
        f"{club.name} çekirdek ekip başvurunuz {verdict}",
        f"Birim: {app.department}",
        "/dashboard",
    )
    db.commit()
    return app
