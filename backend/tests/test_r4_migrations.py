"""0009 (e-posta giden kutusu), 0010 (e-posta doğrulaması), 0011 (oturum iptali): dolu veride
yükseltme / geri alma / yeniden yükseltme kayıpsızdır; kayıp doğuracak geri alma reddedilir."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from tests.test_badge_migration import migration_db  # noqa: F401  (fixture)


def _config(url):
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def _user(conn, email, verified="2026-01-02 03:04:05", pending=None):
    conn.execute(
        text(
            "INSERT INTO users (email, hashed_password, role, is_active, token_version, "
            "created_at, email_verified_at, pending_email) "
            "VALUES (:e, 'h', 'student', :a, 0, '2026-01-01 00:00:00', :v, :p)"
        ),
        {"e": email, "a": True, "v": verified, "p": pending},
    )


def test_0010_marks_existing_users_verified_without_touching_data(migration_db):  # noqa: F811
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "0009")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (email, hashed_password, role, is_active, token_version, "
                "created_at) VALUES ('eski@x.edu', 'h', 'student', :a, 3, '2025-05-06 07:08:09')"
            ),
            {"a": True},
        )
    command.upgrade(config, "head")
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT email, token_version, created_at, email_verified_at FROM users")
        ).one()
    assert row.email == "eski@x.edu" and row.token_version == 3
    assert str(row.email_verified_at)[:19] == str(row.created_at)[:19] == "2025-05-06 07:08:09"


def test_full_roundtrip_on_populated_data_is_lossless(migration_db):  # noqa: F811
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "head")
    with engine.begin() as conn:
        _user(conn, "a@x.edu")
        _user(conn, "b@x.edu")
        conn.execute(
            text(
                "INSERT INTO email_outbox (kind, to_addr, subject, body, status, attempts) "
                "VALUES ('security', 'a@x.edu', 'K', '', 'sent', 1)"
            )
        )
        before = conn.execute(text("SELECT id, email, token_version FROM users")).all()
    command.downgrade(config, "0008")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, email, token_version FROM users")).all() == before
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, email, token_version FROM users")).all() == before
        assert (
            conn.execute(
                text("SELECT COUNT(*) FROM users WHERE email_verified_at IS NULL")
            ).scalar()
            == 0
        )


def test_0009_downgrade_refused_while_mail_is_unsent(migration_db):  # noqa: F811
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "0009")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO email_outbox (kind, to_addr, subject, body) "
                "VALUES ('password_reset', 'a@x.edu', 'K', 'token=gizli')"
            )
        )
    with pytest.raises(RuntimeError, match="gönderilmemiş 1 posta"):
        command.downgrade(config, "0008")
    with engine.begin() as conn:
        conn.execute(text("UPDATE email_outbox SET status = 'sent', body = ''"))
    command.downgrade(config, "0008")
    command.upgrade(config, "0009")


@pytest.mark.parametrize(
    "setup,needle",
    [
        ({"verified": None}, "doğrulanmamış etkin hesap"),
        ({"pending": "yeni@x.edu"}, "bekleyen e-posta değişimi"),
    ],
)
def test_0010_downgrade_refused_when_verification_state_would_be_lost(
    migration_db, setup, needle  # noqa: F811
):
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "0010")
    with engine.begin() as conn:
        _user(conn, "a@x.edu", **setup)
    with pytest.raises(RuntimeError, match=needle):
        command.downgrade(config, "0009")
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET email_verified_at = created_at, pending_email = NULL"))
    command.downgrade(config, "0009")
    command.upgrade(config, "0010")


def test_0011_downgrade_turns_live_revocations_into_token_version_bump(
    migration_db,  # noqa: F811
):
    """Tek cihaz iptali geri almada kaybolmaz: eski şemada karşılığı tüm oturumların düşmesidir."""
    url, engine = migration_db
    config = _config(url)
    command.upgrade(config, "head")
    with engine.begin() as conn:
        _user(conn, "cikan@x.edu")
        _user(conn, "eski-iptal@x.edu")
        _user(conn, "diger@x.edu")
        ids = dict(conn.execute(text("SELECT email, id FROM users")).all())
        conn.execute(
            text(
                "INSERT INTO revoked_sessions (sid, user_id, expires_at) VALUES "
                "('canli', :a, '2999-01-01 00:00:00'), ('olu', :b, '2000-01-01 00:00:00')"
            ),
            {"a": ids["cikan@x.edu"], "b": ids["eski-iptal@x.edu"]},
        )
    command.downgrade(config, "0010")
    with engine.connect() as conn:
        versions = dict(conn.execute(text("SELECT email, token_version FROM users")).all())
    assert versions == {"cikan@x.edu": 1, "eski-iptal@x.edu": 0, "diger@x.edu": 0}
    command.upgrade(config, "head")
