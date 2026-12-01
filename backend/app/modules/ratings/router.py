from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_student
from app.core.pagination import Paging
from app.core.validation import IdPath, InputModel
from app.modules.auth.models import Student
from app.modules.ratings import service

router = APIRouter(prefix="/events/{event_id}/ratings", tags=["ratings"])


class RatingIn(InputModel):
    score: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


class RatingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    score: int
    comment: str
    rated_at: datetime


class RatingList(BaseModel):
    average: float | None
    count: int
    items: list[RatingOut]
    total: int
    page: int
    size: int


@router.post("", response_model=RatingOut)
def post(
    event_id: IdPath,
    data: RatingIn,
    st: Student = Depends(current_student),
    db: Session = Depends(get_db),
):
    return service.rate(db, st, event_id, data.score, data.comment)


@router.get("/me", response_model=RatingOut | None)
def mine(event_id: IdPath, st: Student = Depends(current_student), db: Session = Depends(get_db)):
    """Öğrencinin bu etkinliğe verdiği puan (form mevcut puanla açılır); yoksa null."""
    return service.my_rating(db, st, event_id)


@router.get("", response_model=RatingList)
def get(event_id: IdPath, p: Paging, db: Session = Depends(get_db)):
    return service.list_ratings(db, event_id, p)
