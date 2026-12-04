from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.core.database import Base


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(
            "message_kind = 'unknown' "
            "OR (message_kind = 'root' AND parent_id IS NULL) "
            "OR (message_kind = 'reply' AND (parent_id IS NULL OR parent_id <> id))",
            name="ck_messages_kind_parent",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    receiver_club_id: Mapped[int] = mapped_column(
        ForeignKey("clubs.id", ondelete="CASCADE"), index=True
    )
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), index=True
    )
    message_kind: Mapped[str] = mapped_column(
        Enum("root", "reply", "unknown", native_enum=False), server_default="unknown"
    )
    sender_name: Mapped[str] = mapped_column(String(150))
    content: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())
    is_read: Mapped[bool] = mapped_column(default=False)
    # M13.2: sistem yöneticisi şikâyet sonucunda gizler; içerik silinmez, yanıtlarda boş döner.
    is_hidden: Mapped[bool] = mapped_column(default=False, server_default=false())


REPORT_STATUSES = ("open", "hidden", "dismissed")


class MessageReport(Base):
    """M13.2 şikâyet kaydı (ADR-013). Mesaj silinince (1 yıllık saklama) birlikte silinir."""

    __tablename__ = "message_reports"
    __table_args__ = (
        UniqueConstraint("message_id", "reporter_id", name="uq_message_reports_reporter"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    reporter_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(String(300), default="", server_default="")
    status: Mapped[str] = mapped_column(
        Enum(*REPORT_STATUSES, native_enum=False, name="message_report_status"),
        default="open",
        server_default="open",
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
