from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.validation import InputModel


class MeetingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    club_id: int
    title: str
    meeting_date: date
    content: str
    is_public: bool
    created_at: datetime


class MeetingCreate(InputModel):
    title: str = Field(min_length=2, max_length=200)
    meeting_date: date
    content: str = Field(default="", max_length=10000)
    is_public: bool = True


class MeetingUpdate(InputModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    meeting_date: date | None = None
    content: str | None = Field(default=None, max_length=10000)
    is_public: bool | None = None
