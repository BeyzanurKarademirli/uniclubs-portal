from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student
from app.core.pagination import Page, Paging
from app.modules.auth.models import Student
from app.modules.badges import repository as repo
from app.modules.badges.schemas import BadgeOut

router = APIRouter(prefix="/students/me", tags=["badges"])


@router.get("/badges", response_model=Page[BadgeOut])
def my_badges(
    response: Response,
    page: Paging,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Page[BadgeOut]:
    response.headers["Cache-Control"] = "private, no-store"
    items, total = repo.list_earned(db, student.id, page)
    return Page[BadgeOut](items=items, total=total, page=page.page, size=page.size)
