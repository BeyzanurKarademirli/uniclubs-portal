from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student, require_role
from app.core.pagination import Page, Paging
from app.core.validation import IdPath, SearchQ
from app.modules.auth.models import Student, User
from app.modules.events.service import compute_status
from app.modules.registrations import service

router = APIRouter(tags=["registrations"])


class RegOut(BaseModel):
    event_id: IdPath
    status: str  # registered | waiting
    attended: bool = False
    position: int | None = None  # yalnızca status=waiting iken dolu


class MyRegOut(BaseModel):
    event_id: IdPath
    title: str
    event_date: str
    event_time: str
    event_status: str
    status: str  # registered | waiting (B2)
    attended: bool
    position: int | None = None  # yalnızca status=waiting ve etkinlik başlamamışken


class AttendeeOut(BaseModel):
    student_id: IdPath
    full_name: str
    department: str
    attended: bool


class AttendeePage(Page[AttendeeOut]):
    """Yoklama ekranı (B8): sayfadan bağımsız toplam kayıtlı ve gelen sayısı."""

    registered_count: int
    attended_count: int


class WaitOut(BaseModel):
    position: int | None


@router.post(
    "/events/{event_id}/registrations",
    response_model=RegOut,
    status_code=201,
    responses={202: {"model": RegOut, "description": "Kontenjan dolu: bekleme listesine alındı"}},
)
def register(
    event_id: IdPath,
    response: Response,
    st: Student = Depends(current_student),
    db: Session = Depends(get_db),
):
    r = service.register(db, st, event_id)
    if r.status == "waiting":
        response.status_code = 202
    return RegOut(event_id=event_id, status=r.status, attended=r.attended, position=r.position)


@router.delete("/events/{event_id}/registrations/me", status_code=204)
def cancel(event_id: IdPath, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    service.cancel(db, st, event_id)


@router.get("/events/{event_id}/registrations", response_model=AttendeePage)
def attendees(
    event_id: IdPath,
    q: SearchQ = None,
    *,
    p: Paging,
    user: User = Depends(require_role("club_manager", "admin")),
    db: Session = Depends(get_db),
):
    """Kayıtlılar; `q` ad, öğrenci numarası veya bölümde arar."""
    rows, total, registered, attended = service.event_registrations(db, user, event_id, p, q)
    items = [
        AttendeeOut(
            student_id=s.id, full_name=s.full_name, department=s.department, attended=r.attended
        )
        for r, s in rows
    ]
    return AttendeePage(
        items=items,
        total=total,
        page=p.page,
        size=p.size,
        registered_count=registered,
        attended_count=attended,
    )


@router.get("/students/me/registrations", response_model=Page[MyRegOut])
def mine(p: Paging, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    rows, total = service.my_registrations(db, st, p)
    items = []
    for status, attended, position, e in rows:
        ev_status = compute_status(e)
        items.append(
            MyRegOut(
                event_id=e.id,
                title=e.title,
                event_date=e.event_date.isoformat(),
                event_time=e.event_time.isoformat(),
                event_status=ev_status,
                status=status,
                attended=bool(attended),
                position=position if status == "waiting" and ev_status == "upcoming" else None,
            )
        )
    return Page[MyRegOut](items=items, total=total, page=p.page, size=p.size)


@router.post("/events/{event_id}/waitlist", response_model=WaitOut, status_code=201)
def join_wait(
    event_id: IdPath, st: Student = Depends(current_student), db: Session = Depends(get_db)
):
    return WaitOut(position=service.join_waitlist(db, st, event_id))


@router.delete("/events/{event_id}/waitlist/me", status_code=204)
def leave_wait(
    event_id: IdPath, st: Student = Depends(current_student), db: Session = Depends(get_db)
):
    service.leave_waitlist(db, st, event_id)


@router.get("/events/{event_id}/waitlist/me", response_model=WaitOut)
def my_position(
    event_id: IdPath, st: Student = Depends(current_student), db: Session = Depends(get_db)
):
    return WaitOut(position=service.position(db, event_id, st.id))
