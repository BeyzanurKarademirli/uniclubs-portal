from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.core.pagination import MAX_PAGE, PageParams, Paging
from app.core.validation import IdPath, IdQuery, InputModel, SearchQ, ShortQ
from app.modules.admin import service
from app.modules.admin.schemas import (
    AdminStats,
    AuditPage,
    PendingOut,
    StudentCreate,
    StudentOut,
    StudentPage,
    StudentUpdate,
)
from app.modules.auth.models import User

router = APIRouter(tags=["admin"])
ADMIN = require_role("admin")


class RejectIn(InputModel):
    reason: str = Field(default="", max_length=500)


@router.get("/admin/stats", response_model=AdminStats)
def stats(_: User = Depends(ADMIN), db: Session = Depends(get_db)):
    return service.stats(db)


@router.get("/admin/pending", response_model=PendingOut)
def pending(_: User = Depends(ADMIN), db: Session = Depends(get_db)):
    return service.pending(db)


@router.post("/events/{event_id}/reject", status_code=204)
def reject_event(
    event_id: IdPath,
    request: Request,
    data: RejectIn | None = None,
    admin: User = Depends(ADMIN),
    db: Session = Depends(get_db),
):
    service.reject_event(db, admin, event_id, data.reason if data else "", request)


@router.get("/admin/audit-log", response_model=AuditPage)
def audit_log(
    actor_id: IdQuery = None,
    action: ShortQ = None,
    target_type: ShortQ = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    page: int = Query(1, ge=1, le=MAX_PAGE),
    size: int = Query(50, ge=1, le=200),
    _: User = Depends(ADMIN),
    db: Session = Depends(get_db),
):
    items, total = service.list_audit(
        db,
        PageParams(page=page, size=size),
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        date_from=date_from,
        date_to=date_to,
    )
    return AuditPage(items=items, total=total, page=page, size=size)


@router.get("/students", response_model=StudentPage)
def list_students(
    q: SearchQ = None,
    *,
    p: Paging,
    _: User = Depends(ADMIN),
    db: Session = Depends(get_db),
):
    items, total = service.list_students(db, q, p)
    return StudentPage(items=items, total=total, page=p.page, size=p.size)


@router.get("/students/{student_id}", response_model=StudentOut)
def get_student(student_id: IdPath, _: User = Depends(ADMIN), db: Session = Depends(get_db)):
    return service.get_student(db, student_id)


@router.post("/students", response_model=StudentOut, status_code=201)
def create_student(
    data: StudentCreate,
    request: Request,
    admin: User = Depends(ADMIN),
    db: Session = Depends(get_db),
):
    return service.create_student(db, admin, data, request)


@router.patch("/students/{student_id}", response_model=StudentOut)
def update_student(
    student_id: IdPath,
    data: StudentUpdate,
    request: Request,
    admin: User = Depends(ADMIN),
    db: Session = Depends(get_db),
):
    return service.update_student(db, admin, student_id, data, request)


@router.delete("/students/{student_id}", status_code=204)
def delete_student(
    student_id: IdPath,
    request: Request,
    admin: User = Depends(ADMIN),
    db: Session = Depends(get_db),
):
    service.delete_student(db, admin, student_id, request)
