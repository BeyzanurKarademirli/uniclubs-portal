from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student
from app.modules.auth.models import Student
from app.modules.clubs.schemas import ClubOut
from app.modules.stats import service

router = APIRouter(tags=["stats"])


@router.get("/stats/home")
def home(db: Session = Depends(get_db)):
    return service.home(db)


@router.get("/students/me/clubs", response_model=list[ClubOut])
def my_clubs(st: Student = Depends(current_student), db: Session = Depends(get_db)):
    return service.my_clubs(db, st)
