from datetime import date

from pydantic import BaseModel

from app.core.errors import ErrorResponse


class AnalyticsErrorResponse(ErrorResponse):
    """Analitik ucunun açık hata sözleşmesi."""


class ParticipationTotals(BaseModel):
    event_count: int
    registered_count: int
    attended_count: int
    completed_registered_count: int
    no_show_count: int
    no_show_rate: float | None


class MonthlyTrend(ParticipationTotals):
    month: str


class RatingBucket(BaseModel):
    score: int
    count: int


class WaitlistTotals(BaseModel):
    waiting_count: int
    promoted_count: int
    left_count: int
    promotion_rate: float | None


class ClubAnalytics(ParticipationTotals):
    club_id: int
    date_from: date | None
    date_to: date | None
    rating_count: int
    average_rating: float | None
    rating_distribution: list[RatingBucket]
    monthly_trend: list[MonthlyTrend]
    waitlist: WaitlistTotals
