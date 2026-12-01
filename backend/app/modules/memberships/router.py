from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student, require_role
from app.core.pagination import Page, Paging
from app.core.validation import IdPath, IdQuery
from app.modules.auth.models import Student, User
from app.modules.memberships import service
from app.modules.memberships.schemas import (
    CoreApplicationOut,
    CoreApplyIn,
    MemberOut,
    MembershipJoinOut,
    MyCoreApplicationOut,
)

router = APIRouter(tags=["memberships"])
MGR = require_role("club_manager", "admin")


@router.post(
    "/clubs/{club_id}/join", status_code=201, responses={201: {"model": MembershipJoinOut}}
)
def join(club_id: IdPath, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    service.join(db, st, club_id)
    return {"status": "approved"}


@router.delete("/clubs/{club_id}/membership", status_code=204)
def leave(club_id: IdPath, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    service.leave(db, st, club_id)


@router.get("/clubs/{club_id}/members", response_model=Page[MemberOut])
def members(club_id: IdPath, p: Paging, user: User = Depends(MGR), db: Session = Depends(get_db)):
    items, total = service.list_members(db, user, club_id, p)
    return Page[MemberOut](items=items, total=total, page=p.page, size=p.size)


@router.delete("/clubs/{club_id}/members/{student_id}", status_code=204)
def remove(
    club_id: IdPath,
    student_id: IdPath,
    request: Request,
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    service.remove_member(db, user, club_id, student_id, request)


@router.post("/clubs/{club_id}/core-team/apply", response_model=CoreApplicationOut, status_code=201)
def core_apply(
    club_id: IdPath,
    data: CoreApplyIn,
    st: Student = Depends(current_student),
    db: Session = Depends(get_db),
):
    return service.core_apply(db, st, club_id, data.department)


@router.get("/clubs/{club_id}/core-team/applications", response_model=Page[CoreApplicationOut])
def core_list(
    club_id: IdPath,
    status: str | None = Query(None, pattern="^(pending|approved|rejected)$"),
    *,
    p: Paging,
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    items, total = service.list_applications(db, user, club_id, p, status)
    return Page[CoreApplicationOut](
        items=[CoreApplicationOut.model_validate(a) for a in items],
        total=total,
        page=p.page,
        size=p.size,
    )


@router.get("/students/me/core-team-applications", response_model=Page[MyCoreApplicationOut])
def my_core_applications(
    club_id: IdQuery = None,
    *,
    p: Paging,
    st: Student = Depends(current_student),
    db: Session = Depends(get_db),
):
    """Öğrencinin başvuruları; `club_id` ile yalnızca o kulübünkiler (kulüp sayfası)."""
    items, total = service.my_applications(db, st, p, club_id)
    return Page[MyCoreApplicationOut](items=items, total=total, page=p.page, size=p.size)


@router.post("/core-team/{app_id}/approve", response_model=CoreApplicationOut)
def core_approve(
    app_id: IdPath, request: Request, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    return service.decide(db, user, app_id, True, request)


@router.post("/core-team/{app_id}/reject", response_model=CoreApplicationOut)
def core_reject(
    app_id: IdPath, request: Request, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    return service.decide(db, user, app_id, False, request)
