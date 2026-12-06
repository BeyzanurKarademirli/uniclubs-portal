from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.core.database import Base, utc_now


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key"),
        Index("ix_notif_user_read_created", "user_id", "is_read", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(300), default="")
    is_read: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=utc_now())
    dedupe_key: Mapped[str | None] = mapped_column(String(120))


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    email_enabled: Mapped[bool] = mapped_column(default=True)


OUTBOX_STATUSES = ("pending", "sending", "sent", "failed")


class EmailOutbox(Base):
    """Kalıcı e-posta giden kutusu (ADR-016, D-027).

    Postalar iş verisiyle AYNI işlemde yazılır (geri alınan işlemin postası yoktur, ADR-011);
    arka plan göndericisi (`notifications.outbox`) bekleyenleri sahiplenip gönderir. Gönderilen
    veya kalıcı başarısız olan kaydın gövdesi hemen boşaltılır (bağlantı/jeton ve kişisel veri
    tabloda kalmaz); kayıt `EMAIL_OUTBOX_RETENTION_DAYS` sonra silinir.
    """

    __tablename__ = "email_outbox"
    __table_args__ = (Index("ix_email_outbox_due", "status", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # notification | security | password_reset | verify_email | account_exists | email_change
    kind: Mapped[str] = mapped_column(String(40), default="notification")
    to_addr: Mapped[str] = mapped_column(String(255), index=True)
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(
        Enum(*OUTBOX_STATUSES, native_enum=False, name="email_outbox_status"),
        default="pending",
        server_default="pending",
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=utc_now()
    )
    # Sahiplenen gönderici (çok işçide tek gönderim) ve sahipliğin bittiği an (çöken işçi)
    claimed_by: Mapped[str | None] = mapped_column(String(32))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=utc_now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
