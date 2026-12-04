from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_user
from app.core.pagination import Page, Paging
from app.modules.auth.models import User
from app.modules.certificates import service

router = APIRouter(prefix="/certificates", tags=["certificates"])


class CertOut(BaseModel):
    code: str
    event_title: str
    event_date: date
    download_url: str


class VerifyOut(BaseModel):
    valid: bool
    full_name: str
    event_title: str
    event_date: date


@router.get("/me", response_model=Page[CertOut])
def mine(p: Paging, user: User = Depends(current_user), db: Session = Depends(get_db)):
    items, total = service.my_certificates(db, user, p)
    return Page[CertOut](items=items, total=total, page=p.page, size=p.size)


@router.get("/verify/{code}", response_model=VerifyOut)
def verify(code: Annotated[str, Path(max_length=64)], db: Session = Depends(get_db)):
    return service.verify(db, code)


@router.get(
    "/{code}/pdf",
    response_class=Response,
    responses={
        200: {
            "content": {"application/pdf": {}},
            "headers": {
                "Content-Disposition": {
                    "description": "Sertifika kodunun ilk sekiz karakterini içeren indirme adı.",
                    "schema": {"type": "string"},
                    "example": 'attachment; filename="sertifika-01234567.pdf"',
                }
            },
        },
        403: {"description": "Sertifika bu kullanıcıya ait değil."},
    },
)
def pdf(
    code: Annotated[str, Path(max_length=64)],
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return Response(
        service.get_pdf(db, user, code),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="sertifika-{code[:8]}.pdf"'},
    )
