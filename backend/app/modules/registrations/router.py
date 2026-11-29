from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student, require_role
from app.modules.auth.models import Student, User
from app.modules.registrations import service

router = APIRouter(tags=["registrations"])


class RegOut(BaseModel):
    event_id: int
    status: str
    attended: bool = False


class MyRegOut(BaseModel):
    event_id: int
    title: str
    event_date: str
    event_time: str
    status: str
    attended: bool


class AttendeeOut(BaseModel):
    student_id: int
    full_name: str
    department: str
    attended: bool


class WaitOut(BaseModel):
    position: int | None


@router.post("/events/{event_id}/registrations", response_model=RegOut, status_code=201)
def register(event_id: int, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    r = service.register(db, st, event_id)
    return RegOut(event_id=event_id, status=r.status, attended=r.attended)


@router.delete("/events/{event_id}/registrations/me", status_code=204)
def cancel(event_id: int, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    service.cancel(db, st, event_id)


@router.get("/events/{event_id}/registrations", response_model=list[AttendeeOut])
def attendees(
    event_id: int,
    user: User = Depends(require_role("club_manager", "admin")),
    db: Session = Depends(get_db),
):
    rows = service.event_registrations(db, user, event_id)
    return [
        AttendeeOut(
            student_id=s.id, full_name=s.full_name, department=s.department, attended=r.attended
        )
        for r, s in rows
    ]


@router.get("/students/me/registrations", response_model=list[MyRegOut])
def mine(st: Student = Depends(current_student), db: Session = Depends(get_db)):
    return [
        MyRegOut(
            event_id=e.id,
            title=e.title,
            event_date=e.event_date.isoformat(),
            event_time=e.event_time.isoformat(),
            status=r.status,
            attended=r.attended,
        )
        for r, e in service.my_registrations(db, st)
    ]


@router.post("/events/{event_id}/waitlist", response_model=WaitOut, status_code=201)
def join_wait(event_id: int, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    return WaitOut(position=service.join_waitlist(db, st, event_id))


@router.delete("/events/{event_id}/waitlist/me", status_code=204)
def leave_wait(
    event_id: int, st: Student = Depends(current_student), db: Session = Depends(get_db)
):
    service.leave_waitlist(db, st, event_id)


@router.get("/events/{event_id}/waitlist/me", response_model=WaitOut)
def my_position(
    event_id: int, st: Student = Depends(current_student), db: Session = Depends(get_db)
):
    return WaitOut(position=service.position(db, event_id, st.id))
