from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, event, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base


class AuditLog(Base):
    """Salt ekleme (NFR-14): güncelleme ve silme engellenir."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(60), index=True)
    target_type: Mapped[str] = mapped_column(String(60), default="")
    target_id: Mapped[int | None] = mapped_column()
    target_repr: Mapped[str] = mapped_column(String(255), default="")
    ip_address: Mapped[str | None] = mapped_column(String(64))
    extra: Mapped[dict | None] = mapped_column("metadata", JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


@event.listens_for(Session, "before_flush")
def _audit_append_only(session, _ctx, _inst):
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, AuditLog):
            raise ValueError("AuditLog salt eklemelidir; güncelleme/silme yasak")
