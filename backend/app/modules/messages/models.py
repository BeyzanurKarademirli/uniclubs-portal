from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, String, Text, func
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
