from fastapi import Request
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import count
from app.core.errors import AppError, conflict
from app.modules.audit import service as audit
from app.modules.auth.models import Student, User
from app.modules.notifications.service import notify
from app.modules.teams.models import ProjectTeam, TeamJoinRequest
from app.modules.teams.schemas import TeamCreate


def _roles(t: ProjectTeam) -> list[str]:
    return [r.strip() for r in t.needed_roles.split(",") if r.strip()]


def _accepted(db: Session, team_id: int) -> int:
    return count(
        db,
        select(func.count())
        .select_from(TeamJoinRequest)
        .where(TeamJoinRequest.team_id == team_id, TeamJoinRequest.status == "approved"),
    )


def _get(db: Session, team_id: int) -> ProjectTeam:
    t = db.get(ProjectTeam, team_id)
    if not t:
        raise AppError(404, "not_found", "İlan bulunamadı")
    return t


def _student_of(db: Session, user: User | None) -> Student | None:
    return db.scalar(select(Student).where(Student.user_id == user.id)) if user else None


def to_out(db: Session, t: ProjectTeam, viewer: User | None) -> dict:
    owner = db.get_one(Student, t.owner_id)
    me = _student_of(db, viewer)
    approved = (
        db.execute(
            select(Student)
            .join(TeamJoinRequest, TeamJoinRequest.student_id == Student.id)
            .where(TeamJoinRequest.team_id == t.id, TeamJoinRequest.status == "approved")
        )
        .scalars()
        .all()
    )
    is_owner = bool(me and me.id == t.owner_id)
    is_member = bool(me and any(s.id == me.id for s in approved))
    out = {
        "id": t.id,
        "title": t.title,
        "competition": t.competition,
        "description": t.description,
        "needed_roles": _roles(t),
        "needed_count": t.needed_count,
        "accepted_count": len(approved),
        "status": t.status,
        "owner_name": owner.full_name,
        "created_at": t.created_at,
        "contact_email": None,
        "members": None,
    }
    if is_owner or is_member:
        out["contact_email"] = owner.email
        out["members"] = [s.full_name for s in approved]
    return out


def list_(db: Session, *, competition, role, status, page, size):
    stmt = select(ProjectTeam)
    if competition:
        stmt = stmt.where(ProjectTeam.competition == competition)
    if status:
        stmt = stmt.where(ProjectTeam.status == status)
    if role:
        stmt = stmt.where(func.lower(ProjectTeam.needed_roles).contains(role.lower()))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(ProjectTeam.created_at.desc(), ProjectTeam.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return list(rows), total


def create(db: Session, student: Student, data: TeamCreate) -> ProjectTeam:
    t = ProjectTeam(
        owner_id=student.id,
        title=data.title,
        competition=data.competition,
        description=data.description,
        needed_roles=",".join(r.strip() for r in data.needed_roles if r.strip()),
        needed_count=data.needed_count,
    )
    db.add(t)
    db.commit()
    return t


def join(db: Session, student: Student, team_id: int, message: str) -> TeamJoinRequest:
    t = _get(db, team_id)
    if t.owner_id == student.id:
        raise AppError(403, "own_team", "Kendi ilanınıza istek gönderemezsiniz")
    if t.status != "open":
        raise conflict("İlan kapalı", "team_closed")
    r = TeamJoinRequest(team_id=team_id, student_id=student.id, message=message)
    db.add(r)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("Bu ilana zaten istek gönderdiniz", "duplicate_request") from None
    owner = db.get_one(Student, t.owner_id)
    notify(
        db,
        owner.user_id,
        "team_request",
        f"Yeni katılma isteği: {t.title}",
        f"{student.full_name} ekibinize katılmak istiyor.",
        f"/teams/{t.id}",
    )
    db.commit()
    return r


def _owner_team(db: Session, user: User, team_id: int) -> ProjectTeam:
    t = _get(db, team_id)
    me = _student_of(db, user)
    if not me or me.id != t.owner_id:
        raise AppError(403, "forbidden", "Yalnızca ilan sahibi bu işlemi yapabilir")
    return t


def requests_of(db: Session, user: User, team_id: int):
    _owner_team(db, user, team_id)
    rows = db.execute(
        select(TeamJoinRequest, Student.full_name)
        .join(Student, Student.id == TeamJoinRequest.student_id)
        .where(TeamJoinRequest.team_id == team_id)
        .order_by(TeamJoinRequest.applied_at, TeamJoinRequest.id)
    ).all()
    return [
        {
            "id": r.id,
            "team_id": r.team_id,
            "student_id": r.student_id,
            "student_name": n,
            "message": r.message,
            "status": r.status,
            "applied_at": r.applied_at,
        }
        for r, n in rows
    ]


def decide(db: Session, user: User, request_id: int, approve: bool) -> TeamJoinRequest:
    r0 = db.get(TeamJoinRequest, request_id)
    if not r0:
        raise AppError(404, "not_found", "İstek bulunamadı")
    team_id = r0.team_id
    _owner_team(db, user, team_id)
    # kabul sayısı yarışına karşı ilan satırında yazma kilidi (kontenjan mantığıyla aynı)
    db.execute(update(ProjectTeam).where(ProjectTeam.id == team_id).values(id=ProjectTeam.id))
    t = db.get_one(ProjectTeam, team_id, populate_existing=True)
    r = db.get_one(TeamJoinRequest, request_id, populate_existing=True)
    if r.status != "pending":
        db.rollback()
        raise conflict("İstek zaten karara bağlandı", "already_decided")
    if approve:
        if _accepted(db, team_id) >= t.needed_count:
            db.rollback()
            raise conflict("Ekip dolu", "team_full")
        r.status = "approved"
        db.flush()
        if _accepted(db, team_id) >= t.needed_count:
            t.status = "closed"  # ekip dolunca ilan kapanır
    else:
        r.status = "rejected"
    st = db.get_one(Student, r.student_id)
    notify(
        db,
        st.user_id,
        "team_request_result",
        f"{t.title}: isteğiniz {'kabul edildi' if approve else 'reddedildi'}",
        "",
        f"/teams/{t.id}",
    )
    db.commit()
    return r


def delete(db: Session, user: User, team_id: int, request: Request) -> None:
    t = _get(db, team_id)
    me = _student_of(db, user)
    is_owner = bool(me and me.id == t.owner_id)
    if user.role != "admin" and not is_owner:
        raise AppError(403, "forbidden", "İlanı yalnızca sahibi veya sistem yöneticisi kaldırır")
    if user.role == "admin" and not is_owner:
        audit.log(db, user, "team.remove", "project_team", t.id, t.title, request)  # FR-33
    db.delete(t)
    db.commit()
