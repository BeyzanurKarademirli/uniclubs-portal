from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_user
from app.core.pagination import Paging
from app.core.validation import IdPath
from app.modules.auth.models import User
from app.modules.notifications import service

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotifOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    type: str
    title: str
    body: str
    url: str
    is_read: bool
    created_at: datetime


class NotifPage(BaseModel):
    items: list[NotifOut]
    total: int
    unread: int
    page: int
    size: int


class Prefs(BaseModel):
    email_enabled: bool


@router.get("", response_model=NotifPage)
def list_(
    p: Paging,
    unread_only: bool = False,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    rows, total = service.list_(db, user.id, unread_only, p)
    return NotifPage(
        items=rows, total=total, unread=service.unread_count(db, user.id), page=p.page, size=p.size
    )


@router.patch("/{notif_id}/read", response_model=NotifOut)
def read(notif_id: IdPath, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.mark_read(db, user.id, notif_id)


@router.post("/read-all", status_code=204)
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.mark_all_read(db, user.id)


@router.get("/settings", response_model=Prefs)
def get_settings_(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.get_prefs(db, user.id)


@router.put("/settings", response_model=Prefs)
def put_settings(data: Prefs, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.set_prefs(db, user.id, data.email_enabled)
