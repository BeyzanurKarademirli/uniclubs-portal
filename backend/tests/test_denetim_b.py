"""Bağımsız denetim bulguları B1-B7: yeniden onay, yoklama erişimi, bekleme listesi koltuğu,
sıfırlama jetonları, hız sınırlayıcı bellek sınırı, .env.example kapsamı."""

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update

from app.core import mailer, ratelimit
from app.core.clock import now_tr, utcnow
from app.core.config import Settings
from app.jobs import run_maintenance
from app.modules.auth.models import PasswordResetToken, Student, User
from app.modules.certificates.models import Certificate
from app.modules.events.models import Event, EventRegistration, EventWaitlist
from app.modules.notifications.models import Notification
from tests.conftest import login, mk_club, mk_event, mk_student, student_of

EV = "/api/v1/events"


def types_for(db, user_id):
    return [n.type for n in db.scalars(select(Notification).where(Notification.user_id == user_id))]


def world(db, *, start_min=-30, minutes=120, approved=True):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    adm = mk_student(db, "adm@x.edu", "admin")
    ev = mk_event(db, club, start=now_tr() + timedelta(minutes=start_min), minutes=minutes,
                  approved=approved)  # fmt: skip
    ali = mk_student(db, "ali@x.edu", name="Ali")
    other = mk_student(db, "o@x.edu", name="Öteki")
    db.add(EventRegistration(event_id=ev.id, student_id=student_of(db, ali).id))
    db.commit()
    return mgr, club, adm, ev, ali, other


# ---------- B1 ----------
def test_b1_reject_event_with_certificate_or_attendance_is_409(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session, approved=False)
    db_session.add(
        Certificate(event_id=ev.id, student_id=student_of(db_session, ali).id, code="C1")
    )
    db_session.commit()
    h = login(client, "adm@x.edu")
    r = client.post(f"{EV}/{ev.id}/reject", json={"reason": "x"}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "has_certificates"
    assert db_session.get(Event, ev.id) is not None


def test_b1_reject_event_with_attended_registration_is_409(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session, approved=False)
    reg = db_session.scalar(select(EventRegistration))
    reg.attended = True
    db_session.commit()
    h = login(client, "adm@x.edu")
    assert client.post(f"{EV}/{ev.id}/reject", headers=h).status_code == 409
    assert db_session.get(Event, ev.id) is not None


def test_b1_reject_pending_event_with_plain_registrants_still_works(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session, start_min=60 * 24, approved=False)
    h = login(client, "adm@x.edu")
    assert client.post(f"{EV}/{ev.id}/reject", headers=h).status_code == 204
    assert types_for(db_session, ali.id) == ["event_cancelled"]


def test_b1_started_event_edit_does_not_drop_approval(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session)  # devam ediyor
    h = login(client, "m@x.edu")
    r = client.patch(f"{EV}/{ev.id}", json={"description": "yeni", "location": "B2"}, headers=h)
    assert r.status_code == 200 and r.json()["is_approved"] is True
    assert types_for(db_session, adm.id) == []  # admin'e onay isteği de gitmez


def test_b1_past_event_edit_keeps_approval_and_sends_no_event_updated(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session, start_min=-300, minutes=60)
    h = login(client, "m@x.edu")
    r = client.patch(f"{EV}/{ev.id}", json={"location": "B2"}, headers=h)
    assert r.status_code == 200 and r.json()["is_approved"] is True
    assert types_for(db_session, ali.id) == []  # B7: bitmiş etkinlik için bildirim yok


def test_b1_upcoming_event_with_certificate_keeps_approval(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session, start_min=60 * 24)
    db_session.add(
        Certificate(event_id=ev.id, student_id=student_of(db_session, ali).id, code="C1")
    )
    db_session.commit()
    h = login(client, "m@x.edu")
    r = client.patch(f"{EV}/{ev.id}", json={"description": "yeni"}, headers=h)
    assert r.status_code == 200 and r.json()["is_approved"] is True


def test_b1_upcoming_event_without_records_still_needs_reapproval(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session, start_min=60 * 24)
    h = login(client, "m@x.edu")
    r = client.patch(f"{EV}/{ev.id}", json={"description": "yeni"}, headers=h)
    assert r.status_code == 200 and r.json()["is_approved"] is False
    assert "event_review" in types_for(db_session, adm.id)


# ---------- B2 ----------
def test_b2_ongoing_event_edit_keeps_attendance_and_detail_working(client, db_session):
    mgr, club, adm, ev, ali, _ = world(db_session)
    h = login(client, "m@x.edu")
    assert client.patch(f"{EV}/{ev.id}", json={"description": "d", "location": "Z9"},
                        headers=h).status_code == 200  # fmt: skip
    assert client.post(f"{EV}/{ev.id}/attendance/open", headers=h).status_code == 200
    tok = client.get(f"{EV}/{ev.id}/attendance/token", headers=h)
    assert tok.status_code == 200
    sid = student_of(db_session, ali).id
    assert client.patch(f"{EV}/{ev.id}/attendance/{sid}", json={"attended": True},
                        headers=h).status_code == 200  # fmt: skip
    client.cookies.clear()
    ha = login(client, "ali@x.edu")
    assert client.get(f"{EV}/{ev.id}", headers=ha).status_code == 200
    r = client.post(f"{EV}/{ev.id}/check-in", json={"token": tok.json()["token"]}, headers=ha)
    assert r.status_code == 200
    client.cookies.clear()
    hm = login(client, "m@x.edu")
    assert client.post(f"{EV}/{ev.id}/attendance/close", headers=hm).status_code == 200


def test_b2_pending_event_with_registrants_still_runs_attendance(client, db_session):
    """Eski veri / bekleyen yeniden onay: etkinlik başlamış, onaysız, kayıtlısı var."""
    mgr, club, adm, ev, ali, other = world(db_session, approved=False)
    h = login(client, "m@x.edu")
    assert client.post(f"{EV}/{ev.id}/attendance/open", headers=h).status_code == 200
    tok = client.get(f"{EV}/{ev.id}/attendance/token", headers=h).json()["token"]
    client.cookies.clear()
    ha = login(client, "ali@x.edu")
    assert client.post(f"{EV}/{ev.id}/check-in", json={"token": tok}, headers=ha).status_code == 200


def test_b2_pending_event_without_participants_attendance_404(client, db_session):
    mgr, club, adm, ev, ali, other = world(db_session, approved=False)
    db_session.query(EventRegistration).delete()
    db_session.commit()
    h = login(client, "m@x.edu")
    assert client.post(f"{EV}/{ev.id}/attendance/open", headers=h).status_code == 404


def test_b2_pending_event_visible_to_registered_and_waiting_only(client, db_session):
    mgr, club, adm, ev, ali, other = world(db_session, start_min=60 * 24, approved=False)
    wait = mk_student(db_session, "w@x.edu", name="Bekleyen")
    db_session.add(EventWaitlist(event_id=ev.id, student_id=student_of(db_session, wait).id))
    db_session.commit()
    for email, code in (("ali@x.edu", 200), ("w@x.edu", 200), ("o@x.edu", 404)):
        client.cookies.clear()
        h = login(client, email)
        assert client.get(f"{EV}/{ev.id}", headers=h).status_code == code, email
    client.cookies.clear()
    assert client.get(f"{EV}/{ev.id}").status_code == 404  # anonim


def test_b2_pending_event_hidden_when_club_inactive(client, db_session):
    mgr, club, adm, ev, ali, other = world(db_session, start_min=60 * 24, approved=False)
    club.is_active = False
    db_session.commit()
    h = login(client, "ali@x.edu")
    assert client.get(f"{EV}/{ev.id}", headers=h).status_code == 404


def test_b2_description_change_notifies_registered(client, db_session):
    mgr, club, adm, ev, ali, other = world(db_session, start_min=60 * 24)
    h = login(client, "m@x.edu")
    client.patch(f"{EV}/{ev.id}", json={"description": "yeni açıklama"}, headers=h)
    assert types_for(db_session, ali.id) == ["event_updated"]
    n = db_session.scalar(select(Notification).where(Notification.user_id == ali.id))
    assert n.url == f"/events/{ev.id}"


# ---------- B3 ----------
def _waiters(db, n, cap=1):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    ev = mk_event(db, club, start=now_tr() + timedelta(days=2), cap=cap)
    base = utcnow()
    users = []
    for i in range(n):
        u = mk_student(db, f"w{i}@x.edu", name=f"W{i}")
        db.add(
            EventWaitlist(
                event_id=ev.id,
                student_id=student_of(db, u).id,
                joined_at=base + timedelta(seconds=i),
            )
        )
        users.append(u)
    db.commit()
    return ev, users


def _status(db, ev_id, user):
    w = db.scalar(
        select(EventWaitlist).where(
            EventWaitlist.event_id == ev_id, EventWaitlist.student_id == student_of(db, user).id
        )
    )
    db.refresh(w)
    return w.status


def test_b3_maintenance_fills_open_seat_in_fifo_order(db_session):
    ev, (w0, w1, w2) = _waiters(db_session, 3, cap=2)
    out = run_maintenance(db_session)
    assert out["waiting_promoted"] == 2 and out["errors"] == 0
    assert [_status(db_session, ev.id, u) for u in (w0, w1, w2)] == [
        "promoted",
        "promoted",
        "waiting",
    ]
    again = run_maintenance(db_session)
    assert again["waiting_promoted"] == 0  # idempotent


def test_b3_maintenance_ignores_started_full_and_closed_account_events(db_session):
    ev, (w0,) = _waiters(db_session, 1, cap=1)
    w0.is_active = False  # kapanmış hesap koltuk kapmaz
    db_session.commit()
    assert run_maintenance(db_session)["waiting_promoted"] == 0
    assert _status(db_session, ev.id, w0) != "promoted"  # bakım artığı temizler ("left")


def test_b3_maintenance_isolates_per_event_errors(db_session, monkeypatch):
    from app.modules.registrations import service as regsvc

    ev, (w0,) = _waiters(db_session, 1, cap=1)
    real = regsvc.promote_waiting

    def boom(db, e):
        raise RuntimeError("x")

    monkeypatch.setattr(regsvc, "promote_waiting", boom)
    assert regsvc.promote_open_seats(db_session) == 0  # hata yutulur, oturum kullanılabilir
    monkeypatch.setattr(regsvc, "promote_waiting", real)
    assert regsvc.promote_open_seats(db_session) == 1


@pytest.mark.concurrency
def test_b3_pg_skipped_waiter_is_promoted_by_maintenance_in_fifo_order(concurrent_db):
    import os

    from app.modules.registrations import service as reg

    if not os.environ.get("TEST_POSTGRES_URL"):
        pytest.skip("SKIP LOCKED yalnızca PostgreSQL'de anlamlı")
    setup = concurrent_db()
    ev, (w0, w1) = _waiters(setup, 2, cap=1)
    holder = mk_student(setup, "h@x.edu")
    hs = student_of(setup, holder).id
    setup.add(EventRegistration(event_id=ev.id, student_id=hs))
    setup.commit()
    ev_id, w0_id = ev.id, w0.id
    w0_sid, w1_sid = student_of(setup, w0).id, student_of(setup, w1).id
    setup.close()

    blocker = concurrent_db()  # ilk bekleyenin kullanıcı satırı alakasız yazıcıda kilitli
    blocker.execute(
        update(User).where(User.id == w0_id).values(token_version=User.token_version + 1)
    )
    c = concurrent_db()
    assert (
        reg.cancel(c, c.get(Student, hs), ev_id) == []
    )  # kilitli bekleyen atlandı, sıra bozulmadı
    c.close()
    chk = concurrent_db()
    assert reg.repo.registered_count(chk, ev_id) == 0  # koltuk geçici boş; w1 öne geçmedi
    chk.close()
    blocker.commit()
    blocker.close()

    m = concurrent_db()
    assert run_maintenance(m)["waiting_promoted"] == 1
    states = {
        sid: m.scalar(
            select(EventWaitlist.status).where(
                EventWaitlist.event_id == ev_id, EventWaitlist.student_id == sid
            )
        )
        for sid in (w0_sid, w1_sid)
    }
    m.close()
    assert states == {w0_sid: "promoted", w1_sid: "waiting"}


# ---------- B5 ----------
def _request_reset(client, email):
    client.post("/api/v1/auth/password-reset/request", json={"email": email})
    return mailer.outbox[-1]["body"].split("token=")[1].split()[0]


def test_b5_change_password_invalidates_pending_reset_tokens(client, db_session):
    mk_student(db_session, "s@x.edu")
    raw = _request_reset(client, "s@x.edu")
    h = login(client, "s@x.edu")
    r = client.post("/api/v1/users/me/password",
                    json={"current_password": "Passw0rd!x", "new_password": "Yeni1234!"},
                    headers=h)  # fmt: skip
    assert r.status_code in (200, 204), r.text
    client.cookies.clear()
    bad = client.post("/api/v1/auth/password-reset/confirm",
                      json={"token": raw, "new_password": "Baska1234!"})  # fmt: skip
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_reset_token"
    assert db_session.scalar(select(PasswordResetToken)).used_at is not None


def test_b5_email_change_invalidates_pending_reset_tokens(client, db_session):
    mk_student(db_session, "s@x.edu")
    raw = _request_reset(client, "s@x.edu")
    h = login(client, "s@x.edu")
    r = client.patch("/api/v1/users/me",
                     json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
                     headers=h)  # fmt: skip
    assert r.status_code == 200, r.text
    client.cookies.clear()
    bad = client.post("/api/v1/auth/password-reset/confirm",
                      json={"token": raw, "new_password": "Baska1234!"})  # fmt: skip
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_reset_token"


def test_b5_profile_change_without_email_keeps_reset_token(client, db_session):
    mk_student(db_session, "s@x.edu")
    raw = _request_reset(client, "s@x.edu")
    h = login(client, "s@x.edu")
    assert (
        client.patch("/api/v1/users/me", json={"department": "Yazılım"}, headers=h).status_code
        == 200
    )
    client.cookies.clear()
    ok = client.post("/api/v1/auth/password-reset/confirm",
                     json={"token": raw, "new_password": "Baska1234!"})  # fmt: skip
    assert ok.status_code == 200


# ---------- B6 ----------
def test_b6_ratelimit_hard_cap_and_single_sweep_per_window(monkeypatch):
    ratelimit.reset()
    monkeypatch.setattr(ratelimit, "MAX_KEYS", 50)
    for i in range(400):
        assert ratelimit.hit("b", f"ip{i}", 5, now=1000.0 + i * 0.001)
        assert len(ratelimit._hits) <= 50
    # son isteğin kovası (en yeni) atılmaz
    assert ("b", "ip399") in ratelimit._hits
    ratelimit.reset()


def test_b6_stale_buckets_are_swept_at_most_once_per_window():
    ratelimit.reset()
    for i in range(5):
        ratelimit.hit("b", f"old{i}", 5, now=100.0)
    ratelimit.hit("b", "x", 5, now=200.0)  # pencere doldu: tarama yapılır
    assert not any(k[1].startswith("old") for k in ratelimit._hits)
    ratelimit.hit("b", "stale", 5, now=201.0)
    ratelimit.hit(
        "b", "y", 5, now=262.0
    )  # "stale" bayat ama bu pencerede tarama sınırı: 262-200>=60 -> tarar
    assert ("b", "stale") not in ratelimit._hits
    ratelimit.hit("b", "stale2", 5, now=263.0)
    ratelimit.hit("b", "z", 5, now=264.0)  # 264-262 < 60: tarama YOK, bayat kova sürer
    assert ("b", "stale2") in ratelimit._hits
    ratelimit.reset()


# ---------- B7 ----------
def test_b7_env_example_lists_every_setting():
    text = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
    keys = {line.lstrip("# ").split("=", 1)[0].strip() for line in text.splitlines() if "=" in line}
    missing = [name for name in Settings.model_fields if name not in keys]
    assert not missing, f".env.example'da eksik ayarlar: {missing}"


def test_b7_announcement_edit_by_inactive_club_manager_uses_common_code(client, db_session):
    from app.modules.announcements.models import Announcement

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    a = Announcement(club_id=club.id, title="T", content="C", announcement_type="club",
                     is_published=True, published_at=utcnow())  # fmt: skip
    db_session.add(a)
    club.is_active = False
    db_session.commit()
    h = login(client, "m@x.edu")
    r = client.patch(f"/api/v1/announcements/{a.id}", json={"title": "Yeni başlık"}, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "club_inactive"


def test_b7_event_updated_dedupe_is_content_based(client, db_session):
    mgr, club, adm, ev, ali, other = world(db_session, start_min=60 * 24)
    h = login(client, "m@x.edu")
    for loc in ("B1", "B2", "B3"):  # üç FARKLI düzenleme: üç bildirim
        client.patch(f"{EV}/{ev.id}", json={"location": loc}, headers=h)
    assert types_for(db_session, ali.id).count("event_updated") == 3
    # aynı değerle tekrar PATCH: değişiklik yok, bildirim yok
    client.patch(f"{EV}/{ev.id}", json={"location": "B3"}, headers=h)
    assert types_for(db_session, ali.id).count("event_updated") == 3
