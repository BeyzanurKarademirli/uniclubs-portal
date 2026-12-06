"""fix/backend-hatasiz A: güvenlik ve yapılandırma sertleştirmeleri (config, jeton iptali,
oturum ömrü, parola/e-posta değişimi, parola sıfırlama, giriş kilidi, audit korumaları)."""

import logging
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import delete, select, text, update

from app.core import mailer, ratelimit
from app.core.clock import utcnow
from app.core.config import DEFAULT_SECRET_KEY, Settings, get_settings
from app.core.errors import AppError
from app.core.security import ALGO, CSRF_COOKIE, create_access_token, needs_renewal
from app.main import app
from app.modules.audit.models import RETENTION_FLAG, AuditLog
from app.modules.auth import service as auth_service
from app.modules.auth.models import LoginAttempt, PasswordResetToken, User
from tests.conftest import api_routes, login, mk_student

GOOD = {
    "ENV": "production",
    "SECRET_KEY": "x" * 40,
    "FRONTEND_URL": "https://uniclubs.example.edu",
    "ALLOWED_ORIGINS": "https://uniclubs.example.edu",
    "EMAIL_BACKEND": "smtp",
    "SMTP_HOST": "smtp.example.edu",
    "SMTP_FROM": "UniClubs <no-reply@example.edu>",
    "BCRYPT_ROUNDS": 12,  # testlerde ortam 4 verir; üretim kuralı en az 10 ister
    "RATE_LIMIT_ENABLED": True,
}


def cfg(**kw) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **kw})


# ---------- #6 config ----------
def test_env_is_normalized_and_validated():
    assert (
        Settings(
            _env_file=None, ENV=" Production ", **{k: v for k, v in GOOD.items() if k != "ENV"}
        ).ENV
        == "production"
    )
    assert Settings(_env_file=None, ENV="TEST").ENV == "test"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENV="prod")  # bilinmeyen değer: sessizce geliştirmeye düşmez
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENV="")


@pytest.mark.parametrize(
    "bad",
    [
        {"SECRET_KEY": DEFAULT_SECRET_KEY},
        {"SECRET_KEY": "degistir-bunu-uzun-rastgele-bir-deger-xxxxxxxx"},
        {"SECRET_KEY": "kisa"},
        {"FRONTEND_URL": "http://localhost:5173"},
        {"FRONTEND_URL": "http://uniclubs.example.edu"},
        {"ALLOWED_ORIGINS": "*"},
        {"ALLOWED_ORIGINS": "http://localhost:5173"},
        {"ALLOWED_ORIGINS": "https://localhost"},
        {"ALLOWED_ORIGINS": "https://ok.example.edu,http://evil.example.edu"},
        {"ALLOWED_ORIGINS": ""},
        {"EMAIL_BACKEND": "console"},
    ],
)
def test_production_rejects_insecure_config(bad):
    with pytest.raises(ValidationError):
        cfg(**bad)


def test_production_accepts_secure_config_and_dev_is_lenient():
    assert cfg().is_production
    assert not Settings(_env_file=None).is_production  # geliştirmede varsayılanlar serbest


def test_default_secret_key_logs_warning(caplog, monkeypatch):
    # Geliştiricinin .env dosyasındaki gerçek anahtar testi etkilemesin (ortam .env'i ezer).
    monkeypatch.setenv("SECRET_KEY", DEFAULT_SECRET_KEY)
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="uniclubs.config"):
            get_settings()
        assert any("SECRET_KEY" in r.message for r in caplog.records)
    finally:
        get_settings.cache_clear()
        get_settings()  # testlerin paylaştığı örneği yeniden oluştur


# ---------- #27 jeton doğrulama ----------
def _tok(client, claims, secret=None):
    client.cookies.set(
        "access_token", jwt.encode(claims, secret or get_settings().SECRET_KEY, ALGO)
    )


def test_token_without_exp_or_sub_is_rejected(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    _tok(client, {"sub": str(u.id)})  # exp yok: sonsuz ömürlü jeton olmaz
    assert client.get("/api/v1/users/me").status_code == 401
    _tok(client, {"exp": datetime.now(UTC) + timedelta(minutes=5)})  # sub yok
    assert client.get("/api/v1/users/me").status_code == 401


@pytest.mark.parametrize("sub", ["²", "١٢٣", "1.5", "-1", "0", "", "9" * 30, str(2**31)])
def test_malformed_sub_is_401_not_500(client, db_session, sub):
    mk_student(db_session, "s@x.edu")
    _tok(client, {"sub": sub, "exp": datetime.now(UTC) + timedelta(minutes=5)})
    r = client.get("/api/v1/users/me")
    assert r.status_code == 401 and r.json()["code"] == "unauthenticated"


def test_optional_user_does_not_swallow_csrf_failure(db_session, make_user):
    from starlette.requests import Request

    from app.core.deps import optional_user

    u = make_user("s@x.edu")
    token = create_access_token(u.id, u.role)

    def req(method, cookies):
        scope = {
            "type": "http",
            "method": method,
            "headers": [(b"cookie", cookies.encode())],
            "query_string": b"",
            "path": "/",
        }
        return Request(scope)

    ck = f"access_token={token}; csrf_token=abc"
    with pytest.raises(AppError) as e:  # çerez oturumu + yazma + CSRF başlığı yok
        optional_user(req("POST", ck), db_session, None)
    assert e.value.code == "csrf_failed"
    assert optional_user(req("GET", ck), db_session, None).id == u.id
    assert optional_user(req("GET", "access_token=bozuk"), db_session, None) is None


def test_optional_user_is_not_used_on_write_routes():
    """Yazma uçlarında optional_user yok: CSRF denetimi atlanamaz."""

    from app.core.deps import optional_user

    def deps(d):
        yield d.call
        for s in d.dependencies:
            yield from deps(s)

    routes = list(api_routes(app))
    assert len(routes) > 50  # include_router rotaları da bulunmalı
    for path, methods, dependant in routes:
        if methods - {"GET", "HEAD", "OPTIONS"}:
            assert optional_user not in set(deps(dependant)), path


# ---------- #3 jeton iptali, parola/e-posta değişimi, oturum ömrü ----------
def _session_token(client) -> str:
    return client.cookies.get("access_token")


def test_logout_revokes_old_token(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    old = _session_token(client)
    assert client.post("/api/v1/auth/logout", headers=h).status_code == 204
    client.cookies.clear()
    client.cookies.set("access_token", old)
    assert client.get("/api/v1/users/me").status_code == 401
    assert (
        client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {old}"}).status_code
        == 401
    )


def test_logout_without_csrf_does_not_revoke(client, db_session):
    """Sahte siteden gelen çıkış isteği jetonu iptal edemez; R4-X-014'ten beri geçerli oturumun
    çerezlerini de silemez (403, zorla çıkış yok)."""
    mk_student(db_session, "s@x.edu")
    login(client, "s@x.edu")
    old = _session_token(client)
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"
    assert "set-cookie" not in r.headers
    client.cookies.clear()
    client.cookies.set("access_token", old)
    assert client.get("/api/v1/users/me").status_code == 200


def test_password_change_flow(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    other_session = _session_token(client)  # başka cihazdaki oturum
    url = "/api/v1/users/me/password"
    wrong = client.post(
        url, json={"current_password": "yanlis", "new_password": "Yeni1234!"}, headers=h
    )
    assert wrong.status_code == 403 and wrong.json()["code"] == "invalid_current_password"
    same = client.post(
        url, json={"current_password": "Passw0rd!x", "new_password": "Passw0rd!x"}, headers=h
    )
    assert same.status_code == 422 and same.json()["code"] == "same_password"
    short = client.post(
        url, json={"current_password": "Passw0rd!x", "new_password": "kisa"}, headers=h
    )
    assert short.status_code == 422
    ok = client.post(
        url, json={"current_password": "Passw0rd!x", "new_password": "Yeni1234!"}, headers=h
    )
    assert ok.status_code == 204
    assert client.get("/api/v1/users/me").status_code == 200  # bu oturum yenilendi
    assert client.cookies.get("access_token") != other_session
    client.cookies.clear()
    client.cookies.set("access_token", other_session)
    assert client.get("/api/v1/users/me").status_code == 401  # eski jeton düştü
    client.cookies.clear()
    bad = client.post("/api/v1/auth/login", json={"email": "s@x.edu", "password": "Passw0rd!x"})
    assert bad.status_code == 401
    login(client, "s@x.edu", "Yeni1234!")
    assert any("parolanız değiştirildi" in m["subject"] for m in mailer.outbox)


def test_password_change_requires_login(client):
    r = client.post(
        "/api/v1/users/me/password", json={"current_password": "a", "new_password": "Yeni1234!"}
    )
    assert r.status_code == 401


def test_email_change_requires_current_password(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    old = _session_token(client)
    r = client.patch("/api/v1/users/me", json={"email": "yeni@x.edu"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "current_password_required"
    r = client.patch(
        "/api/v1/users/me", json={"email": "yeni@x.edu", "current_password": "yanlis"}, headers=h
    )
    assert r.status_code == 403
    # aynı e-posta ya da yalnızca profil alanı: parola gerekmez (ön yüz hep e-posta gönderir)
    assert (
        client.patch(
            "/api/v1/users/me", json={"email": "S@x.edu", "department": "CS"}, headers=h
        ).status_code
        == 200
    )
    r = client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["email"] == "yeni@x.edu"
    assert client.get("/api/v1/users/me").status_code == 200  # bu oturum yenilendi
    client.cookies.clear()
    client.cookies.set("access_token", old)
    assert client.get("/api/v1/users/me").status_code == 401  # eski oturumlar düştü


def test_account_closure_revokes_token(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    old = _session_token(client)
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    client.cookies.set("access_token", old)
    assert client.get("/api/v1/users/me").status_code == 401
    assert db_session.scalar(select(User.token_version).where(User.email.like("deleted-%"))) >= 1


def test_token_version_mismatch_is_401(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    login(client, "s@x.edu")
    db_session.execute(update(User).where(User.id == u.id).values(token_version=5))
    db_session.commit()
    assert client.get("/api/v1/users/me").status_code == 401


def test_legacy_token_without_tv_still_valid(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    _tok(
        client,
        {"sub": str(u.id), "role": "student", "exp": datetime.now(UTC) + timedelta(minutes=30)},
    )
    assert client.get("/api/v1/users/me").status_code == 200


def test_absolute_session_lifetime(client, db_session, monkeypatch):
    u = mk_student(db_session, "s@x.edu")
    s = get_settings()
    long_ago = (datetime.now(UTC) - timedelta(hours=s.SESSION_MAX_HOURS + 1)).timestamp()
    t = create_access_token(u.id, u.role, orig_iat=long_ago)
    client.cookies.set("access_token", t)
    assert client.get("/api/v1/users/me").status_code == 401  # kayan yenileme ömrü uzatamaz
    # sınıra yakın oturum: yeni jeton mutlak süreyi aşmaz
    start = (
        datetime.now(UTC) - timedelta(hours=s.SESSION_MAX_HOURS) + timedelta(minutes=10)
    ).timestamp()
    near_cap = jwt.decode(
        create_access_token(u.id, u.role, orig_iat=start), s.SECRET_KEY, algorithms=[ALGO]
    )
    assert near_cap["exp"] <= int(start) + s.SESSION_MAX_HOURS * 3600
    assert not needs_renewal(near_cap)  # üst sınırda: uzatılacak bir şey yok
    fresh = jwt.decode(create_access_token(u.id, u.role), s.SECRET_KEY, algorithms=[ALGO])
    assert fresh["orig_iat"] == fresh["iat"] and fresh["tv"] == 0


def test_sliding_renewal_keeps_orig_iat(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    s = get_settings()
    start = datetime.now(UTC) - timedelta(hours=2)
    old = jwt.encode(
        {
            "sub": str(u.id),
            "role": "student",
            "tv": 0,
            "iat": int(start.timestamp()),
            "orig_iat": int(start.timestamp()),
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        s.SECRET_KEY,
        ALGO,
    )
    csrf = client.cookies.get(CSRF_COOKIE)
    client.cookies.clear()
    client.cookies.set("access_token", old)
    client.cookies.set(CSRF_COOKIE, csrf)
    r = client.get("/api/v1/users/me", headers=h)
    new = r.headers["set-cookie"]
    assert "access_token=" in new
    token = _cookie_attrs(r, "access_token").split(";")[0].split("=", 1)[1]
    renewed = jwt.decode(token, s.SECRET_KEY, algorithms=[ALGO])
    assert renewed["orig_iat"] == int(start.timestamp())


# ---------- #2 CSRF çerezi ----------
def _cookie_attrs(response, name):
    for h in response.headers.get_list("set-cookie"):
        if h.startswith(f"{name}="):
            return h
    return None


def test_csrf_cookie_has_same_max_age_as_access_cookie(client, db_session):
    mk_student(db_session, "s@x.edu")
    r = client.post("/api/v1/auth/login", json={"email": "s@x.edu", "password": "Passw0rd!x"})
    age = get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60
    assert f"Max-Age={age}" in _cookie_attrs(r, "access_token")
    assert f"Max-Age={age}" in _cookie_attrs(r, "csrf_token")


def test_sliding_renewal_rewrites_both_cookies_same_csrf_value(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    csrf = client.cookies.get(CSRF_COOKIE)
    near = datetime.now(UTC) + timedelta(minutes=5)
    now = int(datetime.now(UTC).timestamp())
    tok = jwt.encode(
        {"sub": str(u.id), "tv": 0, "iat": now, "orig_iat": now, "exp": near},
        get_settings().SECRET_KEY,
        ALGO,
    )
    client.cookies.set("access_token", tok)
    r = client.get("/api/v1/users/me", headers=h)
    assert _cookie_attrs(r, "access_token") and _cookie_attrs(r, "csrf_token")
    assert f"csrf_token={csrf}" in _cookie_attrs(r, "csrf_token")  # değer korunur, ömür uzar


def test_me_regenerates_missing_csrf_cookie(client, db_session):
    mk_student(db_session, "s@x.edu")
    login(client, "s@x.edu")
    client.cookies.delete(CSRF_COOKIE)
    r = client.get("/api/v1/users/me")
    assert r.status_code == 200 and _cookie_attrs(r, "csrf_token")
    # varsa dokunmaz
    assert _cookie_attrs(client.get("/api/v1/users/me"), "csrf_token") is None


# ---------- #13 giriş: sahte doğrulama, e-posta+IP kilidi, temizlik, hız sınırı ----------
def test_login_unknown_user_pays_dummy_verification(client, monkeypatch):
    calls = []
    monkeypatch.setattr(auth_service, "verify_dummy", lambda pw: calls.append(pw))
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": "yok@x.edu", "password": "Passw0rd!x"}
        ).status_code
        == 401
    )
    assert calls == ["Passw0rd!x"]


def test_login_inactive_user_pays_dummy_verification(client, db_session, monkeypatch):
    u = mk_student(db_session, "s@x.edu")
    u.is_active = False
    db_session.commit()
    calls = []
    monkeypatch.setattr(auth_service, "verify_dummy", lambda pw: calls.append(pw))
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": "s@x.edu", "password": "Passw0rd!x"}
        ).status_code
        == 401
    )
    assert calls == ["Passw0rd!x"]


def test_lock_is_per_email_and_ip(db_session):
    mk_student(db_session, "victim@x.edu")
    for _ in range(5):  # saldırgan kendi IP'sinden 5 kez dener
        with pytest.raises(AppError) as e:
            auth_service.authenticate(db_session, "victim@x.edu", "yanlis", "6.6.6.6")
        assert e.value.code == "invalid_credentials"
    with pytest.raises(AppError) as e:
        auth_service.authenticate(db_session, "victim@x.edu", "yanlis", "6.6.6.6")
    assert e.value.code == "login_locked"
    # kurban kendi IP'sinden hâlâ girebilir (hesabı kilitleme DoS'u kapandı)
    user, _tok = auth_service.authenticate(db_session, "victim@x.edu", "Passw0rd!x", "1.2.3.4")
    assert user.email == "victim@x.edu"


def test_lock_applies_to_unknown_accounts_too_no_enumeration(db_session):
    for _ in range(5):
        with pytest.raises(AppError):
            auth_service.authenticate(db_session, "yok@x.edu", "yanlis", "6.6.6.6")
    with pytest.raises(AppError) as e:
        auth_service.authenticate(db_session, "yok@x.edu", "yanlis", "6.6.6.6")
    assert e.value.code == "login_locked"  # var olan hesapla aynı davranış


def test_distributed_attempts_hit_global_email_threshold(db_session, monkeypatch):
    mk_student(db_session, "victim@x.edu")
    monkeypatch.setattr(get_settings(), "LOGIN_MAX_ATTEMPTS_PER_EMAIL", 6)
    for i in range(6):
        with pytest.raises(AppError):
            auth_service.authenticate(db_session, "victim@x.edu", "yanlis", f"9.9.9.{i}")
    with pytest.raises(AppError) as e:
        auth_service.authenticate(db_session, "victim@x.edu", "Passw0rd!x", "1.2.3.4")
    assert e.value.code == "login_locked"


def test_login_attempts_pruned_after_24h(db_session):
    from cli import prune_notifications

    now = utcnow()
    db_session.add_all(
        [
            LoginAttempt(
                email="a@x.edu", ip_address="1.1.1.1", attempted_at=now - timedelta(hours=25)
            ),
            LoginAttempt(
                email="b@x.edu", ip_address="1.1.1.1", attempted_at=now - timedelta(hours=1)
            ),
        ]
    )
    db_session.commit()
    assert prune_notifications.run(db_session)["login_attempts"] == 1
    assert [a.email for a in db_session.scalars(select(LoginAttempt))] == ["b@x.edu"]


def test_rate_limiter_blocks_after_limit(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(s, "RATE_LIMIT_PER_MINUTE", 3)
    ratelimit.reset()
    try:
        codes = [
            client.post(
                "/api/v1/auth/login", json={"email": "yok@x.edu", "password": "Passw0rd!x"}
            ).status_code
            for _ in range(5)
        ]
        assert codes == [401, 401, 401, 429, 429]
        assert (
            client.post("/api/v1/auth/login", json={"email": "yok@x.edu", "password": "x"}).json()[
                "code"
            ]
            == "rate_limit_exceeded"
        )
        # başka kova (kayıt) ayrı sayılır
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": "a@x.edu", "password": "Passw0rd!x", "full_name": "Ayşe"},
            ).status_code
            == 201
        )
    finally:
        ratelimit.reset()


def test_rate_limiter_window_slides():
    ratelimit.reset()
    assert all(ratelimit.hit("t", "ip", 2, now=0.0 + i) for i in range(2))
    assert not ratelimit.hit("t", "ip", 2, now=10.0)
    assert ratelimit.hit("t", "ip", 2, now=100.0)  # pencere geçti
    ratelimit.reset()


# ---------- #18 parola bayt sınırı ----------
def test_password_over_72_bytes_rejected_even_if_under_72_chars(client):
    pw = "ş" * 40 + "A1!aaaaa"  # 48 karakter ama 88 bayt
    assert len(pw) < 72 < len(pw.encode())
    r = client.post(
        "/api/v1/auth/register", json={"email": "a@x.edu", "password": pw, "full_name": "Ayşe"}
    )
    assert r.status_code == 422
    ok = "ş" * 30 + "A1!aaaaa"  # 68 bayt
    assert (
        client.post(
            "/api/v1/auth/register", json={"email": "a@x.edu", "password": ok, "full_name": "Ayşe"}
        ).status_code
        == 201
    )


def test_legacy_long_password_hash_still_verifies():
    """Eski kayıtların özetleri (72 bayta kırpılmış) bozulmaz."""
    import bcrypt

    from app.core.security import verify_password

    pw = "ş" * 40 + "A1!aaaaa"
    legacy = bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt(4)).decode()
    assert verify_password(pw, legacy)


# ---------- parola sıfırlama ----------
RESET = "/api/v1/auth/password-reset"


def _mail_token() -> str:
    body = mailer.outbox[-1]["body"]
    return body.split("token=")[1].split()[0]


def test_reset_request_constant_response_no_enumeration(client, db_session):
    mk_student(db_session, "s@x.edu")
    a = client.post(f"{RESET}/request", json={"email": "s@x.edu"})
    b = client.post(f"{RESET}/request", json={"email": "yok@x.edu"})
    assert a.status_code == b.status_code == 202 and a.json() == b.json() == {"status": "ok"}
    assert [m["to"] for m in mailer.outbox] == ["s@x.edu"]  # yalnızca var olan hesaba e-posta


def test_reset_full_flow_single_use_and_revokes_sessions(client, db_session):
    mk_student(db_session, "s@x.edu")
    login(client, "s@x.edu")
    old = _session_token(client)
    client.cookies.clear()
    client.post(f"{RESET}/request", json={"email": "S@X.edu"})
    raw = _mail_token()
    row = db_session.scalar(select(PasswordResetToken))
    assert row.token_hash != raw and len(row.token_hash) == 64  # yalnızca özet saklanır
    bad = client.post(f"{RESET}/confirm", json={"token": "x" * 43, "new_password": "Yeni1234!"})
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_reset_token"
    weak = client.post(f"{RESET}/confirm", json={"token": raw, "new_password": "kisa"})
    assert weak.status_code == 422
    ok = client.post(f"{RESET}/confirm", json={"token": raw, "new_password": "Yeni1234!"})
    assert ok.status_code == 200
    again = client.post(f"{RESET}/confirm", json={"token": raw, "new_password": "Baska1234!"})
    assert again.status_code == 400  # tek kullanımlık
    client.cookies.set("access_token", old)
    assert client.get("/api/v1/users/me").status_code == 401  # eski oturumlar düştü
    client.cookies.clear()
    login(client, "s@x.edu", "Yeni1234!")


def test_reset_token_expires(client, db_session):
    mk_student(db_session, "s@x.edu")
    client.post(f"{RESET}/request", json={"email": "s@x.edu"})
    raw = _mail_token()
    db_session.execute(
        update(PasswordResetToken).values(expires_at=utcnow() - timedelta(minutes=1))
    )
    db_session.commit()
    r = client.post(f"{RESET}/confirm", json={"token": raw, "new_password": "Yeni1234!"})
    assert r.status_code == 400


def test_reset_request_cooldown_and_inactive_account(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    client.post(f"{RESET}/request", json={"email": "s@x.edu"})
    client.post(f"{RESET}/request", json={"email": "s@x.edu"})  # 60 sn içinde ikinci jeton yok
    assert len(db_session.scalars(select(PasswordResetToken)).all()) == 1
    u.is_active = False
    db_session.commit()
    mailer.outbox.clear()
    db_session.execute(delete(PasswordResetToken))
    db_session.commit()
    client.post(f"{RESET}/request", json={"email": "s@x.edu"})
    assert mailer.outbox == [] and db_session.scalar(select(PasswordResetToken)) is None


def test_reset_for_closed_account_token_is_void(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    client.post(f"{RESET}/request", json={"email": "s@x.edu"})
    raw = _mail_token()
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    assert (
        client.post(
            f"{RESET}/confirm", json={"token": raw, "new_password": "Yeni1234!"}
        ).status_code
        == 400
    )


def test_reset_email_not_sent_on_rollback(db_session):
    mk_student(db_session, "s@x.edu")
    mailer.outbox.clear()
    db_session.execute(text("select 1"))  # işlem başlasın (gerçek akışta önce bir sorgu vardır)
    auth_service.queue_email(db_session, "s@x.edu", "x", "y")
    db_session.rollback()
    db_session.commit()
    assert mailer.outbox == []


# ---------- #21 mailer ----------
def test_mail_subject_crlf_stripped():
    mailer.outbox.clear()
    mailer.deliver("a@x.edu", "Merhaba\r\nBcc: kurban@x.edu\nX", "gövde")
    assert mailer.outbox[0]["subject"] == "Merhaba Bcc: kurban@x.edu X"
    assert "\n" not in mailer.outbox[0]["subject"] and "\r" not in mailer.outbox[0]["subject"]


# ---------- #5 create_admin, #32 seed ----------
def test_create_admin_creates_student_profile_and_validates(db_session):
    from cli import create_admin

    u = create_admin.run(db_session, "Admin@Firat.edu.tr", "Passw0rd!x", "Ada Yönetici")
    assert (
        u.role == "admin"
        and u.student.full_name == "Ada Yönetici"
        and u.student.email == "admin@firat.edu.tr"
    )
    for args, msg in (
        (("bozuk", "Passw0rd!x"), "Geçersiz e-posta"),
        (("admin@firat.edu.tr", "Passw0rd!x"), "zaten kayıtlı"),
        (("b@firat.edu.tr", "kisa"), "en az 8"),
        (("b@firat.edu.tr", "ş" * 40), "72 bayt"),
    ):
        with pytest.raises(SystemExit) as e:
            create_admin.run(db_session, *args)
        assert msg in str(e.value) and not isinstance(e.value.code, int)


def test_create_admin_password_from_env_and_prompt(monkeypatch):
    from cli import create_admin

    assert create_admin._password("arg") == "arg"
    monkeypatch.setenv("ADMIN_PASSWORD", "envpass123")
    assert create_admin._password(None) == "envpass123"
    monkeypatch.delenv("ADMIN_PASSWORD")
    answers = iter(["abcd1234", "abcd1234"])
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda _p: next(answers))
    assert create_admin._password(None) == "abcd1234"
    answers2 = iter(["abcd1234", "farkli"])
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda _p: next(answers2))
    with pytest.raises(SystemExit):
        create_admin._password(None)


def test_seed_refuses_production_unless_forced(db_session, monkeypatch):
    from cli import seed

    monkeypatch.setattr(get_settings(), "ENV", "production")
    with pytest.raises(SystemExit) as e:
        seed.run(db_session)
    assert "production" in str(e.value)
    assert db_session.scalar(select(User.id)) is None
    assert seed.run(db_session, force_demo=True)["clubs"] == 2


# ---------- #17 audit ----------
def test_audit_target_repr_has_no_email(client, db_session, make_user):
    make_user("admin@x.edu", "admin")
    h = login(client, "admin@x.edu")
    r = client.post(
        "/api/v1/students",
        json={"email": "yeni@x.edu", "password": "Passw0rd!x", "full_name": "Yeni Öğrenci"},
        headers=h,
    )
    assert r.status_code == 201
    reprs = [a.target_repr for a in db_session.scalars(select(AuditLog))]
    assert reprs and all("@" not in x for x in reprs)
    assert any(x.startswith("user=") for x in reprs)


def test_audit_core_and_text_writes_blocked(db_session):
    db_session.add(AuditLog(action="x"))
    db_session.commit()
    tbl = AuditLog.__table__
    for stmt in (
        update(tbl).values(action="y"),
        delete(tbl),
        update(AuditLog).values(action="y"),
        delete(AuditLog),
        text("UPDATE audit_logs SET action='y'"),
        text("delete from audit_logs"),
    ):
        with pytest.raises(ValueError):
            db_session.execute(stmt)
        db_session.rollback()
    assert db_session.scalar(select(AuditLog.action)) == "x"
    # okuma ve ilgisiz yazma serbest
    assert db_session.execute(text("select count(*) from audit_logs")).scalar() == 1
    db_session.add(AuditLog(action="z"))
    db_session.commit()


def test_audit_retention_flag_allows_only_delete(db_session):
    db_session.add(AuditLog(action="x"))
    db_session.commit()
    db_session.info[RETENTION_FLAG] = True
    with pytest.raises(ValueError):
        db_session.execute(update(AuditLog.__table__).values(action="y"))  # güncelleme hiçbir zaman
    db_session.rollback()
    db_session.info[RETENTION_FLAG] = True
    if db_session.get_bind().dialect.name == "postgresql":  # tetikleyici de izin vermeli
        db_session.execute(text("SELECT set_config('uniclubs.audit_retention', 'on', true)"))
    db_session.execute(delete(AuditLog.__table__))
    assert db_session.scalar(select(AuditLog.id)) is None


# ---------- #33 500 yanıtında başlıklar ve CORS ----------
def test_500_response_has_security_headers_and_cors(monkeypatch):
    from app.modules.stats import service

    def boom(_db):
        raise RuntimeError("gizli ayrıntı")

    monkeypatch.setattr(service, "home", boom)
    origin = get_settings().origins[0]
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/api/v1/stats/home", headers={"Origin": origin})
    assert r.status_code == 500 and r.json()["code"] == "internal_error" and "gizli" not in r.text
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"]
    assert r.headers["access-control-allow-origin"] == origin
    assert r.headers["access-control-allow-credentials"] == "true"


def test_500_response_has_production_headers(monkeypatch):
    from app.modules.stats import service

    monkeypatch.setattr(service, "home", lambda _db: 1 / 0)
    monkeypatch.setattr(get_settings(), "ENV", "production")
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/api/v1/stats/home")
    assert r.status_code == 500
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    assert "max-age" in r.headers["Strict-Transport-Security"]


def test_404_and_validation_errors_keep_headers(client):
    for r in (client.get("/api/v1/yok"), client.get("/api/v1/events?page=0")):
        assert r.headers["X-Content-Type-Options"] == "nosniff"


# ---------- #17 PostgreSQL tetikleyicisi (TEST_POSTGRES_URL ile) ----------
@pytest.mark.concurrency
def test_pg_audit_trigger_blocks_raw_sql_but_retention_works(concurrent_db):
    import os

    from sqlalchemy.exc import DBAPIError

    from cli import prune_notifications

    if not os.environ.get("TEST_POSTGRES_URL"):
        pytest.skip("PostgreSQL tetikleyicisi yalnızca TEST_POSTGRES_URL ile denenir")
    db = concurrent_db()
    old = utcnow() - timedelta(days=400)
    db.add_all([AuditLog(action="eski", created_at=old), AuditLog(action="yeni")])
    db.commit()
    for sql in ("UPDATE audit_logs SET action='y'", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError):  # oturum korumasını atlayan ham bağlantı bile engellenir
            db.connection().exec_driver_sql(sql)
        db.rollback()
    assert prune_notifications.run(db, include_all=True)["audit_logs"] == 1
    assert [a.action for a in db.scalars(select(AuditLog))] == ["yeni"]
    db.close()
