"""Alembic ortamı.

İşlem sınırı (R4-X-009): bir `upgrade`/`downgrade` komutunun TÜM adımları tek işlemde koşar
(`transaction_per_migration=False`). PostgreSQL DDL'i zaten işlemseldir; SQLite da işlemsel DDL
destekler, ancak pysqlite sürücüsü DDL'den önce BEGIN göndermediği için her ifade kendi başına
kalıcılaşıyordu. Bu yüzden SQLite'ta sürücünün örtük işlem yönetimi kapatılır ve BEGIN açıkça
gönderilir (SQLAlchemy'nin önerdiği yol). Bir adım hata verirse önceki adımlar da geri alınır:
reddedilen geri alma şemayı yarım bırakmaz.

Ön denetim: geri almada, çalışacak adımların `downgrade_blockers(bind)` işlevleri HİÇBİR DDL'den
önce çağrılır; biri veri kaybı bildirirse komut veritabanına dokunmadan reddedilir.
"""

from alembic import context
from sqlalchemy import event

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.database import Base, make_engine

target_metadata = Base.metadata


def _transactional_sqlite(engine) -> None:
    @event.listens_for(engine, "connect")
    def _no_driver_transactions(dbapi_conn, _):
        dbapi_conn.isolation_level = None  # pysqlite BEGIN/COMMIT'i kendisi yönetmesin

    @event.listens_for(engine, "begin")
    def _begin(conn):
        # `autocommit_block` (0005 tabloyu kendi işleminde yeniden kurar) BEGIN istemez
        if conn.get_execution_options().get("isolation_level") == "AUTOCOMMIT":
            return
        if not conn.connection.dbapi_connection.in_transaction:
            conn.exec_driver_sql("BEGIN")


def _downgrade_preflight(conn) -> None:
    """Çalışacak geri alma adımlarının veri kaybı denetimleri, ilk DDL'den ÖNCE."""
    mc = context.get_context()
    steps_fn = getattr(mc, "_migrations_fn", None)
    if steps_fn is None:  # alembic iç API'si değişirse tek işlem yine korur
        return
    try:
        steps = list(steps_fn(mc.get_current_heads(), mc))
    except Exception:  # noqa: BLE001 — adım listesi hesaplanamazsa alembic kendi hatasını verir
        return
    blockers: list[str] = []
    for step in steps:
        if getattr(step, "is_upgrade", True):
            continue
        module = getattr(getattr(step, "revision", None), "module", None)
        check = getattr(module, "downgrade_blockers", None)
        if check is not None:
            blockers += [f"{step.revision.revision}: {b}" for b in check(conn)]
    if blockers:
        raise RuntimeError(
            "Geri alma reddedildi, veritabanına dokunulmadı (veri kaybı olurdu): "
            + "; ".join(blockers)
        )


def run_migrations_online() -> None:
    url = context.config.get_main_option("sqlalchemy.url") or get_settings().DATABASE_URL
    engine = make_engine(url)
    if engine.dialect.name == "sqlite":
        _transactional_sqlite(engine)
    with engine.connect() as conn:
        context.configure(
            connection=conn,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
            transactional_ddl=True,
            transaction_per_migration=False,
        )
        with context.begin_transaction():
            _downgrade_preflight(conn)
            context.run_migrations()


run_migrations_online()
