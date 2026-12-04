from typing import Literal

from app.core.errors import ErrorResponse

ExportKind = Literal["members", "registrations", "attendance"]
ExportFormat = Literal["csv", "xlsx"]


class ExportErrorResponse(ErrorResponse):
    """Dışa aktarma ucunun açık hata sözleşmesi."""
