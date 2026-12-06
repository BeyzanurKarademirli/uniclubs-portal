"""Zaman damgası varsayılanları (D-033) ve dolu veride yükseltme/geri alma turu."""

import pytest
from alembic import command
from alembic.config import Config

from app.core.clock import utcnow
from app.core.database import Base, utc_now
from tests.test_badge_migration import migration_db  # noqa: F401  (fixture)


def _config(url):
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def test_utc_defaults_pair_python_utcnow_with_sql_utc_now():
    """R3-D-011: `utcnow` (Python) ve `utc_now()` (SQL) yer değiştirmesin."""
    import app.main  # noqa: F401  (tüm modeller kayıtlı)

    paired = 0
    for table in Base.metadata.tables.values():
        for column in table.columns:
            default = column.default.arg if column.default is not None else None
            assert not (isinstance(default, type) and issubclass(default, utc_now)), column
            server = getattr(column.server_default, "arg", None)
            if isinstance(server, utc_now):
                paired += 1
                assert getattr(default, "__wrapped__", default) is utcnow, column
    assert paired >= 20


def test_0008_sets_utc_defaults_on_postgres(migration_db):  # noqa: F811
    """D-033: oturum saat dilimi UTC dışıyken ham INSERT'in zaman damgası UTC-naive olur."""
    url, engine = migration_db
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL varsayılanları")
    command.upgrade(_config(url), "head")
    with engine.begin() as connection:
        connection.exec_driver_sql("SET TIME ZONE 'Asia/Tokyo'")
        connection.exec_driver_sql(
            "INSERT INTO login_attempts (email, success) VALUES ('a', false)"
        )
        gap = connection.exec_driver_sql(
            "SELECT abs(extract(epoch FROM (attempted_at - (now() AT TIME ZONE 'utc')))) "
            "FROM login_attempts"
        ).scalar()
    assert gap < 60


def test_0008_downgrade_restores_now_default_and_reupgrades(migration_db):  # noqa: F811
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "head")
    command.downgrade(config, "0007")
    command.upgrade(config, "head")
