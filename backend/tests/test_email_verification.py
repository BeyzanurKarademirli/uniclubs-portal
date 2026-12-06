"""D-023: e-posta doğrulaması ve kayıtta hesap varlığı sızıntısı."""

import logging
import threading
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core import mailer
from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.modules.auth import service as auth_service
from app.modules.auth.models import EmailVerificationToken, PasswordResetToken, Student, User
from cli import prune_notifications
from tests.conftest import login, mk_club, mk_student

REG = {"email": "a@x.edu", "password": "Passw0rd!x", "full_name": "Ayşe Yılmaz"}
VERIFY = "/api/v1/auth/verify-email"


@pytest.fixture()
def verify_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", True)


def _token_from(mail: dict) -> str:
    return mail["body"].split("token=")[1].split()[0]


def _mails_to(addr: str) -> list[dict]:
    return [m for m in mailer.outbox if m["to"] == addr]


def _login(client, email, pw="Passw0rd!x"):
    return client.post("/api/v1/auth/login", json={"email": email, "password": pw})


# ---------- doğrulama kapalı: sözleşme değişmez ----------
def test_off_register_logs_in_immediately_and_409_on_duplicate(client, db_session):
    r = client.post("/api/v1/auth/register", json=REG)
    assert r.status_code == 201 and r.json()["email"] == "a@x.edu"
    assert _login(client, "a@x.edu").status_code == 200
    user = db_session.scalar(select(User).where(User.email == "a@x.edu"))
    assert user.email_verified_at is not None  # kapalıyken açılan hesap doğrulanmış sayılır
    dup = client.post("/api/v1/auth/register", json=REG)
    assert dup.status_code == 409 and dup.json()["code"] == "duplicate_user"
    assert mailer.outbox == []


# ---------- doğrulama açık: kayıt ----------
def test_on_register_same_response_for_new_and_existing(client, db_session, verify_on):
    new = client.post("/api/v1/auth/register", json=REG)
    again = client.post("/api/v1/auth/register", json={**REG, "password": "Baska1234!"})
    assert new.status_code == again.status_code == 202
    assert new.json() == again.json()
    assert new.json()["status"] == "verification_sent"
    assert set(new.json()) == {"status", "message"}  # kimlik/rol gibi alan sızmaz
    assert db_session.scalar(select(func.count()).select_from(User)) == 1
    verify_mail, notice = _mails_to("a@x.edu")
    assert "/verify-email?token=" in verify_mail["body"]
    assert "kayıt denemesi" in notice["subject"] and "token=" not in notice["body"]
    assert "/forgot-password" in notice["body"]
    # ikinci deneme ilk parolayı değiştirmedi
    user = db_session.scalar(select(User).where(User.email == "a@x.edu"))
    assert user.email_verified_at is None


def test_on_existing_verified_account_owner_notified_once_per_window(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    for _ in range(3):
        r = client.post("/api/v1/auth/register", json={**REG, "email": "S@x.edu"})
        assert r.status_code == 202
    assert len(_mails_to("s@x.edu")) == 1  # posta bombası yok (15 dk'da bir)
    assert _login(client, "s@x.edu").status_code == 200  # hesap değişmedi


def test_on_every_branch_pays_the_same_bcrypt_cost(client, db_session, verify_on, monkeypatch):
    calls: list[str] = []
    real = auth_service.hash_password
    monkeypatch.setattr(auth_service, "hash_password", lambda pw: calls.append(pw) or real(pw))
    mk_student(db_session, "s@x.edu")
    client.post("/api/v1/auth/register", json={**REG, "email": "s@x.edu"})  # var olan
    client.post("/api/v1/auth/register", json=REG)  # yeni
    db_session.add(Student(user_id=None, full_name="X", email="z@x.edu", student_id="123"))
    client.post("/api/v1/auth/register", json={**REG, "email": "n@x.edu", "student_id": "123"})
    assert len(calls) == 3


def test_on_taken_student_number_does_not_leak_and_tells_mailbox_owner(
    client, db_session, verify_on
):
    u = mk_student(db_session, "s@x.edu")
    db_session.scalar(select(Student).where(Student.user_id == u.id)).student_id = "2024"
    db_session.commit()
    r = client.post("/api/v1/auth/register", json={**REG, "student_id": "2024"})
    assert r.status_code == 202
    assert db_session.scalar(select(User).where(User.email == "a@x.edu")) is None
    (mail,) = _mails_to("a@x.edu")
    assert "öğrenci numarası" in mail["body"]


def test_on_full_flow_register_verify_login(client, db_session, verify_on):
    client.post("/api/v1/auth/register", json=REG)
    blocked = _login(client, "a@x.edu")
    assert blocked.status_code == 403 and blocked.json()["code"] == "email_not_verified"
    assert "access_token" not in client.cookies
    wrong = _login(client, "a@x.edu", "Yanlis1234!")
    assert wrong.status_code == 401  # yanlış parolada doğrulama durumu sızmaz
    raw = _token_from(_mails_to("a@x.edu")[-1])
    row = db_session.scalar(select(EmailVerificationToken))
    assert row.token_hash != raw and len(row.token_hash) == 64  # yalnız özet saklanır
    assert client.post(f"{VERIFY}/confirm", json={"token": raw}).json() == {"status": "ok"}
    again = client.post(f"{VERIFY}/confirm", json={"token": raw})
    assert again.status_code == 400 and again.json()["code"] == "invalid_verification_token"
    assert _login(client, "a@x.edu").status_code == 200
    assert client.get("/api/v1/users/me").json()["pending_email"] is None


def test_on_expired_and_unknown_tokens_rejected(client, db_session, verify_on):
    client.post("/api/v1/auth/register", json=REG)
    raw = _token_from(_mails_to("a@x.edu")[-1])
    row = db_session.scalar(select(EmailVerificationToken))
    row.expires_at = utcnow() - timedelta(seconds=1)
    db_session.commit()
    for token in (raw, "y" * 43):
        r = client.post(f"{VERIFY}/confirm", json={"token": token})
        assert r.status_code == 400 and r.json()["code"] == "invalid_verification_token"


def test_on_resend_constant_response_cooldown_and_rotation(client, db_session, verify_on):
    mk_student(db_session, "verified@x.edu")
    client.post("/api/v1/auth/register", json=REG)
    first = _token_from(_mails_to("a@x.edu")[-1])
    mailer.outbox.clear()
    responses = [
        client.post(f"{VERIFY}/resend", json={"email": e})
        for e in ("yok@x.edu", "verified@x.edu", "a@x.edu")
    ]
    assert {r.status_code for r in responses} == {202}
    assert len({r.text for r in responses}) == 1
    assert mailer.outbox == []  # 60 sn bekleme: kayıttaki bağlantı yeni
    row = db_session.scalar(select(EmailVerificationToken))
    row.created_at = utcnow() - timedelta(seconds=61)
    db_session.commit()
    client.post(f"{VERIFY}/resend", json={"email": "A@x.edu"})
    (mail,) = mailer.outbox
    assert mail["to"] == "a@x.edu"
    second = _token_from(mail)
    assert client.post(f"{VERIFY}/confirm", json={"token": first}).status_code == 400  # eski öldü
    assert client.post(f"{VERIFY}/confirm", json={"token": second}).status_code == 200


def test_on_password_reset_verifies_and_evicts_squatter_password(client, db_session, verify_on):
    """Saldırgan kurbanın adresiyle kayıt açtıysa (doğrulanmamış), kurban parola sıfırlayarak
    hesabı kendi parolasına geçirir ve doğrular; saldırganın parolası artık çalışmaz."""
    client.post("/api/v1/auth/register", json={**REG, "password": "Saldirgan1!"})
    client.post("/api/v1/auth/password-reset/request", json={"email": "a@x.edu"})
    raw = _token_from(mailer.outbox[-1])
    ok = client.post(
        "/api/v1/auth/password-reset/confirm", json={"token": raw, "new_password": "Kurban123!"}
    )
    assert ok.status_code == 200
    assert _login(client, "a@x.edu", "Saldirgan1!").status_code == 401
    assert _login(client, "a@x.edu", "Kurban123!").status_code == 200


def test_on_admin_created_and_seeded_accounts_are_verified(client, db_session, verify_on):
    """Kayıt dışındaki yollar (admin, CLI, seed, kulüp yöneticisi) hesabı doğrulanmış açar."""
    mk_student(db_session, "s@x.edu")
    mk_club(db_session, manager=mk_student(db_session, "m@x.edu", role="club_manager"))
    assert _login(client, "s@x.edu").status_code == 200
    assert _login(client, "m@x.edu").status_code == 200


# ---------- profil e-posta değişimi ----------
def test_on_email_change_waits_for_new_address_confirmation(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    other = client.__class__(client.app)
    login(other, "s@x.edu")
    client.post("/api/v1/auth/password-reset/request", json={"email": "s@x.edu"})
    reset_raw = _token_from(mailer.outbox[-1])
    mailer.outbox.clear()
    r = client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    assert r.status_code == 200
    assert r.json()["email"] == "s@x.edu" and r.json()["pending_email"] == "yeni@x.edu"
    assert other.get("/api/v1/users/me").status_code == 200  # oturumlar düşmedi (henüz değişmedi)
    (verify_mail,) = _mails_to("yeni@x.edu")
    (notice,) = _mails_to("s@x.edu")
    assert "değiştiriliyor" in notice["subject"] and "y***@x.edu" in notice["body"]
    assert _login(client, "yeni@x.edu").status_code == 401  # yeni adres henüz geçerli değil
    client.cookies.clear()
    ok = client.post(f"{VERIFY}/confirm", json={"token": _token_from(verify_mail)})
    assert ok.status_code == 200
    assert other.get("/api/v1/users/me").status_code == 401  # değişim: tüm oturumlar düştü
    assert _login(client, "s@x.edu").status_code == 401
    assert _login(client, "yeni@x.edu").status_code == 200
    me = client.get("/api/v1/users/me").json()
    assert me["email"] == "yeni@x.edu" and me["pending_email"] is None
    st = db_session.scalar(select(Student))
    db_session.refresh(st)
    assert st.email == "yeni@x.edu"
    assert any("değiştirildi" in m["subject"] for m in _mails_to("s@x.edu"))
    reset = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": reset_raw, "new_password": "Yeni12345!"},
    )
    assert reset.status_code == 400  # eski adrese giden sıfırlama bağlantısı öldü


def test_on_resubmitting_current_email_cancels_pending_change(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    raw = _token_from(_mails_to("yeni@x.edu")[-1])
    r = client.patch("/api/v1/users/me", json={"email": "s@x.edu"}, headers=h)
    assert r.json()["pending_email"] is None
    assert client.post(f"{VERIFY}/confirm", json={"token": raw}).status_code == 400


def test_prune_drops_pending_change_whose_link_expired(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    assert prune_notifications.run(db_session)["stale_pending_emails"] == 0  # bağlantı canlı
    later = utcnow() + timedelta(minutes=get_settings().EMAIL_VERIFICATION_MINUTES + 1)
    assert prune_notifications.run(db_session, now=later)["stale_pending_emails"] == 1
    assert client.get("/api/v1/users/me").json()["pending_email"] is None


def test_on_pending_address_taken_meanwhile_is_409(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    raw = _token_from(_mails_to("yeni@x.edu")[-1])
    mk_student(db_session, "yeni@x.edu")  # bu arada başka hesap aldı (ör. admin ekledi)
    r = client.post(f"{VERIFY}/confirm", json={"token": raw})
    assert r.status_code == 409 and r.json()["code"] == "duplicate_email"
    user = db_session.scalar(select(User).where(User.email == "s@x.edu"))
    db_session.refresh(user)
    assert user.pending_email is None


def test_off_email_change_is_immediate_as_before(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    r = client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    assert r.json()["email"] == "yeni@x.edu" and r.json()["pending_email"] is None
    assert client.get("/api/v1/users/me").status_code == 200  # bu oturum yenilendi


def test_close_account_drops_pending_change(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    raw = _token_from(_mails_to("yeni@x.edu")[-1])
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    assert client.post(f"{VERIFY}/confirm", json={"token": raw}).status_code == 400
    user = db_session.scalar(select(User))
    db_session.refresh(user)
    assert user.pending_email is None and not user.is_active


# ---------- saklama ----------
def test_prune_deletes_stale_unverified_registrations_only(client, db_session, verify_on):
    client.post("/api/v1/auth/register", json=REG)
    client.post("/api/v1/auth/register", json={**REG, "email": "taze@x.edu"})
    mk_student(db_session, "eski-dogrulanmis@x.edu")
    old = utcnow() - timedelta(days=get_settings().UNVERIFIED_ACCOUNT_DAYS, minutes=1)
    for email in ("a@x.edu", "eski-dogrulanmis@x.edu"):
        db_session.scalar(select(User).where(User.email == email)).created_at = old
    a = db_session.scalar(select(User).where(User.email == "a@x.edu"))
    for tok in db_session.scalars(
        select(EmailVerificationToken).where(EmailVerificationToken.user_id == a.id)
    ):
        tok.expires_at = old  # R4-X-001: canlı bağlantısı olan hesap silinmez
    db_session.commit()
    out = prune_notifications.run(db_session)
    assert out["unverified_accounts"] == 1
    emails = set(db_session.scalars(select(User.email)))
    assert emails == {"taze@x.edu", "eski-dogrulanmis@x.edu"}
    assert db_session.scalar(select(func.count()).select_from(Student)) == 2  # CASCADE
    assert (
        db_session.scalar(select(func.count()).select_from(EmailVerificationToken)) == 1
    )  # yalnız tazenin jetonu


def test_startup_warns_when_production_runs_without_verification(monkeypatch, caplog):
    from app.core import startup

    s = get_settings()
    monkeypatch.setattr(s, "ENV", "production")
    monkeypatch.setattr(s, "EMAIL_VERIFICATION_REQUIRED", False)
    with caplog.at_level(logging.WARNING, logger="uniclubs.startup"):
        assert startup.check_email_verification() is False
    assert any("EMAIL_VERIFICATION_REQUIRED" in r.message for r in caplog.records)
    monkeypatch.setattr(s, "EMAIL_VERIFICATION_REQUIRED", True)
    assert startup.check_email_verification() is True


# ---------- eşzamanlılık ----------
@pytest.mark.concurrency
def test_concurrent_use_of_one_verification_token_succeeds_once(concurrent_db, monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", True)
    with concurrent_db() as db:
        u = User(email="s@x.edu", hashed_password=hash_password("Passw0rd!x"))
        u.email_verified_at = None
        db.add(u)
        db.flush()
        db.add(Student(user_id=u.id, full_name="S", email="s@x.edu"))
        u.pending_email = "yeni@x.edu"
        auth_service._issue_verification(db, u, "yeni@x.edu")
        db.commit()
    raw = _token_from(mailer.outbox[-1])
    results: list[str] = []
    start = threading.Barrier(8)

    def attempt():
        with concurrent_db() as db:
            start.wait()
            try:
                auth_service.confirm_email_verification(db, raw)
                results.append("ok")
            except AppError as error:
                results.append(error.code)

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 1, results
    assert set(results) == {"ok", "invalid_verification_token"}
    with concurrent_db() as db:
        user = db.scalar(select(User))
        assert (user.email, user.pending_email, user.token_version) == ("yeni@x.edu", None, 1)
        assert db.scalar(select(func.count()).select_from(PasswordResetToken)) == 0
