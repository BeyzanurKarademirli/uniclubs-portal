"""Proje ekip ilanları veri erişimi (ADR-005). Liste sorguları sabit sayıda sorgu çalıştırır
(NFR-06): sahipler ve kabul edilen üyeler tek seferde toplu yüklenir."""

from collections import defaultdict
from typing import Any

from sqlalchemy import Select, func, literal, select, update
from sqlalchemy.orm import Session

from app.core.database import count
from app.core.textsearch import contains_folded
from app.modules.auth.models import Student
from app.modules.teams.models import ProjectTeam, TeamJoinRequest


def get(db: Session, team_id: int) -> ProjectTeam | None:
    return db.get(ProjectTeam, team_id)


def lock(db: Session, team_id: int) -> ProjectTeam:
    """Kabul sayısı yarışına karşı ilan satırında yazma kilidi (kontenjan mantığıyla aynı)."""
    db.execute(update(ProjectTeam).where(ProjectTeam.id == team_id).values(id=ProjectTeam.id))
    return db.get_one(ProjectTeam, team_id, populate_existing=True)


def get_request(db: Session, request_id: int, fresh: bool = False) -> TeamJoinRequest | None:
    return db.get(TeamJoinRequest, request_id, populate_existing=fresh)


def student_of_user(db: Session, user_id: int) -> Student | None:
    return db.scalar(select(Student).where(Student.user_id == user_id))


def get_student(db: Session, student_id: int) -> Student:
    return db.get_one(Student, student_id)


def accepted_count(db: Session, team_id: int) -> int:
    return count(
        db,
        select(func.count())
        .select_from(TeamJoinRequest)
        .where(TeamJoinRequest.team_id == team_id, TeamJoinRequest.status == "approved"),
    )


def list_stmt(*, competition: str | None, role: str | None, status: str | None) -> Select[Any]:
    stmt = select(ProjectTeam)
    if competition:
        stmt = stmt.where(ProjectTeam.competition == competition)
    if status:
        stmt = stmt.where(ProjectTeam.status == status)
    wanted = (role or "").replace(",", " ").strip()  # roller virgülsüz saklanır
    if wanted:
        # tam öğe eşleşmesi: "back" "Backend"i getirmez; "%" ve "_" joker değildir
        stmt = stmt.where(
            contains_folded(
                literal(",") + ProjectTeam.needed_roles + literal(","), "," + wanted + ","
            )
        )
    return stmt.order_by(ProjectTeam.created_at.desc(), ProjectTeam.id.desc())


def owners(db: Session, owner_ids: set[int]) -> dict[int, Student]:
    if not owner_ids:
        return {}
    return {s.id: s for s in db.scalars(select(Student).where(Student.id.in_(owner_ids)))}


def approved_members(db: Session, team_ids: list[int]) -> dict[int, list[Student]]:
    out: dict[int, list[Student]] = defaultdict(list)
    if not team_ids:
        return out
    rows = db.execute(
        select(TeamJoinRequest.team_id, Student)
        .join(Student, Student.id == TeamJoinRequest.student_id)
        .where(TeamJoinRequest.team_id.in_(team_ids), TeamJoinRequest.status == "approved")
        .order_by(TeamJoinRequest.team_id, TeamJoinRequest.id)
    ).all()
    for team_id, s in rows:
        out[team_id].append(s)
    return out


def requests_stmt(team_id: int) -> Select[TeamJoinRequest, str]:
    return (
        select(TeamJoinRequest, Student.full_name)
        .join(Student, Student.id == TeamJoinRequest.student_id)
        .where(TeamJoinRequest.team_id == team_id)
        .order_by(TeamJoinRequest.applied_at, TeamJoinRequest.id)
    )


def my_requests(db: Session, student_id: int, team_ids: list[int]) -> dict[int, str]:
    from app.modules.teams.models import TeamJoinRequest

    if not team_ids:
        return {}
    rows = db.execute(
        select(TeamJoinRequest.team_id, TeamJoinRequest.status).where(
            TeamJoinRequest.student_id == student_id, TeamJoinRequest.team_id.in_(team_ids)
        )
    ).all()
    return {t: st for t, st in rows}
