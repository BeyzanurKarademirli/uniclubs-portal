from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.core.pagination import Page

MessageScope = Literal["sent", "inbox"]


class MessageWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]

    @field_validator("content")
    @classmethod
    def plain_text(cls, content: str) -> str:
        if "\x00" in content:
            raise ValueError("Mesaj içeriğinde NUL karakteri olamaz")
        return content


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receiver_club_id: int
    parent_id: int | None
    sender_name: str
    content: str
    sent_at: datetime
    is_read: bool


class MessagePage(Page[MessageOut]):
    unread: int
    thread: MessageOut | None
