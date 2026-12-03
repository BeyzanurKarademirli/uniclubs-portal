from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.errors import ErrorResponse
from app.core.pagination import Page
from app.core.validation import InputModel

MessageScope = Literal["sent", "inbox"]


class MessageErrorResponse(ErrorResponse):
    # Açık yanıtlar, ortak 422 ile aynı gövdeyi ayrı bir OpenAPI bileşeniyle yayımlar.
    pass


class MessageWrite(InputModel):
    model_config = ConfigDict(extra="forbid")

    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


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
