"""fix/meryem-guvenlik-r6: CSRF'siz çıkış açık oturumu kapatamaz (R4-X-014).

Her test, bulgunun üretildiği eski kodda kırmızı, düzeltilmiş kodda yeşildir (rapor 11).
"""

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.auth.models import (
    EmailVerificationToken,
    User,
)
from tests.conftest import login, mk_student
from tests.test_badge_migration import migration_db  # noqa: F401  (fixture)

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


# ====================== R4-X-014: CSRF'siz çıkış oturumu kapatamaz ======================
def test_x014_csrf_less_logout_keeps_live_session_cookies(client, db_session):
    mk_student(db_session, "s@x.edu")
    login(client, "s@x.edu")
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 403 and "set-cookie" not in r.headers
    assert client.get("/api/v1/users/me").status_code == 200


def test_x014_logout_of_a_dead_session_still_clears_cookies(client, db_session):
    client.cookies.set("access_token", "bozuk-jeton")
    client.cookies.set("csrf_token", "c")
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 204 and "access_token=" in r.headers.get("set-cookie", "")
