from datetime import date

from sqlalchemy.orm import Session

from app.core.clock import now_tr
from app.core.errors import AppError
from app.core.permissions import authorize_club_manager
from app.modules.analytics import repository
from app.modules.analytics.schemas import ClubAnalytics, MonthlyTrend, RatingBucket, WaitlistTotals
from app.modules.auth.models import User
from app.modules.clubs import repository as clubs


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def for_club(
    db: Session,
    user: User,
    club_id: int,
    date_from: date | None,
    date_to: date | None,
) -> ClubAnalytics:
    authorize_club_manager(user, clubs.get(db, club_id), require_active=False)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise AppError(
            422,
            "validation_error",
            "Başlangıç tarihi bitiş tarihinden sonra olamaz",
            [{"loc": ["query", "date_to"], "msg": "date_from değerinden önce olamaz"}],
        )
    manager_id = None if user.role == "admin" else user.id
    rows = repository.monthly_totals(db, club_id, manager_id, date_from, date_to, now_tr())
    trend = [
        MonthlyTrend(
            month=f"{row['year']:04d}-{row['month']:02d}",
            event_count=row["event_count"],
            registered_count=row["registered_count"],
            attended_count=row["attended_count"],
            completed_registered_count=row["completed_registered_count"],
            no_show_count=row["no_show_count"],
            no_show_rate=_rate(row["no_show_count"], row["completed_registered_count"]),
        )
        for row in rows
    ]
    distribution = [
        RatingBucket(score=score, count=sum(row[f"rating_{score}"] for row in rows))
        for score in repository.RATING_SCORES
    ]
    rating_count = sum(bucket.count for bucket in distribution)
    average_rating = (
        round(sum(bucket.score * bucket.count for bucket in distribution) / rating_count, 1)
        if rating_count
        else None
    )
    waiting, promoted, left = (
        sum(row[f"{status}_count"] for row in rows) for status in repository.WAIT_STATUSES
    )
    completed = sum(item.completed_registered_count for item in trend)
    no_shows = sum(item.no_show_count for item in trend)
    return ClubAnalytics(
        club_id=club_id,
        date_from=date_from,
        date_to=date_to,
        event_count=sum(item.event_count for item in trend),
        registered_count=sum(item.registered_count for item in trend),
        attended_count=sum(item.attended_count for item in trend),
        completed_registered_count=completed,
        no_show_count=no_shows,
        no_show_rate=_rate(no_shows, completed),
        rating_count=rating_count,
        average_rating=average_rating,
        rating_distribution=distribution,
        monthly_trend=trend,
        waitlist=WaitlistTotals(
            waiting_count=waiting,
            promoted_count=promoted,
            left_count=left,
            promotion_rate=_rate(promoted, waiting + promoted + left),
        ),
    )
