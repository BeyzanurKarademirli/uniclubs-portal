from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict
from app.core.pagination import PageParams, paginate_rows, paginate_scalars
from app.modules.audit import service as audit
from app.modules.auth.models import Student, User
from app.modules.badges import service as badges
from app.modules.notifications.service import notify
from app.modules.teams import repository as repo
from app.modules.teams.models import ProjectTeam, TeamJoinRequest
from app.modules.teams.schemas import TeamCreate


def _roles(t: ProjectTeam) -> list[str]:
    return [r.strip() for r in t.needed_roles.split(",") if r.strip()]


def get(db: Session, team_id: int) -> ProjectTeam:
    t = repo.get(db, team_id)
    if not t:
        raise AppError(404, "not_found", "İlan bulunamadı")
    return t


def _student_of(db: Session, user: User | None) -> Student | None:
    return repo.student_of_user(db, user.id) if user else None


def to_out_many(db: Session, teams: list[ProjectTeam], viewer: User | None) -> list[dict]:
    """İlanları yanıta çevirir. Sorgu sayısı ilan sayısından bağımsızdır (NFR-06)."""
    owners = repo.owners(db, {t.owner_id for t in teams})
    members = repo.approved_members(db, [t.id for t in teams])
    me = _student_of(db, viewer)
    reqs = repo.my_requests(db, me.id, [t.id for t in teams]) if me else {}
    out = []
    for t in teams:
        owner = owners[t.owner_id]
        approved = members.get(t.id, [])
        is_owner = bool(me and me.id == t.owner_id)
        is_member = bool(me and any(s.id == me.id for s in approved))
        item = {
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
            "is_owner": is_owner,
            "my_request_status": reqs.get(t.id),
        }
        if is_owner or is_member:  # iletişim bilgisi yalnızca ekibe (FR-31)
            item["contact_email"] = owner.email
            item["members"] = [s.full_name for s in approved]
        out.append(item)
    return out


def to_out(db: Session, t: ProjectTeam, viewer: User | None) -> dict:
    return to_out_many(db, [t], viewer)[0]


def list_(
    db: Session, p: PageParams, *, competition=None, role=None, status=None
) -> tuple[list[ProjectTeam], int]:
    stmt = repo.list_stmt(competition=competition, role=role, status=status)
    return paginate_scalars(db, stmt, p)


def create(db: Session, student: Student, data: TeamCreate) -> ProjectTeam:
    t = ProjectTeam(
        owner_id=student.id,
        title=data.title,
        competition=data.competition,
        description=data.description,
        # roller virgülle saklanır: rol adındaki virgül listeyi bölmesin
        needed_roles=",".join(data.needed_roles),
        needed_count=data.needed_count,
    )
    db.add(t)
    db.commit()
    return t


def join(db: Session, student: Student, team_id: int, message: str) -> TeamJoinRequest:
    t = get(db, team_id)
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
    owner = repo.get_student(db, t.owner_id)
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
    t = get(db, team_id)
    me = _student_of(db, user)
    if not me or me.id != t.owner_id:
        raise AppError(403, "forbidden", "Yalnızca ilan sahibi bu işlemi yapabilir")
    return t


def requests_of(db: Session, user: User, team_id: int, p: PageParams):
    _owner_team(db, user, team_id)
    rows, total = paginate_rows(db, repo.requests_stmt(team_id), p)
    items = [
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
    return items, total


def decide(db: Session, user: User, request_id: int, approve: bool) -> TeamJoinRequest:
    r0 = repo.get_request(db, request_id)
    if not r0:
        raise AppError(404, "not_found", "İstek bulunamadı")
    team_id = r0.team_id
    _owner_team(db, user, team_id)
    t = repo.lock(db, team_id)
    r = repo.get_request(db, request_id, fresh=True)
    assert r is not None
    if r.status != "pending":
        db.rollback()
        raise conflict("İstek zaten karara bağlandı", "already_decided")
    if approve:
        if repo.accepted_count(db, team_id) >= t.needed_count:
            db.rollback()
            raise conflict("Ekip dolu", "team_full")
        r.status = "approved"
        db.flush()
        if repo.accepted_count(db, team_id) >= t.needed_count:
            t.status = "closed"  # ekip dolunca ilan kapanır
        badges.award_team_spirit(db, r.student_id)
    else:
        r.status = "rejected"
    st = repo.get_student(db, r.student_id)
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
    t = get(db, team_id)
    me = _student_of(db, user)
    is_owner = bool(me and me.id == t.owner_id)
    if user.role != "admin" and not is_owner:
        raise AppError(403, "forbidden", "İlanı yalnızca sahibi veya sistem yöneticisi kaldırır")
    if user.role == "admin" and not is_owner:
        audit.log(db, user, "team.remove", "project_team", t.id, t.title, request)  # FR-33
    db.delete(t)
    db.commit()
