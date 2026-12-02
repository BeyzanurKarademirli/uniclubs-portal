from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, event, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.clock import utcnow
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now(), index=True
    )


# Saklama süresi (NFR-15) dolan kayıtları yalnızca `cli.prune_notifications --all` siler;
# bunun için oturumda bu bayrağı açık olarak işaretler.
RETENTION_FLAG = "audit_retention_delete"


@event.listens_for(Session, "before_flush")
def _audit_append_only(session, _ctx, _inst):
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, AuditLog):
            raise ValueError("AuditLog salt eklemelidir; güncelleme/silme yasak")


@event.listens_for(Session, "do_orm_execute")
def _audit_no_bulk(state):
    """Toplu UPDATE/DELETE de engellenir (§10); ORM nesne kontrolünü atlatamaz."""
    if not (state.is_update or state.is_delete):
        return
    targets = {m.class_ for m in state.all_mappers}
    if AuditLog not in targets:
        return
    if state.is_delete and state.session.info.get(RETENTION_FLAG):
        return
    raise ValueError("AuditLog salt eklemelidir; toplu güncelleme/silme yasak")
