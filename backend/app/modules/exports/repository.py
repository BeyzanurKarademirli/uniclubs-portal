from collections.abc import Iterable, Sequence
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import TR
from app.core.pagination import AnySelect
from app.modules.auth.models import Student
from app.modules.clubs.models import Club, MembershipRequest
from app.modules.events.models import Event, EventRegistration
from app.modules.exports.schemas import ExportKind
from app.modules.memberships.repository import members_stmt

CellValue = str | int | date | datetime | None


def _members(club_id: int, date_from: date | None, date_to: date | None) -> AnySelect:
    stmt = members_stmt(club_id).with_only_columns(
        Student.full_name, Student.department, MembershipRequest.applied_at
    )
    # Üyelik zamanı UTC, filtre sınırları Türkiye yerel günüdür.
    if date_from is not None and date_from > date.min:
        stmt = stmt.where(
            MembershipRequest.applied_at >= datetime.combine(date_from, time.min) - TR
        )
    if date_to is not None:
        stmt = stmt.where(MembershipRequest.applied_at <= datetime.combine(date_to, time.max) - TR)
    return stmt


def _participation(
    club_id: int, kind: ExportKind, date_from: date | None, date_to: date | None
) -> AnySelect:
    timestamp = (
        EventRegistration.attended_at if kind == "attendance" else EventRegistration.registered_at
    )
    stmt = (
        select(Event.id, Event.title, Event.event_date, Student.full_name, timestamp)
        .select_from(EventRegistration)
        .join(Event, Event.id == EventRegistration.event_id)
        .join(Student, Student.id == EventRegistration.student_id)
        .where(
            Event.club_id == club_id,
            Event.is_approved.is_(True),
            EventRegistration.status == "registered",
        )
        .order_by(Event.event_date, Event.id, Student.full_name, Student.id)
    )
    if kind == "attendance":
        stmt = stmt.where(EventRegistration.attended.is_(True))
    if date_from is not None:
        stmt = stmt.where(Event.event_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Event.event_date <= date_to)
    return stmt


def rows_for_club(
    db: Session,
    club_id: int,
    manager_id: int | None,
    kind: ExportKind,
    date_from: date | None,
    date_to: date | None,
) -> Iterable[Sequence[CellValue]]:
    stmt = (
        _members(club_id, date_from, date_to)
        if kind == "members"
        else _participation(club_id, kind, date_from, date_to)
    )
    if manager_id is not None:
        # Yönetici devredilmişse açık istek sonraki sorguda kulüp verisi okuyamaz.
        owns_club = (
            select(Club.id).where(Club.id == club_id, Club.manager_id == manager_id).exists()
        )
        stmt = stmt.where(owns_club)
    return db.execute(stmt.execution_options(yield_per=1000))
