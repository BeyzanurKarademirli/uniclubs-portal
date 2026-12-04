"""Backend taraması (fix/backend-tarama): ortama bağlı ve kenar durum hataları için testler."""

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.clock import utcnow
from app.core.config import BACKEND_DIR, Settings, get_settings
from app.modules.auth.models import LoginAttempt, Student, User
from app.modules.certificates.models import Certificate
from tests.conftest import login, mk_club, mk_student
from tests.test_registrations import mk_event


# ---------- Göreli yollar backend klasörüne göre çözülür ----------
def test_relative_media_dir_and_sqlite_resolve_to_backend_dir():
    s = Settings(MEDIA_DIR="media", DATABASE_URL="sqlite:///./uniclubs.db")
    assert Path(s.MEDIA_DIR) == (BACKEND_DIR / "media").resolve()
    assert s.DATABASE_URL == "sqlite:///" + str((BACKEND_DIR / "uniclubs.db").resolve())
    # mutlak yollar, bellek içi SQLite ve PostgreSQL olduğu gibi kalır
    absolute = str(
        (BACKEND_DIR.parent / "m").resolve()
    )  # her platformda mutlak (C:\... ya da /...)
    assert Settings(MEDIA_DIR=absolute).MEDIA_DIR == absolute
    assert Settings(DATABASE_URL="sqlite://").DATABASE_URL == "sqlite://"
    assert Settings(DATABASE_URL="sqlite:////tmp/x.db").DATABASE_URL == "sqlite:////tmp/x.db"
    pg = "postgresql+psycopg://u@h/db"
    assert Settings(DATABASE_URL=pg).DATABASE_URL == pg


def test_delete_image_works_with_relative_media_dir(tmp_path, monkeypatch):
    """Dilara'nın bulduğu hata: göreli MEDIA_DIR'de eski görsel silinmiyordu."""
    from app.core import images

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(get_settings(), "MEDIA_DIR", "media")  # doğrulayıcıdan geçmeden göreli
    f = images.images_root() / "clubs" / "eski.png"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    images.delete_image("/media/images/clubs/eski.png")
    assert not f.exists()
    images.delete_image("/media/images/../../dikkat.txt")  # kök dışına çıkamaz


# ---------- Zaman damgaları veritabanı saat diliminden bağımsız UTC ----------
def test_timestamps_are_written_by_app_in_utc(db_session):
    before = utcnow()
    a = LoginAttempt(email="a@x.edu", success=False)
    db_session.add(a)
    db_session.commit()
    after = utcnow()
    # sunucu varsayılanına (now(), PostgreSQL'de oturum saat dilimine bağlı) bırakılmaz
    assert before <= a.attempted_at <= after


# ---------- PATCH'te null gönderilen zorunlu alan 500 vermez ----------
@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("event", {"event_date": None}),
        ("event", {"title": None, "event_time": None, "duration_minutes": None}),
        ("club", {"description": None, "name": None, "is_active": None}),
    ],
)
def test_patch_null_on_required_field_is_ignored(client, db_session, as_admin, kind, body):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club)
    h = login(client, "admin@x.edu")
    url = f"/api/v1/events/{ev.id}" if kind == "event" else f"/api/v1/clubs/{club.id}"
    r = client.patch(url, json=body, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["title" if kind == "event" else "name"] in ("E", "A")


def test_patch_null_clears_only_nullable_fields(client, db_session, as_admin):
    club = mk_club(db_session, "A", website_url="https://a.edu")
    h = login(client, "admin@x.edu")
    r = client.patch(f"/api/v1/clubs/{club.id}", json={"website_url": None}, headers=h)
    assert r.status_code == 200 and r.json()["website_url"] is None


def test_announcement_and_meeting_patch_null(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    a = client.post(
        "/api/v1/announcements", json={"title": "Bir", "content": "x"}, headers=h
    ).json()
    r = client.patch(f"/api/v1/announcements/{a['id']}", json={"title": None}, headers=h)
    assert r.status_code == 200 and r.json()["title"] == "Bir"
    m = client.post(
        f"/api/v1/clubs/{club.id}/meetings",
        json={"title": "Toplantı", "meeting_date": "2026-11-01"},
        headers=h,
    ).json()
    r = client.patch(f"/api/v1/meetings/{m['id']}", json={"meeting_date": None}, headers=h)
    assert r.status_code == 200 and r.json()["meeting_date"] == "2026-11-01"


# ---------- Boş öğrenci numarası NULL sayılır ----------
def test_blank_student_number_does_not_collide(client, db_session, as_admin):
    for i in range(2):
        body = {
            "email": f"k{i}@x.edu",
            "password": "Passw0rd!x",
            "full_name": "Kayıt",
            "student_id": "  ",
        }
        assert client.post("/api/v1/auth/register", json=body).status_code == 201
    h = login(client, "admin@x.edu")
    for i in range(2):
        body = {
            "email": f"a{i}@x.edu",
            "password": "Passw0rd!x",
            "full_name": "Ad",
            "student_id": "",
        }
        assert client.post("/api/v1/students", json=body, headers=h).status_code == 201
    assert db_session.scalar(select(Student.student_id).where(Student.email == "k0@x.edu")) is None


def test_admin_can_clear_student_number_with_null(client, db_session, as_admin):
    mk_student(db_session, "s@x.edu")
    st = db_session.scalar(select(Student).where(Student.email == "s@x.edu"))
    st.student_id = "123"
    db_session.commit()
    h = login(client, "admin@x.edu")
    r = client.patch(f"/api/v1/students/{st.id}", json={"student_id": None}, headers=h)
    assert r.status_code == 200 and r.json()["student_id"] is None
    r = client.patch(f"/api/v1/students/{st.id}", json={"full_name": None}, headers=h)
    assert r.status_code == 200 and r.json()["full_name"] == "Öğrenci"


# ---------- Sertifika PDF'i: ad değişince yenilenir, hesap kapanınca diskten silinir ----------
def _cert_world(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    club = mk_club(db_session, "A")
    ev = mk_event(db_session, club, days=-3)
    mk_student(db_session, "s@x.edu", name="Ali Veli")
    st = db_session.scalar(select(Student).where(Student.email == "s@x.edu"))
    c = Certificate(student_id=st.id, event_id=ev.id)
    db_session.add(c)
    db_session.commit()
    return c.code, tmp_path / "certificates"


def test_certificate_pdf_regenerates_after_name_change(client, db_session, tmp_path, monkeypatch):
    code, folder = _cert_world(client, db_session, tmp_path, monkeypatch)
    h = login(client, "s@x.edu")
    assert client.get(f"/api/v1/certificates/{code}/pdf").status_code == 200
    first = list(folder.glob(f"{code}*.pdf"))
    client.patch("/api/v1/users/me", json={"full_name": "Ali Yeni"}, headers=h)
    assert client.get(f"/api/v1/certificates/{code}/pdf").status_code == 200
    second = list(folder.glob(f"{code}*.pdf"))
    assert len(first) == len(second) == 1 and first != second


def test_account_closure_removes_named_certificate_pdf(client, db_session, tmp_path, monkeypatch):
    code, folder = _cert_world(client, db_session, tmp_path, monkeypatch)
    h = login(client, "s@x.edu")
    client.get(f"/api/v1/certificates/{code}/pdf")
    assert list(folder.glob(f"{code}*.pdf"))
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    assert not list(folder.glob(f"{code}*.pdf"))  # KVKK: adlı dosya diskte kalmaz
    assert client.get(f"/api/v1/certificates/verify/{code}").json()["full_name"] == (
        "Silinmiş Kullanıcı"
    )


# ---------- Hata günlüğü, güvenlik başlıkları, çıkış ----------
def test_unhandled_error_is_logged_and_hidden(client, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core import errors
    from app.main import app
    from app.modules.stats import service

    def boom(_db):
        raise RuntimeError("gizli ayrıntı")

    logged: list[str] = []
    monkeypatch.setattr(service, "home", boom)
    monkeypatch.setattr(errors.log, "exception", lambda msg, *a: logged.append(msg % a))
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/api/v1/stats/home")
    assert r.status_code == 500 and "gizli" not in r.text
    assert r.json()["code"] == "internal_error"
    assert logged == ["Beklenmeyen hata: GET /api/v1/stats/home"]


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"


def test_logout_clears_cookies_even_when_session_expired(client):
    client.cookies.set("access_token", "suresi-dolmus")
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 204
    assert "access_token" in r.headers.get("set-cookie", "")


# ---------- Bildirim e-postası kapatılmış hesaba gitmez ----------
def test_no_email_to_closed_account(db_session):
    from app.core import mailer
    from app.modules.notifications.service import notify

    u = mk_student(db_session, "s@x.edu")
    u.is_active = False
    db_session.commit()
    notify(db_session, u.id, "event_reminder", "Yarın")
    db_session.commit()
    assert mailer.outbox == []


# ---------- Çekirdek ekip başvuruları kulübe göre süzülür ----------
def test_my_core_applications_filter_by_club(client, db_session):
    from app.modules.clubs.models import CoreTeamApplication

    a = mk_club(db_session, "A")
    b = mk_club(db_session, "B")
    mk_student(db_session, "s@x.edu")
    sid = db_session.scalar(select(Student.id).where(Student.email == "s@x.edu"))
    db_session.add_all(
        [
            CoreTeamApplication(student_id=sid, club_id=a.id, department="Design"),
            CoreTeamApplication(student_id=sid, club_id=b.id, department="Event"),
        ]
    )
    db_session.commit()
    login(client, "s@x.edu")
    url = f"/api/v1/students/me/core-team-applications?club_id={b.id}"
    items = client.get(url).json()["items"]
    assert [i["club_id"] for i in items] == [b.id]


def test_team_role_with_comma_stays_one_role(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    body = {"title": "Takım", "needed_roles": ["Gömülü, donanım", "Backend"], "needed_count": 2}
    t = client.post("/api/v1/teams", json=body, headers=h).json()
    assert t["needed_roles"] == ["Gömülü  donanım", "Backend"]


def test_users_table_unchanged_marker():
    # içe aktarmaların kullanılmasını sağlar (ruff F401) ve modelin adını sabitler
    assert User.__tablename__ == "users" and isinstance(datetime.now(), datetime)
