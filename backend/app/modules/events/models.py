from datetime import date, datetime, time, timedelta

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.clock import utcnow
from app.core.database import Base


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    event_date: Mapped[date] = mapped_column(Date)
    event_time: Mapped[time] = mapped_column(Time)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=120)
    status: Mapped[str] = mapped_column(String(20), default="upcoming")
    is_approved: Mapped[bool] = mapped_column(default=False)
    max_participants: Mapped[int] = mapped_column(Integer, default=50)
    image: Mapped[str | None] = mapped_column(String(255))
    gallery_url: Mapped[str | None] = mapped_column(String(500))
    attendance_open_until: Mapped[datetime | None] = mapped_column(DateTime)
    # event_date/event_time/duration_minutes'tan türetilir (TR yerel saat, app/core/clock.py);
    # durum filtreleri bu iki sütunla SQL'de hesaplanır, GET isteği hiçbir şey yazmaz.
    starts_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now()
    )

    club = relationship("Club")

    __table_args__ = (
        CheckConstraint("max_participants > 0", name="ck_event_capacity"),
        Index("ix_events_status_date", "status", "event_date"),
    )


def fill_times(e: "Event") -> None:
    if e.event_date is not None and e.event_time is not None:
        e.starts_at = datetime.combine(e.event_date, e.event_time)
        e.ends_at = e.starts_at + timedelta(minutes=e.duration_minutes or 120)


@event.listens_for(Event, "before_insert")
@event.listens_for(Event, "before_update")
def _derive_times(_mapper, _conn, target: Event) -> None:
    fill_times(target)


class EventRegistration(Base):
    __tablename__ = "event_registrations"
    __table_args__ = (
        UniqueConstraint("event_id", "student_id"),
        Index("ix_reg_event_status", "event_id", "status"),
        Index("ix_reg_student_attended", "student_id", "attended"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="registered")
    registered_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now()
    )
    attended: Mapped[bool] = mapped_column(default=False)
    attended_at: Mapped[datetime | None] = mapped_column(DateTime)

    event = relationship("Event")
    student = relationship("Student")


class EventWaitlist(Base):
    __tablename__ = "event_waitlist"
    __table_args__ = (UniqueConstraint("event_id", "student_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="waiting")
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime)


class EventRating(Base):
    __tablename__ = "event_ratings"
    __table_args__ = (
        UniqueConstraint("event_id", "student_id"),
        CheckConstraint("score BETWEEN 1 AND 5", name="ck_rating_score"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text, default="")
    rated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())
