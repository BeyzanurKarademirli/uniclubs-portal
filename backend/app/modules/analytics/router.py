from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.core.validation import IdPath
from app.modules.analytics import service
from app.modules.analytics.schemas import AnalyticsErrorResponse, ClubAnalytics
from app.modules.auth.models import User

router = APIRouter(tags=["analytics"])


@router.get(
    "/clubs/{club_id}/analytics",
    response_model=ClubAnalytics,
    responses={
        401: {"model": AnalyticsErrorResponse, "description": "Giriş gerekli."},
        403: {"model": AnalyticsErrorResponse, "description": "Kulüp analitiğine erişim yok."},
        404: {"model": AnalyticsErrorResponse, "description": "Kulüp bulunamadı."},
    },
)
def get_club_analytics(
    club_id: IdPath,
    response: Response,
    user: Annotated[User, Depends(require_role("club_manager", "admin"))],
    db: Annotated[Session, Depends(get_db)],
    date_from: Annotated[
        date | None, Query(description="İlk etkinlik günü, dahil (Türkiye).")
    ] = None,
    date_to: Annotated[
        date | None, Query(description="Son etkinlik günü, dahil (Türkiye).")
    ] = None,
) -> ClubAnalytics:
    report = service.for_club(db, user, club_id, date_from, date_to)
    response.headers["Cache-Control"] = "private, no-store"
    return report
