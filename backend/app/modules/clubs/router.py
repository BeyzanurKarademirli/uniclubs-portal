from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import optional_user, require_role
from app.modules.auth.models import User
from app.modules.clubs import repository as repo
from app.modules.clubs import service
from app.modules.clubs.schemas import ClubCreate, ClubOut, ClubUpdate, Page

router = APIRouter(prefix="/clubs", tags=["clubs"])


@router.get("", response_model=Page)
def list_clubs(
    category: str | None = None,
    is_recruiting: bool | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    items, total = repo.list_clubs(
        db,
        only_public=not (user and user.role == "admin"),
        category=category,
        is_recruiting=is_recruiting,
        q=q,
        page=page,
        size=size,
    )
    return Page(items=items, total=total, page=page, size=size)


@router.get("/{club_id}", response_model=ClubOut)
def get_club(
    club_id: int, user: User | None = Depends(optional_user), db: Session = Depends(get_db)
):
    return service.get_visible(db, club_id, user)


@router.post("", response_model=ClubOut, status_code=201)
def create_club(
    data: ClubCreate,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    return service.create(db, admin, data, request)


@router.patch("/{club_id}", response_model=ClubOut)
def update_club(
    club_id: int,
    data: ClubUpdate,
    user: User = Depends(require_role("admin", "club_manager")),
    db: Session = Depends(get_db),
):
    return service.update(db, user, club_id, data)


@router.post("/{club_id}/approve", response_model=ClubOut)
def approve_club(
    club_id: int,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    return service.approve(db, admin, club_id, request)


@router.delete("/{club_id}", status_code=204)
def delete_club(
    club_id: int,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    service.delete(db, admin, club_id, request)


@router.post("/{club_id}/logo", response_model=ClubOut)
async def upload_logo(
    club_id: int,
    file: UploadFile = File(...),
    user: User = Depends(require_role("admin", "club_manager")),
    db: Session = Depends(get_db),
):
    from app.core.images import delete_image, save_image

    club = service.get_manageable(db, user, club_id)
    url = await save_image(file, "clubs")
    delete_image(club.logo)
    club.logo = url
    db.commit()
    return club
