from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import optional_user, require_role
from app.core.pagination import MAX_PAGE
from app.core.validation import IdPath, SearchQ, ShortQ
from app.modules.auth.models import User
from app.modules.clubs import repository as repo
from app.modules.clubs import service
from app.modules.clubs.models import Club
from app.modules.clubs.schemas import ClubCreate, ClubOut, ClubUpdate, ManagerAssignIn, Page

router = APIRouter(prefix="/clubs", tags=["clubs"])


def to_out(db: Session, clubs: list[Club], viewer: User | None) -> list[ClubOut]:
    """Üye sayısı, görüntüleyenin üyeliği ve (admin'e) yönetici e-postası; sabit sorgu sayısı."""
    ids = [c.id for c in clubs]
    counts = repo.member_counts(db, ids)
    mine = repo.memberships_of(db, viewer.id, ids) if viewer else set()
    is_admin = bool(viewer and viewer.role == "admin")
    emails = (
        repo.manager_emails(db, [c.manager_id for c in clubs if c.manager_id]) if is_admin else {}
    )
    out = []
    for c in clubs:
        o = ClubOut.model_validate(c)
        o.member_count = counts.get(c.id, 0)
        o.is_member = (c.id in mine) if viewer else None
        o.manager_email = emails.get(c.manager_id) if is_admin and c.manager_id else None
        out.append(o)
    return out


@router.get("/categories", response_model=list[str])
def categories(db: Session = Depends(get_db)):
    """Filtre çubuğu için aktif ve onaylı kulüplerin kategorileri (FR-05)."""
    return repo.categories(db)


@router.get("", response_model=Page)
def list_clubs(
    category: ShortQ = None,
    is_recruiting: bool | None = None,
    q: SearchQ = None,
    include_inactive: bool = Query(
        False, description="Yalnızca sistem yöneticisi: pasif/onaysız kulüpleri de getirir"
    ),
    page: int = Query(1, ge=1, le=MAX_PAGE),
    size: int = Query(20, ge=1, le=100),
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    # B4/FR-04: herkese açık liste yalnızca aktif ve onaylı kulüpleri gösterir
    items, total = repo.list_clubs(
        db,
        only_public=not (include_inactive and user and user.role == "admin"),
        category=category,
        is_recruiting=is_recruiting,
        q=q,
        page=page,
        size=size,
    )
    return Page(items=to_out(db, items, user), total=total, page=page, size=size)


@router.get("/{club_id}", response_model=ClubOut)
def get_club(
    club_id: IdPath, user: User | None = Depends(optional_user), db: Session = Depends(get_db)
):
    return to_out(db, [service.get_visible(db, club_id, user)], user)[0]


@router.post("", response_model=ClubOut, status_code=201)
def create_club(
    data: ClubCreate,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    return to_out(db, [service.create(db, admin, data, request)], admin)[0]


@router.patch("/{club_id}", response_model=ClubOut)
def update_club(
    club_id: IdPath,
    data: ClubUpdate,
    user: User = Depends(require_role("admin", "club_manager")),
    db: Session = Depends(get_db),
):
    return to_out(db, [service.update(db, user, club_id, data)], user)[0]


@router.post("/{club_id}/approve", response_model=ClubOut)
def approve_club(
    club_id: IdPath,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    return to_out(db, [service.approve(db, admin, club_id, request)], admin)[0]


@router.delete("/{club_id}", status_code=204)
def delete_club(
    club_id: IdPath,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    service.delete(db, admin, club_id, request)


@router.post("/{club_id}/logo", response_model=ClubOut)
async def upload_logo(
    club_id: IdPath,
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
    return to_out(db, [club], user)[0]


@router.patch("/{club_id}/manager", response_model=ClubOut)
def assign_manager(
    club_id: IdPath,
    data: ManagerAssignIn,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Kulübe var olan bir hesabı yönetici atar (devretme); eski yönetici öğrenci olur."""
    return to_out(db, [service.assign_manager(db, admin, club_id, data.email, request)], admin)[0]
