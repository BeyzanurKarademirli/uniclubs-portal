from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_user
from app.core.errors import AppError
from app.modules.auth.models import User
from app.modules.notifications import service
from app.modules.notifications.models import Notification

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
    unread_only: bool = False,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    stmt = select(Notification).where(Notification.user_id == user.id)  # yalnızca kendi
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return NotifPage(
        items=rows, total=total, unread=service.unread_count(db, user.id), page=page, size=size
    )


@router.patch("/{notif_id}/read", response_model=NotifOut)
def read(notif_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, notif_id)
    if not n or n.user_id != user.id:
        raise AppError(404, "not_found", "Bildirim bulunamadı")
    n.is_read = True
    db.commit()
    return n


@router.post("/read-all", status_code=204)
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.query(Notification).filter_by(user_id=user.id, is_read=False).update({"is_read": True})
    db.commit()


@router.get("/settings", response_model=Prefs)
def get_settings_(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.get_prefs(db, user.id)


@router.put("/settings", response_model=Prefs)
def put_settings(data: Prefs, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = service.get_prefs(db, user.id)
    p.email_enabled = data.email_enabled
    db.commit()
    return p
