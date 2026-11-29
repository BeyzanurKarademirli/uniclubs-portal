from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import optional_user, require_role
from app.core.pagination import Paging
from app.modules.auth.models import User
from app.modules.events import service
from app.modules.events.schemas import EventCreate, EventOut, EventPage, EventUpdate
from app.modules.ratings.service import stats

router = APIRouter(prefix="/events", tags=["events"])


def _with_ratings(db: Session, events) -> list[EventOut]:
    st = stats(db, [e.id for e in events])
    out = []
    for e in events:
        o = EventOut.model_validate(e)
        o.status = service.status_of(e)  # her okumada hesaplanır; GET hiçbir şey yazmaz
        o.average_rating, o.rating_count = st.get(e.id, (None, 0))
        out.append(o)
    return out


MGR = require_role("club_manager", "admin")


@router.get("", response_model=EventPage)
def list_events(
    club_id: int | None = None,
    status: str | None = Query(None, pattern="^(upcoming|ongoing|past)$"),
    q: str | None = None,
    *,
    p: Paging,
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    items, total = service.list_events(db, user, p, club_id=club_id, status=status, q=q)
    return EventPage(items=_with_ratings(db, items), total=total, page=p.page, size=p.size)


@router.get("/archive", response_model=EventPage)
def archive(p: Paging, db: Session = Depends(get_db)):
    items, total = service.list_events(db, None, p, archive=True)
    return EventPage(items=_with_ratings(db, items), total=total, page=p.page, size=p.size)


@router.get("/{event_id}", response_model=EventOut)
def get_event(
    event_id: int, user: User | None = Depends(optional_user), db: Session = Depends(get_db)
):
    return _with_ratings(db, [service.get_visible(db, event_id, user)])[0]


@router.post("", response_model=EventOut, status_code=201)
def create_event(data: EventCreate, user: User = Depends(MGR), db: Session = Depends(get_db)):
    return _with_ratings(db, [service.create(db, user, data)])[0]


@router.patch("/{event_id}", response_model=EventOut)
def update_event(
    event_id: int, data: EventUpdate, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    return _with_ratings(db, [service.update(db, user, event_id, data)])[0]


@router.delete("/{event_id}", status_code=204)
def delete_event(
    event_id: int, request: Request, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    service.delete(db, user, event_id, request)


@router.post("/{event_id}/approve", response_model=EventOut)
def approve_event(
    event_id: int,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    return _with_ratings(db, [service.approve(db, admin, event_id, request)])[0]


@router.post("/{event_id}/image", response_model=EventOut)
async def upload_image(
    event_id: int,
    file: UploadFile = File(...),
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    from app.core.images import delete_image, save_image

    e = service.get_manageable(db, user, event_id)
    url = await save_image(file, "events")
    delete_image(e.image)
    e.image = url
    db.commit()
    return _with_ratings(db, [e])[0]
