from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student
from app.core.pagination import Page, Paging
from app.modules.auth.models import Student
from app.modules.clubs.schemas import ClubOut
from app.modules.stats import service
from app.modules.stats.schemas import HomeStats

router = APIRouter(tags=["stats"])


@router.get("/stats/home", response_model=HomeStats)
def home(db: Session = Depends(get_db)):
    return service.home(db)


@router.get("/students/me/clubs", response_model=Page[ClubOut])
def my_clubs(p: Paging, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    items, total = service.my_clubs(db, st, p)
    return Page[ClubOut](
        items=[ClubOut.model_validate(c) for c in items], total=total, page=p.page, size=p.size
    )
