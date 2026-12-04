from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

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
    # Gizlenen mesajın içeriği yanıtta boş döner (M13.2); ekran "gizlendi" gösterir.
    is_hidden: bool = False

    @model_validator(mode="after")
    def _hide_content(self) -> "MessageOut":
        if self.is_hidden:
            self.content = ""
        return self


class MessagePage(Page[MessageOut]):
    unread: int
    thread: MessageOut | None


ReportStatus = Literal["open", "hidden", "dismissed"]


class MessageReportWrite(InputModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""


class MessageReportOut(BaseModel):
    """Şikâyet özeti: mesaj içeriği yer almaz (ADR-013, veri minimizasyonu)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    message_id: int
    status: ReportStatus
    reason: str
    created_at: datetime
    resolved_at: datetime | None


class MessageReportPage(Page[MessageReportOut]):
    pass


class ReportedMessageOut(BaseModel):
    """İncelemede açılan tek içerik: şikâyet edilen mesaj. Konuşmanın geri kalanı açılmaz."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    receiver_club_id: int
    sender_name: str
    content: str
    sent_at: datetime
    is_hidden: bool


class MessageReportReviewOut(MessageReportOut):
    message: ReportedMessageOut


class MessageReportResolve(InputModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["hide", "dismiss"] = Field(
        description="hide: mesajı gizler ve aynı mesajdaki açık şikâyetleri kapatır; "
        "dismiss: yalnız bu şikâyeti kapatır."
    )
