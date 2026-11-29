"""Toplantı özetleri veri erişimi (ADR-005)."""

from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.modules.clubs.models import Club
from app.modules.meetings.models import MeetingSummary


def get_club(db: Session, club_id: int) -> Club | None:
    return db.get(Club, club_id)


def get(db: Session, meeting_id: int) -> MeetingSummary | None:
    return db.get(MeetingSummary, meeting_id)


def list_stmt(club_id: int, public_only: bool) -> Select[Any]:
    stmt = select(MeetingSummary).where(MeetingSummary.club_id == club_id)
    if public_only:
        stmt = stmt.where(MeetingSummary.is_public.is_(True))  # FR-35
    return stmt.order_by(MeetingSummary.meeting_date.desc(), MeetingSummary.id.desc())
