from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict
from app.core.pagination import PageParams, paginate_rows
from app.core.permissions import authorize_club_manager
from app.modules.audit import service as audit
from app.modules.auth.models import Student, User
from app.modules.clubs.models import (
    CORE_TEAM_DEPARTMENTS,
    Club,
    CoreTeamApplication,
    MembershipRequest,
)
from app.modules.memberships import repository as repo
from app.modules.notifications.service import notify


def _public_club(db: Session, club_id: int) -> Club:
    club = repo.get_club(db, club_id)
    if not club or not (club.is_active and club.is_approved):
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    return club


def authorize_club(db: Session, user: User, club_id: int, *, write: bool = False) -> Club:
    """Admin tüm kulüplere, kulüp yöneticisi yalnızca kendi kulübüne erişir; yazma (üye çıkarma,
    başvuru kararı) için kulüp ayrıca aktif olmalıdır (#26)."""
    return authorize_club_manager(user, repo.get_club(db, club_id), require_active=write)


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
    m = repo.get_membership(db, club_id, student.id)
    if not m:
        raise AppError(404, "not_found", "Üyelik bulunamadı")
    db.delete(m)
    db.commit()


def list_members(db: Session, user: User, club_id: int, p: PageParams):
    authorize_club(db, user, club_id)
    rows, total = paginate_rows(db, repo.members_stmt(club_id), p)
    items = [
        {"student_id": s.id, "full_name": s.full_name, "department": s.department, "status": st}
        for s, st in rows
    ]
    return items, total


def remove_member(db: Session, user: User, club_id: int, student_id: int, request: Request) -> None:
    authorize_club(db, user, club_id, write=True)
    m = repo.get_membership(db, club_id, student_id)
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


def list_applications(
    db: Session, user: User, club_id: int, p: PageParams, status: str | None = None
):
    authorize_club(db, user, club_id)
    rows, total = paginate_rows(db, repo.applications_stmt(club_id, status), p)
    items = [
        {
            "id": a.id,
            "club_id": a.club_id,
            "student_id": a.student_id,
            "department": a.department,
            "status": a.status,
            "applied_at": a.applied_at,
            "student_name": name,
            "student_department": dept,
        }
        for a, name, dept in rows
    ]
    return items, total


def my_applications(db: Session, student: Student, p: PageParams, club_id: int | None = None):
    """FR-11: başvuran öğrenci başvurularının durumunu kendi panelinde görür."""
    rows, total = paginate_rows(db, repo.my_applications_stmt(student.id, club_id), p)
    items = [
        {
            "id": a.id,
            "club_id": a.club_id,
            "club_name": name,
            "department": a.department,
            "status": a.status,
            "applied_at": a.applied_at,
        }
        for a, name in rows
    ]
    return items, total


def decide(db: Session, user: User, app_id: int, approve: bool, request: Request):
    app = repo.get_application(db, app_id)
    if not app:
        raise AppError(404, "not_found", "Başvuru bulunamadı")
    club = authorize_club(db, user, app.club_id, write=True)
    if app.status != "pending":
        raise conflict("Başvuru zaten karara bağlandı", "already_decided")
    app.status = "approved" if approve else "rejected"
    audit.log(db, user, f"core_team.{app.status}", "core_team_application", app.id, "", request)
    st = repo.get_student(db, app.student_id)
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
