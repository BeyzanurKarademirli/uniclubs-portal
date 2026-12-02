from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.validation import InputModel

AnnType = Literal["school", "club", "general", "core_team"]


class AnnouncementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    club_id: int | None
    title: str
    content: str
    announcement_type: str
    is_core_team: bool
    image: str | None
    is_published: bool
    published_at: datetime


class AnnouncementCreate(InputModel):
    title: str = Field(min_length=2, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    announcement_type: AnnType = "club"
    club_id: int | None = None
    is_published: bool = True


class AnnouncementUpdate(InputModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=5000)
    is_published: bool | None = None


class AnnouncementPage(BaseModel):
    items: list[AnnouncementOut]
    total: int
    page: int
    size: int
