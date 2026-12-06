"""fix/backend-hatasiz B: 500 kaynakları (uzunluk, NUL, kimlik taşması, sayfa, tz, görsel)."""

import threading
from datetime import timedelta
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import DataError

from app.core import images
from app.core.clock import now_tr
from app.modules.admin.schemas import StudentCreate, StudentUpdate
from app.modules.announcements.models import Announcement
from app.modules.announcements.schemas import AnnouncementCreate, AnnouncementUpdate
from app.modules.auth.models import Student
from app.modules.auth.schemas import ProfileUpdate, RegisterIn
from app.modules.clubs.models import Club
from app.modules.clubs.schemas import ClubCreate, ClubUpdate
from app.modules.events.models import Event
from app.modules.events.schemas import EventCreate, EventUpdate
from app.modules.meetings.schemas import MeetingCreate
from app.modules.messages.models import MessageReport
from app.modules.messages.schemas import MessageReportWrite
from app.modules.notifications.models import Notification
from app.modules.teams.schemas import TeamCreate
from tests.conftest import login, mk_club, mk_event, mk_student, png_bytes


# ---------- #7 şema uzunlukları DB sütunlarıyla birebir ----------
def _max_len(schema, field) -> int | None:
    prop = schema.model_json_schema()["properties"][field]
    for p in [prop, *prop.get("anyOf", [])]:
        if "maxLength" in p:
            return p["maxLength"]
    return None


def _col_len(model, col) -> int:
    return model.__table__.c[col].type.length


LENGTHS = [
    (RegisterIn, "full_name", Student, "full_name"),
    (RegisterIn, "student_id", Student, "student_id"),
    (RegisterIn, "department", Student, "department"),
    (RegisterIn, "faculty", Student, "faculty"),
    (ProfileUpdate, "full_name", Student, "full_name"),
    (ProfileUpdate, "student_id", Student, "student_id"),
    (ProfileUpdate, "department", Student, "department"),
    (ProfileUpdate, "faculty", Student, "faculty"),
    (StudentCreate, "full_name", Student, "full_name"),
    (StudentCreate, "student_id", Student, "student_id"),
    (StudentCreate, "department", Student, "department"),
    (StudentCreate, "faculty", Student, "faculty"),
    (StudentUpdate, "full_name", Student, "full_name"),
    (StudentUpdate, "student_id", Student, "student_id"),
    (StudentUpdate, "department", Student, "department"),
    (StudentUpdate, "faculty", Student, "faculty"),
    (ClubCreate, "name", Club, "name"),
    (ClubCreate, "category", Club, "category"),
    (ClubUpdate, "name", Club, "name"),
    (ClubUpdate, "category", Club, "category"),
    (EventCreate, "title", Event, "title"),
    (EventCreate, "location", Event, "location"),
    (EventUpdate, "title", Event, "title"),
    (EventUpdate, "location", Event, "location"),
    (AnnouncementCreate, "title", Announcement, "title"),
    (AnnouncementUpdate, "title", Announcement, "title"),
    (MessageReportWrite, "reason", MessageReport, "reason"),
]


@pytest.mark.parametrize("schema,field,model,col", LENGTHS)
def test_schema_max_length_equals_column_length(schema, field, model, col):
    assert _max_len(schema, field) == _col_len(model, col), (schema.__name__, field)


def test_meeting_and_team_titles_match_columns():
    from app.modules.meetings.models import MeetingSummary
    from app.modules.teams.models import ProjectTeam

    assert _max_len(MeetingCreate, "title") == _col_len(MeetingSummary, "title")
    assert _max_len(TeamCreate, "title") == _col_len(ProjectTeam, "title")


# Girdiden gelmeyen (sunucunun ürettiği/sabit) String sütunları; yeni bir String sütun eklenirse bu
# listeye ya da LENGTHS/URL testlerine eklenmeden test kırılır: sınır unutulmasın.
COVERED_ELSEWHERE = {
    ("users", "email"), ("users", "hashed_password"), ("users", "role"),
    ("students", "email"), ("login_attempts", "email"), ("login_attempts", "ip_address"),
    ("password_reset_tokens", "token_hash"),
    ("clubs", "logo"), ("clubs", "website_url"), ("events", "image"), ("events", "gallery_url"),
    ("events", "status"), ("event_registrations", "status"), ("event_waitlist", "status"),
    ("memberships", "status"), ("core_team_applications", "status"),
    ("core_team_applications", "department"),
    ("announcements", "announcement_type"), ("announcements", "image"),
    ("audit_logs", "action"), ("audit_logs", "target_type"), ("audit_logs", "target_repr"),
    ("audit_logs", "ip_address"),
    ("badges", "code"), ("badges", "name"), ("badges", "description"), ("badges", "icon"),
    ("certificates", "code"), ("messages", "sender_name"),
    ("notifications", "type"), ("notifications", "title"), ("notifications", "url"),
    ("notifications", "dedupe_key"),
    ("project_teams", "competition"), ("project_teams", "needed_roles"),
    ("project_teams", "status"), ("team_join_requests", "status"),
    ("meeting_summaries", "title"), ("project_teams", "title"),  # test_meeting_and_team_titles
    # ADR-016: adresler EmailStr (users.email ile aynı), konu [:300] kırpılır, diğerleri sunucunun
    ("users", "pending_email"), ("email_verification_tokens", "email"),
    ("email_verification_tokens", "token_hash"),
    ("email_outbox", "to_addr"), ("email_outbox", "subject"), ("email_outbox", "kind"),
    ("email_outbox", "claimed_by"), ("email_outbox", "last_error"),
    ("revoked_sessions", "sid"),  # sunucunun ürettiği oturum kimliği; JWT'de <= 64 denetlenir
}  # fmt: skip


def test_every_string_column_is_accounted_for():
    from app.core.database import Base

    cols = {
        (t.name, c.name)
        for t in Base.metadata.tables.values()
        for c in t.columns
        if getattr(c.type, "length", None) and c.type.__class__.__name__ == "String"
    }
    covered = {(m.__tablename__, c) for _s, _f, m, c in LENGTHS} | COVERED_ELSEWHERE
    assert cols - covered == set(), f"sınırı belirsiz String sütunları: {sorted(cols - covered)}"


def test_url_and_role_lengths(client, db_session):
    from pydantic import ValidationError

    long_path = "a" * 500
    with pytest.raises(ValidationError):
        ClubCreate(name="Kulüp", manager_email="a@x.edu", website_url=f"https://x.edu/{long_path}")
    with pytest.raises(ValidationError):
        EventCreate(
            title="Etkinlik", event_date="2030-01-01", event_time="10:00",
            gallery_url=f"https://drive.google.com/{long_path}",
        )  # fmt: skip
    ok = ClubCreate(name="Kulüp", manager_email="a@x.edu", website_url="https://x.edu/" + "a" * 400)
    assert ok.website_url
    # needed_roles: her rol ≤ 50, birleşik ≤ 300 (String(300))
    with pytest.raises(ValidationError):
        TeamCreate(title="Ekip", needed_roles=["r" * 51])
    with pytest.raises(ValidationError):
        TeamCreate(title="Ekip", needed_roles=["r" * 40] * 8)  # 8*40 + 7 = 327 > 300
    t = TeamCreate(title="Ekip", needed_roles=["Backend, API", " ", "UI"])
    assert t.needed_roles == ["Backend  API", "UI"]  # virgül listeyi bölmez, boşlar atılır
    assert len(",".join(TeamCreate(title="Ekip", needed_roles=["r" * 40] * 7).needed_roles)) <= 300


# ---------- #7 NUL, kimlik, sayfa ----------
def test_nul_in_body_text_rejected(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "a@x.edu", "password": "Passw0rd!x", "full_name": "Ay\u0000şe"},
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "a@x.edu", "password": "Passw0rd!\u0000x", "full_name": "Ayşe"},
    )
    assert r.status_code == 422


def test_nul_in_nested_list_rejected(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    r = client.post(
        "/api/v1/teams", json={"title": "Ekip", "needed_roles": ["a\u0000b"]}, headers=h
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/events?q=a%00b",
        "/api/v1/events/archive?q=a%00b",
        "/api/v1/clubs?q=a%00b",
        "/api/v1/clubs?category=a%00b",
        "/api/v1/teams?role=a%00b",
    ],
)
def test_nul_in_query_rejected(client, url):
    assert client.get(url).status_code == 422


def test_long_search_text_rejected(client):
    assert client.get("/api/v1/events?q=" + "a" * 101).status_code == 422
    assert client.get("/api/v1/events?q=" + "a" * 100).status_code == 200


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/events/0",
        f"/api/v1/events/{2**31}",
        f"/api/v1/events/{2**63}",
        "/api/v1/clubs/99999999999",
        "/api/v1/clubs/-1",
        "/api/v1/announcements/99999999999",
        f"/api/v1/events?club_id={2**31}",
        f"/api/v1/announcements?club_id={2**63}",
        f"/api/v1/events/{2**31}/ratings",
        f"/api/v1/clubs/{2**31}/meetings",
        f"/api/v1/teams/{2**31}",
    ],
)
def test_oversized_or_nonpositive_ids_are_422(client, url):
    r = client.get(url)
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert client.get("/api/v1/events/2147483647").status_code == 404  # üst sınır geçerli, yok


@pytest.mark.parametrize(
    "path",
    ["/events", "/events/archive", "/clubs", "/announcements", "/teams"],
)
def test_page_upper_bound_on_lists(client, path):
    assert client.get(f"/api/v1{path}?page=100001").status_code == 422
    assert client.get(f"/api/v1{path}?page=100000").status_code == 200  # taşmadan boş sayfa


def test_page_upper_bound_on_authenticated_lists(client, db_session, make_user):
    make_user("admin@x.edu", "admin")
    mk_student(db_session, "s@x.edu")
    login(client, "admin@x.edu")
    for p in ("/admin/audit-log", "/students"):
        assert client.get(f"/api/v1{p}?page=100001").status_code == 422
        assert client.get(f"/api/v1{p}?page=100000").status_code == 200
    login(client, "s@x.edu")
    for p in ("/notifications", "/certificates/me", "/students/me/registrations",
              "/students/me/clubs", "/students/me/core-team-applications"):  # fmt: skip
        assert client.get(f"/api/v1{p}?page=100001").status_code == 422
        assert client.get(f"/api/v1{p}?page=100000").status_code == 200


def test_data_error_handler_returns_422():
    from fastapi.testclient import TestClient

    from app.main import create_app

    a = create_app()

    @a.get("/boom-data")
    def _boom():
        raise DataError("INSERT ...", {}, Exception("value too long"))

    @a.get("/boom-overflow")
    def _boom2():
        raise OverflowError("Python int too large to convert to SQLite INTEGER")

    with TestClient(a, raise_server_exceptions=False) as c:
        for p in ("/boom-data", "/boom-overflow"):
            r = c.get(p)
            assert r.status_code == 422 and r.json()["code"] == "invalid_value", p
            assert r.headers["X-Content-Type-Options"] == "nosniff"


# ---------- #30 etkinlik saati ----------
def _ev_body(**kw):
    start = now_tr() + timedelta(days=3)
    return {
        "title": "Etkinlik",
        "event_date": start.date().isoformat(),
        "event_time": "14:00:00",
        **kw,
    }


def test_event_time_with_timezone_is_422_not_500(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    for t in ("14:00:00+03:00", "14:00:00Z", "11:00:00-05:00"):
        r = client.post("/api/v1/events", json=_ev_body(event_time=t), headers=h)
        assert r.status_code == 422, t
    ok = client.post("/api/v1/events", json=_ev_body(), headers=h)
    assert ok.status_code == 201
    r = client.patch(
        f"/api/v1/events/{ok.json()['id']}", json={"event_time": "10:00+03:00"}, headers=h
    )
    assert r.status_code == 422
    assert (
        client.patch(
            f"/api/v1/events/{ok.json()['id']}", json={"event_time": "10:00"}, headers=h
        ).status_code
        == 200
    )


def test_event_date_range(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    for d in ("0001-01-01", "9999-12-31", "1999-12-31", "2101-01-01"):
        r = client.post("/api/v1/events", json=_ev_body(event_date=d), headers=h)
        assert r.status_code == 422, d


# ---------- #23 bildirim alanları ----------
def test_notification_title_truncated_to_column(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, approved=False, title="T" * 200)
    mk_student(db_session, "adm@x.edu", "admin")
    h = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/approve", headers=h).status_code == 200
    n = db_session.scalar(select(Notification).where(Notification.type == "event_approved"))
    assert len(n.title) == 200 and n.title.startswith("Etkinliğiniz onaylandı: TTT")


# ---------- #15/#31 görseller ----------
def _upload(client, club_id, data, h, name="x.png"):
    return client.post(
        f"/api/v1/clubs/{club_id}/logo", files={"file": (name, data, "image/png")}, headers=h
    )


def _club_world(db):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    return mk_club(db, "A", mgr)


def test_image_pixel_limit_and_bomb_are_422(client, db_session, monkeypatch):
    club = _club_world(db_session)
    h = login(client, "m@x.edu")
    monkeypatch.setattr(images, "MAX_PIXELS", 10_000)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10_000)
    r = _upload(client, club.id, png_bytes((200, 100)), h)  # 20.000 px: sınır aşıldı
    assert r.status_code == 422 and r.json()["code"] == "image_too_large"
    r = _upload(client, club.id, png_bytes((300, 300)), h)  # 90.000 px: Pillow bombası (>2x)
    assert r.status_code == 422 and r.json()["code"] in ("image_too_large", "invalid_image")
    assert _upload(client, club.id, png_bytes((50, 50)), h).status_code == 200


def test_truncated_and_corrupt_images_are_422(client, db_session):
    club = _club_world(db_session)
    h = login(client, "m@x.edu")
    good = png_bytes((300, 300))
    for name, data in (
        ("kesik", good[: len(good) // 2]),
        ("bozuk-ortada", good[:60] + b"\xff" * 80 + good[140:]),
        ("bos", b""),
        ("jpeg-basligi", b"\xff\xd8\xff\xe0" + b"\x00" * 50),
    ):
        r = _upload(client, club.id, data, h)
        assert r.status_code == 422 and r.json()["code"] == "invalid_image", name


def test_exif_orientation_applied_and_exif_stripped(client, db_session):
    club = _club_world(db_session)
    h = login(client, "m@x.edu")
    img = Image.new("RGB", (80, 40), "blue")  # yatay; EXIF yönü 6 = 90° döndür
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    r = client.post(
        f"/api/v1/clubs/{club.id}/logo", files={"file": ("a.jpg", buf.getvalue(), "image/jpeg")},
        headers=h,
    )  # fmt: skip
    assert r.status_code == 200
    path = images.images_root() / r.json()["logo"].split("/media/images/")[1]
    with Image.open(path) as out:
        assert out.size == (40, 80)  # yön uygulandı: dikey oldu
        assert not out.getexif().get(0x0112)  # EXIF atıldı


def test_animated_webp_reduced_to_first_frame(client, db_session):
    club = _club_world(db_session)
    h = login(client, "m@x.edu")
    frames = [Image.new("RGB", (40, 40), c) for c in ("red", "green", "blue")]
    buf = BytesIO()
    frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:], duration=50)
    r = client.post(
        f"/api/v1/clubs/{club.id}/logo", files={"file": ("a.webp", buf.getvalue(), "image/webp")},
        headers=h,
    )  # fmt: skip
    assert r.status_code == 200
    path = images.images_root() / r.json()["logo"].split("/media/images/")[1]
    with Image.open(path) as out:
        assert getattr(out, "n_frames", 1) == 1


def test_image_processing_runs_off_the_event_loop(client, db_session, monkeypatch):
    club = _club_world(db_session)
    h = login(client, "m@x.edu")
    seen: list[str] = []
    real = images._process

    def spy(data, subdir):
        seen.append(threading.current_thread().name)
        return real(data, subdir)

    monkeypatch.setattr(images, "_process", spy)
    assert _upload(client, club.id, png_bytes(), h).status_code == 200
    assert seen and seen[0] != threading.main_thread().name


# ---------- #37/#1 dosya silme commit sonrası, yetim dosya temizliği ----------
def _file(url):
    return images.images_root() / url.split("/media/images/")[1]


def test_failed_commit_keeps_old_image_and_removes_new(client, db_session, monkeypatch):
    club = _club_world(db_session)
    h = login(client, "m@x.edu")
    old = _upload(client, club.id, png_bytes(color="red"), h).json()["logo"]
    assert _file(old).exists()
    real_commit = db_session.commit

    def boom():
        db_session.commit = real_commit  # yalnızca ilk commit patlasın
        raise RuntimeError("commit patladı")

    before = set((images.images_root() / "clubs").iterdir())
    monkeypatch.setattr(db_session, "commit", boom)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as c2:
        c2.cookies.update(client.cookies)
        r = c2.post(
            f"/api/v1/clubs/{club.id}/logo",
            files={"file": ("x.png", png_bytes(color="blue"), "image/png")},
            headers=h,
        )
    assert r.status_code == 500
    assert _file(old).exists()  # eski görsel yerinde
    assert set((images.images_root() / "clubs").iterdir()) == before  # yeni dosya kalmadı
    assert db_session.get(Club, club.id).logo == old


def test_event_delete_removes_image_after_commit(client, db_session):
    club = _club_world(db_session)
    ev = mk_event(db_session, club)
    h = login(client, "m@x.edu")
    url = client.post(
        f"/api/v1/events/{ev.id}/image", files={"file": ("a.png", png_bytes(), "image/png")},
        headers=h,
    ).json()["image"]  # fmt: skip
    assert _file(url).exists()
    assert client.delete(f"/api/v1/events/{ev.id}", headers=h).status_code == 204
    assert not _file(url).exists()


def test_delete_rolled_back_keeps_file(db_session):
    club = _club_world(db_session)
    path = images.images_root() / "clubs" / "x.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes())
    url = "/media/images/clubs/x.png"
    db_session.execute(select(1))  # işlem başlasın (gerçek akışta önce bir sorgu vardır)
    images.schedule_delete(db_session, url)
    db_session.rollback()
    db_session.commit()
    assert path.exists()
    images.schedule_delete(db_session, url)
    db_session.commit()
    assert not path.exists()
    assert club.id


def test_reject_event_removes_image(client, db_session):
    club = _club_world(db_session)
    ev = mk_event(db_session, club, approved=False)
    ev.image = _saved(png_bytes(), "events")
    db_session.commit()
    mk_student(db_session, "adm@x.edu", "admin")
    h = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/reject", headers=h).status_code == 204
    assert not _file(ev.image).exists()


def _saved(data: bytes, sub: str) -> str:
    import uuid

    d = images.images_root() / sub
    d.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.png"
    (d / name).write_bytes(data)
    return f"/media/images/{sub}/{name}"


def test_club_delete_removes_logo_event_and_announcement_images(client, db_session):
    club = _club_world(db_session)
    club.logo = _saved(png_bytes(), "clubs")
    ev = mk_event(db_session, club)
    ev.image = _saved(png_bytes(), "events")
    db_session.add(
        Announcement(
            club_id=club.id, title="D", content="c", image=_saved(png_bytes(), "announcements")
        )
    )
    db_session.commit()
    urls = [club.logo, ev.image, db_session.scalar(select(Announcement.image))]
    mk_student(db_session, "adm@x.edu", "admin")
    h = login(client, "adm@x.edu")
    assert client.delete(f"/api/v1/clubs/{club.id}", headers=h).status_code == 204
    assert all(not _file(u).exists() for u in urls)


def test_announcement_delete_removes_image(client, db_session):
    club = _club_world(db_session)
    a = Announcement(
        club_id=club.id, title="D", content="c", image=_saved(png_bytes(), "announcements")
    )
    db_session.add(a)
    db_session.commit()
    h = login(client, "m@x.edu")
    assert client.delete(f"/api/v1/announcements/{a.id}", headers=h).status_code == 204
    assert not _file(a.image).exists()


def test_mpo_jpeg_is_accepted(client, db_session):
    club = _club_world(db_session)
    h = login(client, "m@x.edu")
    a, b = Image.new("RGB", (30, 30), "red"), Image.new("RGB", (30, 30), "green")
    buf = BytesIO()
    a.save(buf, format="MPO", save_all=True, append_images=[b])
    with Image.open(BytesIO(buf.getvalue())) as probe:
        assert probe.format == "MPO"
    r = client.post(
        f"/api/v1/clubs/{club.id}/logo", files={"file": ("a.jpg", buf.getvalue(), "image/jpeg")},
        headers=h,
    )  # fmt: skip
    assert r.status_code == 200 and r.json()["logo"].endswith(".jpg")


# ---------- PostgreSQL'de gerçek sütun sınırları ----------
@pytest.mark.postgres
def test_pg_long_values_are_422_not_500(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    assert (
        client.post("/api/v1/events", json=_ev_body(title="T" * 201), headers=h).status_code == 422
    )
    assert (
        client.post("/api/v1/events", json=_ev_body(title="T" * 200), headers=h).status_code == 201
    )
    r = client.post(
        "/api/v1/teams", json={"title": "x", "needed_roles": ["r" * 50] * 10}, headers=h
    )
    assert r.status_code == 422
    assert client.get("/api/v1/events?q=a%00b").status_code == 422
    assert client.get(f"/api/v1/events/{2**31}").status_code == 422


@pytest.mark.postgres
def test_pg_data_error_on_raw_overflow_maps_to_422(client, db_session):
    """Şema denetiminden kaçan değer DB'de DataError olursa 500 değil 422."""
    from app.modules.clubs import service as club_service

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    orig = club_service.update

    def bad(db, user, club_id, data):
        club_row = db.get(Club, club_id)
        club_row.category = "k" * 61  # String(60) taşar
        db.commit()

    club_service.update = bad
    try:
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app, raise_server_exceptions=False) as c2:
            c2.cookies.update(client.cookies)
            r = c2.patch(f"/api/v1/clubs/{club.id}", json={"name": "Yeni"}, headers=h)
        assert r.status_code == 422 and r.json()["code"] == "invalid_value"
    finally:
        club_service.update = orig


@pytest.mark.postgres
def test_pg_timezone_independent_clock(db_session):
    """Oturum saat dilimi ne olursa olsun kayıt zaman damgaları UTC yazılır."""
    from sqlalchemy import text

    from app.core.clock import utcnow

    u = mk_student(db_session, "s@x.edu")
    delta = abs((u.created_at - utcnow()).total_seconds())
    assert delta < 60, db_session.execute(text("show timezone")).scalar()
