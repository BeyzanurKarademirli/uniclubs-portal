from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import optional_user, require_role
from app.core.pagination import Paging
from app.core.validation import IdPath, IdQuery, SearchQ
from app.modules.auth.models import User
from app.modules.events import calendar, service
from app.modules.events import repository as repo
from app.modules.events.schemas import (
    CalendarErrorResponse,
    EventCreate,
    EventOut,
    EventPage,
    EventUpdate,
)
from app.modules.ratings.service import stats
from app.modules.registrations import repository as reg_repo

router = APIRouter(prefix="/events", tags=["events"])


def _with_ratings(db: Session, events, viewer: User | None = None) -> list[EventOut]:
    """Puan, doluluk, kulüp adı ve görüntüleyenin durumu; liste boyutundan bağımsız sorgu sayısı."""
    ids = [e.id for e in events]
    st = stats(db, ids)
    counts = reg_repo.registered_counts(db, ids)
    names = repo.club_names(db, list({e.club_id for e in events}))
    sid = reg_repo.student_id_of_user(db, viewer.id) if viewer else None
    mine = reg_repo.my_statuses(db, sid, ids) if sid else {}
    out = []
    for e in events:
        o = EventOut.model_validate(e)
        o.status = service.status_of(e)  # her okumada hesaplanır; GET hiçbir şey yazmaz
        o.average_rating, o.rating_count = st.get(e.id, (None, 0))
        o.registered_count = counts.get(e.id, 0)
        o.club_name = names.get(e.club_id)
        if e.id in mine:
            o.my_status, o.my_position, o.my_attended = mine[e.id]
        if o.my_status == "waiting" and o.status != "upcoming":
            o.my_position = None  # etkinlik başladı: bekleme listesi kapalı
        out.append(o)
    return out


MGR = require_role("club_manager", "admin")


@router.get("", response_model=EventPage)
def list_events(
    club_id: IdQuery = None,
    status: str | None = Query(None, pattern="^(upcoming|ongoing|past)$"),
    q: SearchQ = None,
    include_pending: bool = Query(
        False,
        description="Panel: onay bekleyenleri de getirir (admin ya da kendi kulübünün yöneticisi)",
    ),
    *,
    p: Paging,
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    items, total = service.list_events(
        db, user, p, club_id=club_id, status=status, q=q, include_pending=include_pending
    )
    return EventPage(items=_with_ratings(db, items, user), total=total, page=p.page, size=p.size)


@router.get("/archive", response_model=EventPage)
def archive(
    club_id: IdQuery = None,
    q: SearchQ = None,
    *,
    p: Paging,
    db: Session = Depends(get_db),
):
    items, total = service.list_events(db, None, p, club_id=club_id, q=q, archive=True)
    return EventPage(items=_with_ratings(db, items), total=total, page=p.page, size=p.size)


@router.get("/{event_id}", response_model=EventOut)
def get_event(
    event_id: IdPath, user: User | None = Depends(optional_user), db: Session = Depends(get_db)
):
    return _with_ratings(db, [service.get_visible(db, event_id, user)], user)[0]


@router.get(
    "/{event_id}/calendar.ics",
    response_class=Response,
    responses={
        200: {
            "description": "Herkese açık etkinlik için iCalendar dosyası.",
            "content": {"text/calendar": {"schema": {"type": "string", "format": "binary"}}},
            "headers": {
                "Content-Disposition": {
                    "description": "Etkinlik kimliğini içeren indirme adı.",
                    "schema": {"type": "string"},
                    "example": 'attachment; filename="event-42.ics"',
                }
            },
        },
        404: {"model": CalendarErrorResponse, "description": "Herkese açık etkinlik bulunamadı."},
    },
)
def download_calendar(event_id: IdPath, db: Session = Depends(get_db)) -> Response:
    event = service.get_visible(db, event_id, None)
    return Response(
        calendar.render(event),
        media_type="text/calendar",
        headers={
            "Content-Disposition": f'attachment; filename="event-{event.id}.ics"',
            "Cache-Control": "no-store",
        },
    )


@router.post("", response_model=EventOut, status_code=201)
def create_event(data: EventCreate, user: User = Depends(MGR), db: Session = Depends(get_db)):
    return _with_ratings(db, [service.create(db, user, data)])[0]


@router.patch(
    "/{event_id}",
    response_model=EventOut,
    responses={
        409: {
            "description": "Yoklaması/sertifikası olan etkinlikte başlık/tarih/saat/süre "
            "(`event_locked`; sistem yöneticisi `override_reason` ile düzeltebilir), "
            "kontenjan veya çakışma."
        }
    },
)
def update_event(
    event_id: IdPath,
    data: EventUpdate,
    request: Request,
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    return _with_ratings(db, [service.update(db, user, event_id, data, request)])[0]


@router.delete("/{event_id}", status_code=204)
def delete_event(
    event_id: IdPath, request: Request, user: User = Depends(MGR), db: Session = Depends(get_db)
):
    service.delete(db, user, event_id, request)


@router.post("/{event_id}/approve", response_model=EventOut)
def approve_event(
    event_id: IdPath,
    request: Request,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    return _with_ratings(db, [service.approve(db, admin, event_id, request)])[0]


@router.post("/{event_id}/image", response_model=EventOut)
def upload_image(
    event_id: IdPath,
    file: UploadFile = File(...),
    user: User = Depends(MGR),
    db: Session = Depends(get_db),
):
    from app.core.images import attach_image, save_image

    e = service.get_manageable(db, user, event_id)
    attach_image(db, e, "image", save_image(file, "events"))
    return _with_ratings(db, [e])[0]
