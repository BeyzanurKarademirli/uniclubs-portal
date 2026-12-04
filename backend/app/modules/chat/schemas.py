from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.errors import ErrorResponse
from app.core.validation import InputModel


class ChatErrorResponse(ErrorResponse):
    """Sohbet uçlarının açık hata sözleşmesi."""


class ChatIn(InputModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=500)

    @field_validator("message")
    @classmethod
    def _trim_message(cls, value: str) -> str:
        message = value.strip()
        if not message:
            raise ValueError("Sohbet mesajı boş olamaz")
        return message


class ChatOut(BaseModel):
    reply: str


class VisitorCsrfOut(BaseModel):
    csrf_token: str
    expires_in: int
