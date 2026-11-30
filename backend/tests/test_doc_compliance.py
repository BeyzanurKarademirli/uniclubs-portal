"""Doküman uyum düzeltmeleri: bakım işi, salt okunur GET, profil, kontenjan, çekirdek ekip
başvuru durumu, sertifika logosu, sayfalama ve audit log toplu işlem koruması."""

from datetime import datetime, time, timedelta
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import delete, select, update

from app.core.config import get_settings
from app.jobs import run_maintenance
from app.modules.audit.models import AuditLog
from app.modules.auth.models import Student, User
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import CoreTeamApplication
from app.modules.events.models import Event, EventRegistration, EventWaitlist
from app.modules.events.service import now_tr
from app.modules.notifications.models import NotificationPreference
from tests.conftest import login, mk_club, mk_student


def mk_event(db, club, *, start: datetime, minutes: int = 60, cap: int = 5, approved=True):
    e = Event(
        club_id=club.id,
        title="Atölye",
        location="A1",
        event_date=start.date(),
        event_time=time(start.hour, start.minute),
        duration_minutes=minutes,
        max_participants=cap,
        is_approved=approved,
    )
    db.add(e)
    db.commit()
    return e


def student_id_of(db, user) -> int:
    return db.scalar(select(Student.id).where(Student.user_id == user.id))


# ---------- 1. Yoklama süresi dolunca sertifika (FR-21, §11.2) ----------
def test_expired_attendance_window_issues_certificates(db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ali = mk_student(db_session, "ali@x.edu", name="Ali")
    veli = mk_student(db_session, "veli@x.edu", name="Veli")
    ev = mk_event(db_session, club, start=now_tr() - timedelta(hours=3), minutes=60)
    for u, came in ((ali, True), (veli, False)):
        db_session.add(
            EventRegistration(
                event_id=ev.id, student_id=student_id_of(db_session, u), attended=came
            )
        )
    # yönetici yoklamayı açtı ama "kapat"a hiç basmadı; pencere 1 saat önce doldu
    ev.attendance_open_until = now_tr() - timedelta(hours=1)
    db_session.commit()

    out = run_maintenance(db_session)
    assert out["attendance_finalized"] == 1 and out["certificates"] == 1
    certs = db_session.scalars(select(Certificate)).all()
    assert [c.student_id for c in certs] == [student_id_of(db_session, ali)]
    db_session.refresh(ev)
    assert ev.attendance_open_until is None
    log = db_session.scalar(select(AuditLog).where(AuditLog.action == "attendance.auto_close"))
    assert log and log.actor_id is None and log.extra == {"certificates": 1}
    # idempotent: ikinci çalıştırma hiçbir şey üretmez
    again = run_maintenance(db_session)
    assert again["certificates"] == 0 and again["attendance_finalized"] == 0
    assert db_session.query(Certificate).count() == 1


def test_open_attendance_window_is_not_finalized(db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, start=now_tr() - timedelta(minutes=10))
    ev.attendance_open_until = now_tr() + timedelta(hours=1)
    db_session.commit()
    assert run_maintenance(db_session)["attendance_finalized"] == 0


def test_maintenance_updates_status_and_closes_waitlist(db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    s = mk_student(db_session, "s@x.edu")
    ev = mk_event(db_session, club, start=now_tr() - timedelta(minutes=10), minutes=120)
    assert ev.status == "upcoming"  # oluşturulurken saklanan değer (artık eski)
    db_session.add(EventWaitlist(event_id=ev.id, student_id=student_id_of(db_session, s)))
    db_session.commit()
    out = run_maintenance(db_session)
    assert out["status_updated"] == 1 and out["waitlists_closed"] == 1
    db_session.refresh(ev)
    assert ev.status == "ongoing"
    assert db_session.scalar(select(EventWaitlist.status)) == "left"


def test_maintenance_loop_runs_in_background(db_session, monkeypatch):
    import threading

    from app import jobs

    calls = threading.Event()
    monkeypatch.setattr(jobs, "run_maintenance", lambda db: calls.set())

    class _Factory:
        def __call__(self):
            return db_session

    loop = jobs.MaintenanceLoop(_Factory(), 0.01)  # type: ignore[arg-type]
    loop.start()
    try:
        assert calls.wait(2)
    finally:
        loop.stop()


# ---------- 2. GET istekleri hiçbir şey yazmaz (§4) ----------
def test_get_requests_do_not_write(client, db_session):
    from sqlalchemy import event as sa_event

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, start=now_tr() - timedelta(minutes=10), minutes=120)
    mk_student(db_session, "s@x.edu")
    writes: list[str] = []

    def spy(_conn, _cursor, statement, *_a):
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement)

    engine = db_session.get_bind()
    login(client, "s@x.edu")  # giriş yazar (login_attempts); ölçüm bundan sonra başlar
    sa_event.listen(engine, "before_cursor_execute", spy)
    try:
        listed = client.get("/api/v1/events", params={"status": "ongoing"}).json()
        one = client.get(f"/api/v1/events/{ev.id}").json()
        client.get("/api/v1/events/archive")
        client.get("/api/v1/stats/home")
        client.get("/api/v1/notifications/settings")
    finally:
        sa_event.remove(engine, "before_cursor_execute", spy)
    assert writes == []
    # durum yanıtta doğru hesaplanır, saklanan sütun ise (bakım işi çalışana kadar) değişmez
    assert listed["total"] == 1 and listed["items"][0]["status"] == "ongoing"
    assert one["status"] == "ongoing"
    db_session.refresh(ev)
    assert ev.status == "upcoming"
    assert db_session.query(NotificationPreference).count() == 0


def test_status_filters_use_time_not_stored_column(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    past = mk_event(db_session, club, start=now_tr() - timedelta(days=2))
    mk_event(db_session, club, start=now_tr() + timedelta(days=2))
    assert past.status == "upcoming"  # saklanan sütun eski; filtreler saatten hesaplar
    up = client.get("/api/v1/events", params={"status": "upcoming"}).json()
    arch = client.get("/api/v1/events/archive").json()
    assert up["total"] == 1 and arch["total"] == 1 and arch["items"][0]["id"] == past.id


def test_event_times_follow_date_changes(db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    start = now_tr().replace(second=0, microsecond=0) + timedelta(days=1)
    ev = mk_event(db_session, club, start=start, minutes=90)
    assert ev.starts_at == start and ev.ends_at == start + timedelta(minutes=90)
    ev.duration_minutes = 30
    db_session.commit()
    assert ev.ends_at == start + timedelta(minutes=30)


# ---------- 3. Profilde e-posta ve öğrenci numarası (M01, FR-02) ----------
def test_profile_email_and_student_number_update(client, db_session):
    mk_student(db_session, "a@x.edu")
    other = mk_student(db_session, "b@x.edu")
    db_session.get(Student, student_id_of(db_session, other)).student_id = "B-1"
    db_session.commit()
    h = login(client, "a@x.edu")
    r = client.patch(
        "/api/v1/users/me", json={"email": "Yeni@X.edu", "student_id": "A-1"}, headers=h
    )
    assert r.status_code == 200
    assert r.json()["email"] == "yeni@x.edu" and r.json()["student_id"] == "A-1"
    # oturum e-posta değişikliğinden etkilenmez (JWT sub = kullanıcı kimliği)
    assert client.get("/api/v1/users/me").json()["email"] == "yeni@x.edu"
    st = db_session.scalar(select(Student).where(Student.email == "yeni@x.edu"))
    assert st is not None and st.student_id == "A-1"
    # yeni e-postayla giriş yapılabilir, eskisiyle yapılamaz
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": "a@x.edu", "password": "Passw0rd!x"}
        ).status_code
        == 401
    )
    h = login(client, "yeni@x.edu")
    dup_mail = client.patch("/api/v1/users/me", json={"email": "b@x.edu"}, headers=h)
    assert dup_mail.status_code == 409 and dup_mail.json()["code"] == "duplicate_email"
    dup_no = client.patch("/api/v1/users/me", json={"student_id": "B-1"}, headers=h)
    assert dup_no.status_code == 409 and dup_no.json()["code"] == "duplicate_student_id"
    assert client.patch("/api/v1/users/me", json={"email": "bozuk"}, headers=h).status_code == 422


def test_profile_without_student_cannot_set_number(client, db_session, make_user):
    make_user("adm@x.edu", "admin")
    h = login(client, "adm@x.edu")
    r = client.patch("/api/v1/users/me", json={"student_id": "X"}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "no_student_profile"


# ---------- 4. Kontenjan kayıtlıların altına inemez (FR-17) ----------
def test_capacity_cannot_go_below_registered(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, start=now_tr() + timedelta(days=3), cap=5)
    for i in range(3):
        u = mk_student(db_session, f"s{i}@x.edu")
        db_session.add(EventRegistration(event_id=ev.id, student_id=student_id_of(db_session, u)))
    db_session.commit()
    h = login(client, "m@x.edu")
    r = client.patch(f"/api/v1/events/{ev.id}", json={"max_participants": 2}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "capacity_below_registered"
    db_session.refresh(ev)
    assert ev.max_participants == 5
    ok = client.patch(f"/api/v1/events/{ev.id}", json={"max_participants": 3}, headers=h)
    assert ok.status_code == 200 and ok.json()["max_participants"] == 3


def test_capacity_increase_after_start_does_not_promote(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, start=now_tr() - timedelta(minutes=5), cap=1, minutes=120)
    s = mk_student(db_session, "s@x.edu")
    db_session.add(EventWaitlist(event_id=ev.id, student_id=student_id_of(db_session, s)))
    db_session.commit()
    h = login(client, "m@x.edu")
    assert (
        client.patch(f"/api/v1/events/{ev.id}", json={"max_participants": 5}, headers=h).status_code
        == 200
    )
    assert db_session.query(EventRegistration).count() == 0


# ---------- 5. Öğrenci çekirdek ekip başvurularının durumunu görür (FR-11) ----------
def test_student_sees_own_core_team_applications(client, db_session, make_user):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "Robotik", mgr, is_core_team_recruiting=True)
    mk_student(db_session, "s@x.edu")
    mk_student(db_session, "t@x.edu")
    h = login(client, "s@x.edu")
    for dept in ("Design", "Project"):
        assert (
            client.post(
                f"/api/v1/clubs/{club.id}/core-team/apply", json={"department": dept}, headers=h
            ).status_code
            == 201
        )
    app_id = db_session.scalar(
        select(CoreTeamApplication.id).where(CoreTeamApplication.department == "Design")
    )
    mh = login(client, "m@x.edu")
    client.post(f"/api/v1/core-team/{app_id}/approve", headers=mh)
    login(client, "s@x.edu")
    page = client.get("/api/v1/students/me/core-team-applications").json()
    assert page["total"] == 2 and page["page"] == 1
    by_dept = {a["department"]: a for a in page["items"]}
    assert by_dept["Design"]["status"] == "approved"
    assert by_dept["Project"]["status"] == "pending"
    assert by_dept["Design"]["club_name"] == "Robotik"
    login(client, "t@x.edu")  # başkasının başvuruları görünmez
    assert client.get("/api/v1/students/me/core-team-applications").json()["total"] == 0
    make_user("adm@x.edu", "admin")
    login(client, "adm@x.edu")  # öğrenci profili olmayan hesap
    assert client.get("/api/v1/students/me/core-team-applications").status_code == 403


# ---------- 6. Sertifikada kulüp logosu (Ek A Q4) ----------
def _png() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (64, 64), "red").save(buf, format="PNG")
    return buf.getvalue()


def test_certificate_pdf_contains_club_logo(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    up = client.post(
        f"/api/v1/clubs/{club.id}/logo",
        files={"file": ("l.png", _png(), "image/png")},
        headers=h,
    )
    assert up.status_code == 200, up.text
    ev = mk_event(db_session, club, start=now_tr() - timedelta(days=1))
    s = mk_student(db_session, "s@x.edu", name="Ayşe")
    db_session.add(
        EventRegistration(event_id=ev.id, student_id=student_id_of(db_session, s), attended=True)
    )
    db_session.add(Certificate(event_id=ev.id, student_id=student_id_of(db_session, s), code="L1"))
    db_session.add(
        Certificate(event_id=ev.id, student_id=student_id_of(db_session, mgr), code="L0")
    )
    db_session.commit()
    login(client, "s@x.edu")
    with_logo = client.get("/api/v1/certificates/L1/pdf")
    assert with_logo.status_code == 200 and with_logo.content.startswith(b"%PDF")
    assert with_logo.content.count(b"/Subtype /Image") == 2  # logo + doğrulama QR'ı
    # logo dosyası yoksa sertifika yine üretilir (yalnızca QR)
    club.logo = "/media/images/clubs/yok.png"
    db_session.commit()
    login(client, "m@x.edu")
    no_logo = client.get("/api/v1/certificates/L0/pdf")
    assert no_logo.status_code == 200 and no_logo.content.count(b"/Subtype /Image") == 1


def test_logo_path_traversal_is_ignored(monkeypatch, tmp_path):
    from app.modules.certificates.service import _logo_reader

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    (tmp_path / "secret.png").write_bytes(_png())
    assert _logo_reader("/media/images/../secret.png") is None
    assert _logo_reader("https://evil.example/x.png") is None
    assert _logo_reader(None) is None


# ---------- 7. Sayfalama (§12) ----------
@pytest.mark.parametrize("size", [1, 2])
def test_member_list_is_paginated(client, db_session, size):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    for i in range(3):
        mk_student(db_session, f"s{i}@x.edu", name=f"S{i}")
        h = login(client, f"s{i}@x.edu")
        client.post(f"/api/v1/clubs/{club.id}/join", headers=h)
    login(client, "m@x.edu")
    names = []
    for page in (1, 2, 3):
        body = client.get(
            f"/api/v1/clubs/{club.id}/members", params={"page": page, "size": size}
        ).json()
        assert body["total"] == 3 and body["size"] == size
        names += [m["full_name"] for m in body["items"]]
    assert names[:3] == ["S0", "S1", "S2"]
    too_big = client.get(f"/api/v1/clubs/{club.id}/members", params={"size": 101})
    assert too_big.status_code == 422


def test_ratings_list_is_paginated(client, db_session):
    from app.modules.events.models import EventRating

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, start=now_tr() - timedelta(days=1))
    for i in range(3):
        u = mk_student(db_session, f"s{i}@x.edu")
        db_session.add(
            EventRating(event_id=ev.id, student_id=student_id_of(db_session, u), score=i + 3)
        )
    db_session.commit()
    body = client.get(f"/api/v1/events/{ev.id}/ratings", params={"size": 2}).json()
    assert body["total"] == 3 and body["count"] == 3 and len(body["items"]) == 2
    assert body["average"] == 4.0


# ---------- 8. Audit log toplu işlemlere de kapalı (§10, NFR-14) ----------
def test_audit_log_bulk_update_and_delete_blocked(db_session):
    db_session.add(AuditLog(action="x"))
    db_session.commit()
    with pytest.raises(ValueError):
        db_session.execute(update(AuditLog).values(action="y"))
    db_session.rollback()
    with pytest.raises(ValueError):
        db_session.execute(delete(AuditLog))
    db_session.rollback()
    with pytest.raises(ValueError):
        db_session.query(AuditLog).delete()
    db_session.rollback()
    assert db_session.scalar(select(AuditLog.action)) == "x"


def test_audit_retention_prune_still_allowed(db_session):
    from cli import prune_notifications

    old = AuditLog(action="eski")
    db_session.add_all([old, AuditLog(action="yeni")])
    db_session.commit()
    db_session.connection().execute(
        update(AuditLog.__table__)  # yalnızca test kurgusu: ORM dışı, tarihi geriye çeker
        .where(AuditLog.__table__.c.action == "eski")
        .values(created_at=datetime(2000, 1, 1))
    )
    db_session.commit()
    out = prune_notifications.run(db_session, include_all=True)
    assert out["audit_logs"] == 1
    assert [a for (a,) in db_session.execute(select(AuditLog.action))] == ["yeni"]
    # bayrak işlem sonrası kalmaz: normal toplu silme yine engellenir
    with pytest.raises(ValueError):
        db_session.execute(delete(AuditLog))
    db_session.rollback()


def test_user_delete_keeps_audit_rows(client, db_session, as_admin):
    s = mk_student(db_session, "s@x.edu")
    sid = student_id_of(db_session, s)
    assert client.delete(f"/api/v1/students/{sid}", headers=as_admin).status_code == 204
    db_session.expire_all()
    assert db_session.get(User, s.id).is_active is False  # N1: anonimleşir, kalıcı silinmez
    assert db_session.scalar(select(AuditLog.action).where(AuditLog.target_id == sid))


# ---------- 9. Uzun ad/başlık sertifikadan taşmaz ----------
@pytest.mark.parametrize(
    "text",
    [
        "Kısa Ad",
        "Muhammed Mustafa Abdurrahman Şükrü Çağlar İğdırlıoğlu Karamehmetoğulları Yıldırım",
        "A" * 180,  # boşluksuz tek kelime
        " ".join(["Siber Güvenlik ve Dijital Adli Bilişim Atölyesi"] * 5),
    ],
)
def test_certificate_text_always_fits(text):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    from app.modules.certificates.service import MAX_TEXT_W, _centered, _fonts

    _fonts()
    pdf = canvas.Canvas(BytesIO(), pagesize=landscape(A4))
    drawn: list[tuple[str, float]] = []
    pdf.drawCentredString = lambda x, y, s: drawn.append((s, pdf._fontsize))  # type: ignore
    _centered(pdf, text, "DejaVu-Bold", 30, 400, 300, MAX_TEXT_W, 16)
    assert 1 <= len(drawn) <= 2
    for line, size in drawn:
        assert pdf.stringWidth(line, "DejaVu-Bold", size) <= MAX_TEXT_W
        assert size >= 16
    if len(text) < 20:
        assert drawn == [(text, 30)]  # kısa metne dokunulmaz
