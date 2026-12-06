import re
from datetime import datetime

from sqlalchemy import DDL, JSON, DateTime, ForeignKey, String, event
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.clock import utcnow
from app.core.database import Base, utc_now


class AuditLog(Base):
    """Salt ekleme (NFR-14): güncelleme ve silme engellenir.

    Katmanlar: (1) ORM nesne değişikliği (`before_flush`), (2) oturumdan çalışan her UPDATE/DELETE:
    ORM, Core `update()/delete()` ve `text()` (`do_orm_execute`), (3) PostgreSQL'de satır
    tetikleyicisi (aşağıda; ham bağlantı ve elle SQL'i de kapsar).
    Not: `target_repr` kişisel veri (e-posta) içermez; kullanıcı kimliği yazılır.
    """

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
        DateTime, default=utcnow, server_default=utc_now(), index=True
    )


# Saklama süresi (NFR-15) dolan kayıtları yalnızca `cli.prune_notifications --all` siler;
# bunun için oturumda bu bayrağı açık olarak işaretler.
RETENTION_FLAG = "audit_retention_delete"
# PostgreSQL tetikleyicisinin silmeye izin vermesi için işlem-yerel ayar (set_config)
PG_RETENTION_SETTING = "uniclubs.audit_retention"

# Migration 0004 aynı SQL'i taşır (migrationlar uygulama koduna bağlanmaz).
PG_APPEND_ONLY_FN = """
CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF current_setting('uniclubs.audit_retention', true) = 'on' THEN
      RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_logs salt eklemelidir: silme yasak';
  END IF;
  -- tek istisna: kullanıcı silinince FK (ON DELETE SET NULL) actor_id'yi boşaltır
  IF OLD.actor_id IS NOT NULL AND NEW.actor_id IS NULL
     AND to_jsonb(NEW) - 'actor_id' = to_jsonb(OLD) - 'actor_id' THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'audit_logs salt eklemelidir: güncelleme yasak';
END;
$$ LANGUAGE plpgsql
"""
PG_APPEND_ONLY_TRIGGER = (
    "CREATE TRIGGER trg_audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only()"
)
# create_all (testler) PostgreSQL'de de aynı korumayı kurar; üretimde migration 0004 kurar.
event.listen(
    AuditLog.__table__, "after_create", DDL(PG_APPEND_ONLY_FN).execute_if(dialect="postgresql")
)
event.listen(
    AuditLog.__table__, "after_create", DDL(PG_APPEND_ONLY_TRIGGER).execute_if(dialect="postgresql")
)

_TEXT_WRITE = re.compile(r"\b(update|delete|truncate|drop)\b.*\baudit_logs\b", re.I | re.S)


@event.listens_for(Session, "before_flush")
def _audit_append_only(session, _ctx, _inst):
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, AuditLog):
            raise ValueError("AuditLog salt eklemelidir; güncelleme/silme yasak")


def _write_on_audit(state) -> str | None:
    """audit_logs'a yazan ifadenin türü ("update" | "delete" | ...); ilgisizse None."""
    stmt = state.statement
    name = type(stmt).__name__
    if name in ("Update", "Delete"):  # ORM-etkin ve Core update()/delete()
        mapped = AuditLog in {m.class_ for m in state.all_mappers}
        core = getattr(getattr(stmt, "table", None), "name", None) == AuditLog.__tablename__
        return name.lower() if (mapped or core) else None
    if name == "TextClause":  # session.execute(text("DELETE FROM audit_logs ..."))
        m = _TEXT_WRITE.search(str(stmt))
        return m.group(1).lower() if m else None
    return None


@event.listens_for(Session, "do_orm_execute")
def _audit_no_bulk(state):
    """Toplu UPDATE/DELETE de engellenir (§10): ORM, Core ve `text()` yolları dahil."""
    kind = _write_on_audit(state)
    if kind is None:
        return
    if kind == "delete" and state.session.info.get(RETENTION_FLAG):
        return  # yalnızca saklama süresi işi (cli.prune_notifications --all)
    raise ValueError("AuditLog salt eklemelidir; toplu güncelleme/silme yasak")
