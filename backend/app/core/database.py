from collections.abc import Iterator
from typing import Any

from sqlalchemy import DateTime, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.sql import expression

from app.core.config import get_settings
from app.core.textsearch import register_sqlite


class Base(DeclarativeBase):
    pass


class utc_now(expression.FunctionElement):  # noqa: N801 - SQL işlevi gibi okunur
    """Sunucu tarafı UTC-naive zaman damgası (D-033), yalnız `server_default=utc_now()` için.
    Python tarafı değer `app.core.clock.utcnow` (`default=utcnow`); ikisi karıştırılmasın
    (`test_migration_roundtrip` denetler). `func.now()` PostgreSQL'de OTURUM saat dilimindedir;
    ham SQL ile eklenen satır UTC-naive kuralını bozardı."""

    type = DateTime()
    inherit_cache = True


@compiles(utc_now, "postgresql")
def _utc_now_pg(_element, _compiler, **_kw) -> str:
    return "(now() AT TIME ZONE 'utc')"


@compiles(utc_now)
def _utc_now_default(_element, _compiler, **_kw) -> str:
    return "CURRENT_TIMESTAMP"  # SQLite/diğerleri: zaten UTC


def make_engine(url: str) -> Engine:
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or url == "sqlite://":
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
    else:
        s = get_settings()
        kwargs.update(
            pool_size=s.DB_POOL_SIZE,
            max_overflow=s.DB_MAX_OVERFLOW,
            # kopmuş bağlantı (bulutta boşta kesilen) isteğe 500 olarak yansımasın
            pool_pre_ping=True,
            pool_recycle=s.DB_POOL_RECYCLE_SECONDS,
        )
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):
            register_sqlite(dbapi_conn)  # Türkçe katlama işlevi (arama)
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

    return engine


engine = make_engine(get_settings().DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def count(db: Session, stmt: Any) -> int:
    """SELECT COUNT(...) sonucunu int olarak döndürür (boş sonuçta 0)."""
    return int(db.scalar(stmt) or 0)


def rows_affected(result: Any) -> int:
    """UPDATE/DELETE sonucunun etkilediği satır sayısı (mypy `Result.rowcount` bilmez)."""
    return int(getattr(result, "rowcount", 0) or 0)
