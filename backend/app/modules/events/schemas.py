from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


def _drive_only(v):
    if v is None:
        return v
    s = str(v)
    if not s.startswith(("http://", "https://")) or HttpUrl(s).host != "drive.google.com":
        raise ValueError("Yalnızca drive.google.com bağlantısı")
    return v


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    club_id: int
    title: str
    description: str
    location: str
    event_date: date
    event_time: time
    duration_minutes: int
    status: str
    is_approved: bool
    max_participants: int
    image: str | None
    gallery_url: str | None
    average_rating: float | None = None  # bir ondalık (FR-24)
    rating_count: int = 0
    club_name: str | None = None
    registered_count: int = 0  # dolu koltuk; kalan = max_participants - registered_count
    my_status: str | None = None  # giriş yapmış öğrenci: registered | waiting | null
    my_position: int | None = None  # my_status=waiting iken sıradaki yeri
    my_attended: bool | None = None  # my_status=registered iken yoklaması işaretli mi


class EventCreate(BaseModel):
    club_id: int | None = None  # kulüp yöneticisi için yok sayılır
    title: str = Field(min_length=2, max_length=200)
    description: str = ""
    location: str = Field(default="", max_length=200)
    event_date: date
    event_time: time
    duration_minutes: int = Field(default=120, ge=15, le=1440)
    max_participants: int = Field(default=50, ge=1, le=100000)
    gallery_url: HttpUrl | None = None
    confirm_conflict: bool = False  # M28: uyarıyı onaylayıp kaydet

    _chk = field_validator("gallery_url")(_drive_only)


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    location: str | None = Field(default=None, max_length=200)
    event_date: date | None = None
    event_time: time | None = None
    duration_minutes: int | None = Field(default=None, ge=15, le=1440)
    max_participants: int | None = Field(default=None, ge=1, le=100000)
    gallery_url: HttpUrl | None = None
    confirm_conflict: bool = False

    _chk = field_validator("gallery_url")(_drive_only)


class EventPage(BaseModel):
    items: list[EventOut]
    total: int
    page: int
    size: int
