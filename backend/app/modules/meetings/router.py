from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import optional_user, require_role
from app.core.pagination import Page, Paging
from app.core.validation import IdPath
from app.modules.auth.models import User
from app.modules.meetings import service
from app.modules.meetings.schemas import MeetingCreate, MeetingOut, MeetingUpdate

router = APIRouter(tags=["meetings"])
MGR = require_role("club_manager", "admin")


@router.get("/clubs/{club_id}/meetings", response_model=Page[MeetingOut])
def list_(
    club_id: IdPath,
    p: Paging,
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    items, total = service.list_(db, user, club_id, p)
    return Page[MeetingOut](
        items=[MeetingOut.model_validate(m) for m in items], total=total, page=p.page, size=p.size
    )


@router.post("/clubs/{club_id}/meetings", response_model=MeetingOut, status_code=201)
def create(
    club_id: IdPath, data: MeetingCreate, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    return service.create(db, user, club_id, data)


@router.patch("/meetings/{meeting_id}", response_model=MeetingOut)
def update(
    meeting_id: IdPath,
    data: MeetingUpdate,
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    return service.update(db, user, meeting_id, data)


@router.delete("/meetings/{meeting_id}", status_code=204)
def delete(meeting_id: IdPath, user: User = Depends(MGR), db: Session = Depends(get_db)):
    service.delete(db, user, meeting_id)
