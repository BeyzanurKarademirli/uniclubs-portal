from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import optional_user, require_role
from app.core.images import delete_image, save_image
from app.core.pagination import Paging
from app.core.validation import IdPath, IdQuery
from app.modules.announcements import service
from app.modules.announcements.schemas import (
    AnnouncementCreate,
    AnnouncementOut,
    AnnouncementPage,
    AnnouncementUpdate,
    AnnType,
)
from app.modules.auth.models import User

router = APIRouter(prefix="/announcements", tags=["announcements"])
MGR = require_role("club_manager", "admin")


@router.get("", response_model=AnnouncementPage)
def list_(
    type: AnnType | None = None,
    club_id: IdQuery = None,
    include_drafts: bool = Query(
        False, description="Panel: taslakları da getirir (admin ya da kendi kulübünün yöneticisi)"
    ),
    *,
    p: Paging,
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    items, total = service.list_(
        db, user, p, type=type, club_id=club_id, include_drafts=include_drafts
    )
    return AnnouncementPage(items=items, total=total, page=p.page, size=p.size)


@router.get("/{ann_id}", response_model=AnnouncementOut)
def get(ann_id: IdPath, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    return service.get(db, ann_id, user)


@router.post("", response_model=AnnouncementOut, status_code=201)
def create(data: AnnouncementCreate, user: User = Depends(MGR), db: Session = Depends(get_db)):
    return service.create(db, user, data)


@router.patch("/{ann_id}", response_model=AnnouncementOut)
def update(
    ann_id: IdPath,
    data: AnnouncementUpdate,
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    return service.update(db, user, ann_id, data)


@router.delete("/{ann_id}", status_code=204)
def delete(ann_id: IdPath, user: User = Depends(MGR), db: Session = Depends(get_db)):
    service.delete(db, user, ann_id)


@router.post("/{ann_id}/image", response_model=AnnouncementOut)
async def upload_image(
    ann_id: IdPath,
    file: UploadFile = File(...),
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    a = service._editable(db, user, ann_id)
    url = await save_image(file, "announcements")
    delete_image(a.image)
    a.image = url
    db.commit()
    return a
