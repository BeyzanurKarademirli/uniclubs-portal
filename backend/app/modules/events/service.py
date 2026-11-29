from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy import update as sa_update
from sqlalchemy.orm import Session

from app.core.clock import TR, now_tr  # noqa: F401  (geriye dönük içe aktarma yolu)
from app.core.errors import AppError
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventWaitlist
from app.modules.events.schemas import EventCreate, EventUpdate


def start_of(e: Event) -> datetime:
    return datetime.combine(e.event_date, e.event_time)


def compute_status(e: Event, now: datetime | None = None) -> str:
    now = now or now_tr()
    start = start_of(e)
    if now < start:
        return "upcoming"
    return "ongoing" if now < start + timedelta(minutes=e.duration_minutes) else "past"


def sync_statuses(db: Session) -> None:
    changed = False
    now = now_tr()
    for e in db.scalars(select(Event).where(Event.status != "past")):
        s = compute_status(e, now)
        if s != e.status:
            e.status, changed = s, True
            if s != "upcoming":  # etkinlik başladı: bekleme listesi kapanır (11.3/4)
                db.execute(
                    sa_update(EventWaitlist)
                    .where(EventWaitlist.event_id == e.id, EventWaitlist.status == "waiting")
                    .values(status="left")
                )
    if changed:
        db.commit()


def _norm(loc: str) -> str:
    return " ".join((loc or "").lower().split())


def find_conflicts(
    db: Session, location: str, start: datetime, minutes: int, exclude_id: int | None = None
) -> list[Event]:
    """Aynı yer + kesişen aralık (başlangıç < diğer bitiş ve bitiş > diğer başlangıç)."""
    loc = _norm(location)
    if not loc:
        return []
    end = start + timedelta(minutes=minutes)
    d = start.date()
    cands = db.scalars(
        select(Event).where(
            Event.is_approved.is_(True),
            Event.event_date.between(d - timedelta(days=1), d + timedelta(days=1)),
        )
    )
    out = []
    for o in cands:
        if o.id == exclude_id or _norm(o.location) != loc:
            continue
        o_start = start_of(o)
        if start < o_start + timedelta(minutes=o.duration_minutes) and end > o_start:
            out.append(o)
    return out


def _check_conflict(db, confirm, location, start, minutes, exclude_id=None) -> None:
    found = find_conflicts(db, location, start, minutes, exclude_id)
    if found and not confirm:
        db.rollback()
        raise AppError(
            409,
            "event_conflict",
            "Aynı yer ve saatte başka etkinlik var; onaylayarak kaydedebilirsiniz",
            [{"id": o.id, "title": o.title} for o in found],
        )


def _get(db: Session, event_id: int) -> Event:
    e = db.get(Event, event_id)
    if not e:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    return e


def _can_manage(db: Session, user: User, e: Event) -> bool:
    if user.role == "admin":
        return True
    club = db.get(Club, e.club_id)
    return bool(club and club.manager_id == user.id)


def get_visible(db: Session, event_id: int, user: User | None) -> Event:
    e = _get(db, event_id)
    if e.is_approved or (user and _can_manage(db, user, e)):
        return e
    raise AppError(404, "not_found", "Etkinlik bulunamadı")  # onaysız etkinlik görünmez


def list_events(
    db: Session,
    user: User | None,
    *,
    club_id=None,
    status=None,
    q=None,
    archive=False,
    page=1,
    size=20,
):
    sync_statuses(db)
    stmt = select(Event)
    if user and user.role == "admin":
        pass
    else:
        stmt = stmt.where(Event.is_approved.is_(True))
    if archive:
        stmt = stmt.where(Event.status == "past", Event.is_approved.is_(True))
    elif status:
        stmt = stmt.where(Event.status == status)
    if club_id:
        stmt = stmt.where(Event.club_id == club_id)
    if q:
        stmt = stmt.where(func.lower(Event.title).contains(q.lower()))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = Event.event_date.desc() if archive else Event.event_date.asc()
    rows = db.scalars(stmt.order_by(order, Event.event_time).offset((page - 1) * size).limit(size))
    return list(rows), total


def create(db: Session, user: User, data: EventCreate) -> Event:
    if user.role == "admin":
        if not data.club_id:
            raise AppError(422, "club_required", "club_id gerekli")
        club = db.get(Club, data.club_id)
    else:
        club = db.scalar(select(Club).where(Club.manager_id == user.id))
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    _check_conflict(
        db,
        data.confirm_conflict,
        data.location,
        datetime.combine(data.event_date, data.event_time),
        data.duration_minutes,
    )
    e = Event(
        club_id=club.id,
        **data.model_dump(exclude={"club_id", "gallery_url", "confirm_conflict"}),
        gallery_url=str(data.gallery_url) if data.gallery_url else None,
        is_approved=user.role == "admin",
    )
    e.status = compute_status(e)
    db.add(e)
    db.commit()
    return e


def update(db: Session, user: User, event_id: int, data: EventUpdate) -> Event:
    e = _get(db, event_id)
    if not _can_manage(db, user, e):
        raise AppError(403, "forbidden", "Başka kulübün etkinliğini düzenleyemezsiniz")
    changes = data.model_dump(exclude_unset=True)
    confirm = changes.pop("confirm_conflict", False)
    old_cap = e.max_participants
    for k, v in changes.items():
        setattr(e, k, str(v) if k == "gallery_url" and v else v)
    if {"location", "event_date", "event_time", "duration_minutes"} & changes.keys():
        _check_conflict(db, confirm, e.location, start_of(e), e.duration_minutes, e.id)
    e.status = compute_status(e)
    if e.max_participants > old_cap:  # kontenjan artınca bekleyenler yükselir
        from app.modules.registrations.service import promote_waiting

        db.flush()
        promote_waiting(db, e)
    db.commit()
    return e


def delete(db: Session, user: User, event_id: int, request: Request) -> None:
    e = _get(db, event_id)
    if not _can_manage(db, user, e):
        raise AppError(403, "forbidden", "Başka kulübün etkinliğini silemezsiniz")
    audit.log(db, user, "event.delete", "event", e.id, e.title, request)
    db.delete(e)
    db.commit()


def approve(db: Session, admin: User, event_id: int, request: Request) -> Event:
    e = _get(db, event_id)
    e.is_approved = True
    audit.log(db, admin, "event.approve", "event", e.id, e.title, request)
    club = db.get(Club, e.club_id)
    if club and club.manager_id:
        from app.modules.notifications.service import notify

        notify(
            db,
            club.manager_id,
            "event_approved",
            f"Etkinliğiniz onaylandı: {e.title}",
            "",
            f"/events/{e.id}",
            dedupe_key=f"event_approved:{e.id}",
        )
    db.commit()
    return e


def get_manageable(db: Session, user: User, event_id: int) -> Event:
    e = _get(db, event_id)
    if not _can_manage(db, user, e):
        raise AppError(403, "forbidden", "Başka kulübün etkinliğini düzenleyemezsiniz")
    return e
