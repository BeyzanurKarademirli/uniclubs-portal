"""Ana sayfa istatistikleri yanıt şeması (FR-29); ön yüz tipleri OpenAPI'den üretilir."""

from datetime import datetime

from pydantic import BaseModel


class HomeCounts(BaseModel):
    clubs: int
    upcoming_events: int
    students: int


class RatedEvent(BaseModel):
    id: int
    title: str
    club_id: int
    average_rating: float
    rating_count: int


class PopularEvent(BaseModel):
    id: int
    title: str
    club_id: int
    registrations: int


class RatedClub(BaseModel):
    id: int
    name: str
    average_rating: float
    rating_count: int


class PopularClub(BaseModel):
    id: int
    name: str
    members: int


class Slide(BaseModel):
    id: int
    title: str
    type: str
    image: str | None
    club_id: int | None
    published_at: datetime | None


class HomeStats(BaseModel):
    counts: HomeCounts
    top_rated_events: list[RatedEvent]
    popular_events: list[PopularEvent]
    top_rated_clubs: list[RatedClub]
    popular_clubs: list[PopularClub]
    slides: list[Slide]
