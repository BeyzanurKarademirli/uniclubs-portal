"""D-025: çıkış yalnız bu cihazı kapatır (`sid` iptal listesi), tüm cihazlardan çıkış ayrı uç."""

import threading
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import ALGO, create_access_token
from app.main import app
from app.modules.auth import service as auth_service
from app.modules.auth.models import RevokedSession, User
from cli import prune_notifications
from tests.conftest import login, mk_student

ME = "/api/v1/users/me"


def _device(client) -> TestClient:
    """Aynı uygulamaya ikinci tarayıcı (ayrı çerez kavanozu)."""
    return TestClient(client.app)


def _claims(token: str) -> dict:
    return jwt.decode(token, get_settings().SECRET_KEY, algorithms=[ALGO])


def test_logout_closes_only_this_device(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    phone = _device(client)
    login(phone, "s@x.edu")
    laptop_token = client.cookies.get("access_token")
    assert _claims(laptop_token)["sid"] != _claims(phone.cookies.get("access_token"))["sid"]
    assert client.post("/api/v1/auth/logout", headers=h).status_code == 204
    assert phone.get(ME).status_code == 200  # diğer cihaz açık kalır
    assert client.get(ME, headers={"Authorization": f"Bearer {laptop_token}"}).status_code == 401
    db_session.refresh(u)
    assert u.token_version == 0  # tüm oturumlar düşmedi
    row = db_session.scalar(select(RevokedSession))
    claims = _claims(laptop_token)
    expected = datetime.fromtimestamp(claims["orig_iat"], UTC).replace(tzinfo=None) + timedelta(
        hours=get_settings().SESSION_MAX_HOURS
    )
    assert row.user_id == u.id and abs((row.expires_at - expected).total_seconds()) <= 61


def test_renewed_token_keeps_session_id_so_logout_covers_the_older_copy(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    s = get_settings()
    now = datetime.now(UTC)
    claims = {
        "sub": str(u.id),
        "role": u.role,
        "iat": int((now - timedelta(minutes=50)).timestamp()),
        "orig_iat": int((now - timedelta(minutes=50)).timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),  # ömrünün yarısından azı kaldı
        "tv": 0,
        "sid": "cihaz-1",
    }
    old = jwt.encode(claims, s.SECRET_KEY, ALGO)
    r = client.get(ME, headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 200  # Bearer yenilenmez; çerez oturumu yenilenir:
    client.cookies.set("access_token", old, domain="testserver.local")
    client.cookies.set("csrf_token", "c", domain="testserver.local")
    r = client.get(ME)
    renewed = r.cookies.get("access_token")
    assert renewed and renewed != old and _claims(renewed)["sid"] == "cihaz-1"
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "c"}).status_code == 204
    for token in (old, renewed):
        assert client.get(ME, headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert s.SESSION_MAX_HOURS > 0


def test_logout_all_requires_session_and_csrf_and_closes_every_device(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    assert client.post("/api/v1/auth/logout-all").status_code == 401
    h = login(client, "s@x.edu")
    phone = _device(client)
    login(phone, "s@x.edu")
    no_csrf = client.post("/api/v1/auth/logout-all")
    assert no_csrf.status_code == 403 and no_csrf.json()["code"] == "csrf_failed"
    assert phone.get(ME).status_code == 200
    r = client.post("/api/v1/auth/logout-all", headers=h)
    assert r.status_code == 204
    assert "access_token" not in client.cookies  # bu cihazın çerezleri temizlendi
    assert phone.get(ME).status_code == 401
    db_session.refresh(u)
    assert u.token_version == 1


def test_bearer_token_from_swagger_has_its_own_session(client, db_session):
    mk_student(db_session, "s@x.edu")
    r = client.post("/api/v1/auth/token", data={"username": "s@x.edu", "password": "Passw0rd!x"})
    bearer = {"Authorization": f"Bearer {r.json()['access_token']}"}
    browser = _device(client)
    login(browser, "s@x.edu")
    assert client.post("/api/v1/auth/logout", headers=bearer).status_code == 204
    assert client.get(ME, headers=bearer).status_code == 401
    assert browser.get(ME).status_code == 200  # tarayıcı oturumu ayrı


def test_legacy_token_without_sid_still_works_and_logout_falls_back_to_all(client, db_session):
    """Geçiş: sürüm öncesi (sid'siz) jetonlar süreleri dolana kadar geçerli; bunlarla çıkış tek
    oturumu ayırt edemediğinden eski davranışla tüm oturumları kapatır."""
    u = mk_student(db_session, "s@x.edu")
    phone = _device(client)
    login(phone, "s@x.edu")
    legacy = create_access_token(u.id, u.role)
    assert "sid" not in _claims(legacy)
    headers = {"Authorization": f"Bearer {legacy}"}
    assert client.get(ME, headers=headers).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get(ME, headers=headers).status_code == 401
    assert phone.get(ME).status_code == 401
    assert db_session.scalar(select(func.count()).select_from(RevokedSession)) == 0


@pytest.mark.parametrize("sid", [123, "", "x" * 65, None])
def test_malformed_sid_is_rejected(client, db_session, sid):
    u = mk_student(db_session, "s@x.edu")
    token = create_access_token(u.id, u.role)
    claims = {**_claims(token), "sid": sid}
    forged = jwt.encode(claims, get_settings().SECRET_KEY, ALGO)
    assert client.get(ME, headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_double_logout_and_prune(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    login(client, "s@x.edu")
    token = client.cookies.get("access_token")
    auth_service.revoke_session(db_session, token)
    auth_service.revoke_session(db_session, token)  # ikinci kez: sessizce geçer
    assert db_session.scalar(select(func.count()).select_from(RevokedSession)) == 1
    assert prune_notifications.run(db_session)["revoked_sessions"] == 0
    later = utcnow() + timedelta(hours=get_settings().SESSION_MAX_HOURS, minutes=2)
    assert prune_notifications.run(db_session, now=later)["revoked_sessions"] == 1
    assert u.id


def test_password_change_and_account_close_still_end_every_session(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    phone = _device(client)
    login(phone, "s@x.edu")
    r = client.post(
        "/api/v1/users/me/password",
        json={"current_password": "Passw0rd!x", "new_password": "Yeni12345!"},
        headers=h,
    )
    assert r.status_code == 204
    assert phone.get(ME).status_code == 401 and client.get(ME).status_code == 200
    login(phone, "s@x.edu", "Yeni12345!")
    assert (
        client.delete(ME, headers={"X-CSRF-Token": client.cookies.get("csrf_token")}).status_code
        == 204
    )
    assert phone.get(ME).status_code == 401


@pytest.mark.concurrency
def test_logout_and_logout_all_race_leaves_no_live_session(concurrent_db):
    """Aynı kullanıcının cihazlarından eşzamanlı çıkış ve tüm cihazlardan çıkış: hata/500 yok,
    sonunda hiçbir jeton geçerli değil."""
    from app.core.database import get_db

    with concurrent_db() as db:
        db.add(User(email="s@x.edu", hashed_password=auth_service.hash_password("Passw0rd!x")))
        db.commit()
    with concurrent_db() as db:
        user = db.scalar(select(User))
        tokens = [auth_service.issue_token(user) for _ in range(12)]
    errors: list[BaseException] = []
    start = threading.Barrier(len(tokens))

    def worker(i: int, token: str):
        try:
            with concurrent_db() as db:
                start.wait()
                if i % 4 == 0:
                    user = db.scalar(select(User))
                    auth_service.logout_everywhere(db, user)
                else:
                    auth_service.revoke_session(db, token)
                    auth_service.revoke_session(db, token)
        except (AppError, Exception) as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i, t)) for i, t in enumerate(tokens)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors, errors

    def _get_db():
        with concurrent_db() as db:
            yield db

    app.dependency_overrides[get_db] = _get_db
    try:
        with TestClient(app) as c:
            for token in tokens:
                r = c.get(ME, headers={"Authorization": f"Bearer {token}"})
                assert r.status_code == 401
    finally:
        app.dependency_overrides.clear()
    with concurrent_db() as db:
        assert db.scalar(select(User.token_version)) == 3
