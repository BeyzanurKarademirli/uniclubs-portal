from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student, require_role
from app.core.validation import IdPath, InputModel
from app.modules.attendance import service
from app.modules.attendance.schemas import (
    AttendanceCloseOut,
    AttendanceMarkOut,
    AttendanceOpenOut,
    AttendanceTokenOut,
)
from app.modules.auth.models import Student, User

router = APIRouter(prefix="/events/{event_id}", tags=["attendance"])
MGR = require_role("club_manager", "admin")


class CheckInIn(InputModel):
    token: str = Field(max_length=500)


class MarkIn(InputModel):
    attended: bool


@router.get("/qr.png", response_class=Response, responses={200: {"content": {"image/png": {}}}})
def registration_qr(event_id: IdPath, db: Session = Depends(get_db)):
    return Response(service.registration_qr_png(db, event_id), media_type="image/png")


@router.post("/attendance/open", responses={200: {"model": AttendanceOpenOut}})
def open_(
    event_id: IdPath, request: Request, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    e = service.open_attendance(db, user, event_id, request)
    return {"open_until": e.attendance_open_until}


@router.post("/attendance/close", responses={200: {"model": AttendanceCloseOut}})
def close(
    event_id: IdPath, request: Request, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    return {"certificates_issued": service.close_attendance(db, user, event_id, request)}


@router.get("/attendance/token", responses={200: {"model": AttendanceTokenOut}})
def token(event_id: IdPath, user: User = Depends(MGR), db: Session = Depends(get_db)):
    from app.core.config import get_settings

    return {
        "token": service.current_token(db, user, event_id),
        "expires_in": get_settings().ATTENDANCE_TOKEN_TTL,
        "refresh_every": 60,
    }


@router.post("/check-in", responses={200: {"model": AttendanceMarkOut}})
def check_in(
    event_id: IdPath,
    data: CheckInIn,
    st: Student = Depends(current_student),
    db: Session = Depends(get_db),
):
    reg = service.check_in(db, st, event_id, data.token)
    return {"attended": reg.attended, "attended_at": reg.attended_at}


@router.patch("/attendance/{student_id}", responses={200: {"model": AttendanceMarkOut}})
def mark(
    event_id: IdPath,
    student_id: IdPath,
    data: MarkIn,
    request: Request,
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    reg = service.manual_mark(db, user, event_id, student_id, data.attended, request)
    return {"attended": reg.attended, "attended_at": reg.attended_at}
