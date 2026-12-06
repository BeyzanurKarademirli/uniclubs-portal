"""fix/meryem-guvenlik-r6: migration işlemi ve email_verified_at varsayılanı (R4-X-009, R4-X-012).

Her test, bulgunun üretildiği eski kodda kırmızı, düzeltilmiş kodda yeşildir (rapor 11).
"""

from datetime import timedelta

import pytest
from alembic import command
from sqlalchemy import select, text, update

from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.auth.models import (
    EmailVerificationToken,
    User,
)
from tests.test_badge_migration import migration_db  # noqa: F401  (fixture)
from tests.test_r4_migrations import _config, _user

REG = {"email": "a@x.edu", "password": "Passw0rd!x", "full_name": "Ayşe Yılmaz"}
VERIFY = "/api/v1/auth/verify-email"


@pytest.fixture()
def verify_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", True)


def _set_verification(monkeypatch, on: bool) -> None:
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", on)


def _user_by(db, email) -> User | None:
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


def _age_out(db, email) -> None:
    """Kayıt `UNVERIFIED_ACCOUNT_DAYS` öncesine çekilir, bağlantıları da süresi dolmuş olur."""
    u = _user_by(db, email)
    old = utcnow() - timedelta(days=get_settings().UNVERIFIED_ACCOUNT_DAYS, hours=1)
    db.execute(update(User).where(User.id == u.id).values(created_at=old))
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == u.id)
        .values(expires_at=old)
    )
    db.commit()


def _register_unverified(client, db, email="a@x.edu") -> User:
    assert client.post("/api/v1/auth/register", json={**REG, "email": email}).status_code == 202
    u = _user_by(db, email)
    assert u is not None and u.email_verified_at is None
    return u


# ====================== R4-X-009: reddedilen geri alma şemaya dokunmaz ======================
def test_x009_rejected_downgrade_leaves_schema_and_data_untouched(migration_db):  # noqa: F811
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "head")
    with engine.begin() as conn:
        _user(conn, "a@x.edu")
        conn.execute(text("UPDATE users SET email_verified_at = NULL"))  # doğrulanmamış hesap
        uid = conn.execute(text("SELECT id FROM users")).scalar()
        conn.execute(
            text(
                "INSERT INTO revoked_sessions (sid, user_id, expires_at) "
                "VALUES ('canli', :u, '2999-01-01 00:00:00')"
            ),
            {"u": uid},
        )
        head = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    with pytest.raises(RuntimeError, match="doğrulanmamış etkin hesap"):
        command.downgrade(config, "0008")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == head
        assert conn.execute(text("SELECT token_version FROM users")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM revoked_sessions")).scalar() == 1


# ====================== R4-X-012: email_verified_at veritabanı varsayılanı ======================
def test_x012_raw_sql_insert_without_verification_column_is_verified(db_session):
    """Ham SQL (elle veri aktarımı, eski test yardımcıları) ORM varsayılanını atlar."""
    db_session.execute(
        text(
            "INSERT INTO users (email, hashed_password, role, is_active, token_version, "
            "created_at) VALUES ('ham@x.edu', 'h', 'student', :a, 0, '2026-01-01 00:00:00')"
        ),
        {"a": True},
    )
    db_session.commit()
    assert _user_by(db_session, "ham@x.edu").email_verified_at is not None


def test_x012_migrated_database_defaults_and_roundtrips(migration_db):  # noqa: F811
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "head")
    raw = (
        "INSERT INTO users (email, hashed_password, role, is_active, token_version, created_at) "
        "VALUES (:e, 'h', 'student', :a, 0, '2026-01-01 00:00:00')"
    )
    with engine.begin() as conn:
        conn.execute(text(raw), {"e": "ham@x.edu", "a": True})
        assert conn.execute(text("SELECT email_verified_at FROM users")).scalar() is not None
        before = conn.execute(text("SELECT id, email, email_verified_at FROM users")).all()
    command.downgrade(config, "0011")
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, email, email_verified_at FROM users")).all() == before
