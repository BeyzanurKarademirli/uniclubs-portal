from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.core.validation import IdPath
from app.modules.auth.models import User
from app.modules.exports import service
from app.modules.exports.schemas import ExportErrorResponse, ExportFormat, ExportKind

router = APIRouter(tags=["exports"])
MEDIA_TYPES: dict[ExportFormat, str] = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


@router.get(
    "/clubs/{club_id}/export/{kind}.{format}",
    response_class=Response,
    responses={
        200: {
            "description": "Kulüp raporu dosyası.",
            "content": {
                media_type: {"schema": {"type": "string", "format": "binary"}}
                for media_type in MEDIA_TYPES.values()
            },
            "headers": {
                "Content-Disposition": {
                    "description": "Kulüp kimliği, rapor türü ve biçimini içeren indirme adı.",
                    "schema": {"type": "string"},
                    "example": 'attachment; filename="club-42-members.csv"',
                }
            },
        },
        401: {"model": ExportErrorResponse, "description": "Giriş gerekli."},
        403: {"model": ExportErrorResponse, "description": "Kulüp raporuna erişim yok."},
        404: {"model": ExportErrorResponse, "description": "Kulüp bulunamadı."},
    },
)
def download_club_export(
    club_id: IdPath,
    kind: ExportKind,
    format: ExportFormat,
    user: Annotated[User, Depends(require_role("club_manager", "admin"))],
    db: Annotated[Session, Depends(get_db)],
    date_from: Annotated[
        date | None, Query(description="Türkiye yerel başlangıç günü, dahil.")
    ] = None,
    date_to: Annotated[date | None, Query(description="Türkiye yerel bitiş günü, dahil.")] = None,
) -> Response:
    content = service.export_club(db, user, club_id, kind, format, date_from, date_to)
    return Response(
        content,
        media_type=MEDIA_TYPES[format],
        headers={
            "Content-Disposition": f'attachment; filename="club-{club_id}-{kind}.{format}"',
            "Cache-Control": "private, no-store",
        },
    )
