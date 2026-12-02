"""Kulüp üyeliği ve çekirdek ekip veri erişimi (ADR-005)."""

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.modules.auth.models import Student
from app.modules.clubs.models import Club, CoreTeamApplication, MembershipRequest


def get_club(db: Session, club_id: int) -> Club | None:
    return db.get(Club, club_id)


def get_membership(db: Session, club_id: int, student_id: int) -> MembershipRequest | None:
    return db.scalar(
        select(MembershipRequest).where(
            MembershipRequest.club_id == club_id, MembershipRequest.student_id == student_id
        )
    )


def members_stmt(club_id: int) -> Select[Student, str]:
    return (
        select(Student, MembershipRequest.status)
        .join(MembershipRequest, MembershipRequest.student_id == Student.id)
        .where(MembershipRequest.club_id == club_id, MembershipRequest.status == "approved")
        .order_by(Student.full_name, Student.id)
    )


def get_application(db: Session, app_id: int) -> CoreTeamApplication | None:
    return db.get(CoreTeamApplication, app_id)


def applications_stmt(
    club_id: int, status: str | None = None
) -> Select[CoreTeamApplication, str, str]:
    stmt = (
        select(CoreTeamApplication, Student.full_name, Student.department)
        .join(Student, Student.id == CoreTeamApplication.student_id)
        .where(CoreTeamApplication.club_id == club_id)
    )
    if status:
        stmt = stmt.where(CoreTeamApplication.status == status)
    return stmt.order_by(CoreTeamApplication.applied_at.desc(), CoreTeamApplication.id.desc())


def my_applications_stmt(
    student_id: int, club_id: int | None = None
) -> Select[CoreTeamApplication, str]:
    stmt = (
        select(CoreTeamApplication, Club.name)
        .join(Club, Club.id == CoreTeamApplication.club_id)
        .where(CoreTeamApplication.student_id == student_id)
    )
    if club_id:
        stmt = stmt.where(CoreTeamApplication.club_id == club_id)
    return stmt.order_by(CoreTeamApplication.applied_at.desc(), CoreTeamApplication.id.desc())


def get_student(db: Session, student_id: int) -> Student:
    return db.get_one(Student, student_id)
