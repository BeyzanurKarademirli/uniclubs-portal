from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student, current_user, optional_user
from app.core.pagination import Page, Paging
from app.core.validation import IdPath, ShortQ
from app.modules.auth.models import Student, User
from app.modules.teams import service
from app.modules.teams.schemas import (
    Competition,
    JoinIn,
    JoinRequestOut,
    TeamCreate,
    TeamJoinApprovedOut,
    TeamJoinPendingOut,
    TeamJoinRejectedOut,
    TeamOut,
    TeamPage,
)

router = APIRouter(prefix="/teams", tags=["teams"])


@router.get("", response_model=TeamPage)
def list_(
    competition: Competition | None = None,
    role: ShortQ = None,
    status: str | None = Query(None, pattern="^(open|closed)$"),
    *,
    p: Paging,
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    rows, total = service.list_(db, p, competition=competition, role=role, status=status)
    return TeamPage(
        items=service.to_out_many(db, rows, user), total=total, page=p.page, size=p.size
    )


@router.get("/{team_id}", response_model=TeamOut)
def get(team_id: IdPath, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    return service.to_out(db, service.get(db, team_id), user)


@router.post("", response_model=TeamOut, status_code=201)
def create(
    data: TeamCreate,
    st: Student = Depends(current_student),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return service.to_out(db, service.create(db, st, data), user)


@router.post("/{team_id}/join", status_code=201, responses={201: {"model": TeamJoinPendingOut}})
def join(
    team_id: IdPath,
    data: JoinIn,
    st: Student = Depends(current_student),
    db: Session = Depends(get_db),
):
    service.join(db, st, team_id, data.message)
    return {"status": "pending"}


@router.get(
    "/{team_id}/requests",
    response_model=Page[JoinRequestOut],
    responses={403: {"description": "Başvurulara yalnızca ekip sahibi erişebilir."}},
)
def requests_(
    team_id: IdPath, p: Paging, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    items, total = service.requests_of(db, user, team_id, p)
    return Page[JoinRequestOut](items=items, total=total, page=p.page, size=p.size)


@router.post("/requests/{request_id}/approve", responses={200: {"model": TeamJoinApprovedOut}})
def approve(request_id: IdPath, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"status": service.decide(db, user, request_id, True).status}


@router.post("/requests/{request_id}/reject", responses={200: {"model": TeamJoinRejectedOut}})
def reject(request_id: IdPath, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"status": service.decide(db, user, request_id, False).status}


@router.delete("/{team_id}", status_code=204)
def delete(
    team_id: IdPath,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    service.delete(db, user, team_id, request)
