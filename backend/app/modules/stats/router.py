from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student, current_user
from app.core.pagination import Page, Paging
from app.modules.auth.models import Student, User
from app.modules.clubs import service as clubs_service
from app.modules.clubs.schemas import ClubOut
from app.modules.stats import service
from app.modules.stats.schemas import HomeStats

router = APIRouter(tags=["stats"])


@router.get("/stats/home", response_model=HomeStats)
def home(db: Session = Depends(get_db)):
    return service.home(db)


@router.get("/students/me/clubs", response_model=Page[ClubOut])
def my_clubs(
    p: Paging,
    st: Student = Depends(current_student),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    items, total = service.my_clubs(db, st, p)
    # üye sayısı ve is_member diğer kulüp uçlarıyla aynı yoldan dolar (eskiden hep 0/null'dı)
    return Page[ClubOut](
        items=clubs_service.to_out(db, items, user), total=total, page=p.page, size=p.size
    )
