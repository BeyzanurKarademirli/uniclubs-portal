from datetime import time, timedelta

from sqlalchemy import select

from app.core import mailer
from app.modules.auth.models import Student
from app.modules.events.models import Event, EventRegistration
from app.modules.events.service import now_tr
from app.modules.notifications import service as ns
from app.modules.notifications.models import Notification
from tests.conftest import login, mk_club, mk_student
from tests.test_registrations import mk_event, reg


def test_notify_inapp_and_email_after_commit(db_session):
    u = mk_student(db_session, "a@x.edu")
    ns.notify(db_session, u.id, "event_reminder", "Başlık", "Gövde", "/x")
    assert mailer.outbox == []  # commit'ten önce e-posta yok
    db_session.commit()
    assert [m["to"] for m in mailer.outbox] == ["a@x.edu"]
    assert db_session.query(Notification).count() == 1


def test_email_not_sent_on_rollback(db_session):
    u = mk_student(db_session, "a@x.edu")
    ns.notify(db_session, u.id, "event_reminder", "T")
    db_session.rollback()
    assert mailer.outbox == [] and db_session.query(Notification).count() == 0


def test_email_disabled_still_inapp(client, db_session):
    u = mk_student(db_session, "a@x.edu")
    h = login(client, "a@x.edu")
    assert (
        client.put(
            "/api/v1/notifications/settings", json={"email_enabled": False}, headers=h
        ).status_code
        == 200
    )
    ns.notify(db_session, u.id, "event_reminder", "T")
    db_session.commit()
    assert mailer.outbox == [] and db_session.query(Notification).count() == 1


def test_smtp_failure_does_not_break(db_session, monkeypatch):
    from app.core.config import get_settings

    cfg = get_settings()
    monkeypatch.setattr(cfg, "EMAIL_BACKEND", "memory")
    monkeypatch.setattr(mailer, "outbox", None)  # append → AttributeError: gönderim hatası
    u = mk_student(db_session, "a@x.edu")
    ns.notify(db_session, u.id, "event_reminder", "T")
    db_session.commit()  # hata yutulur (NFR-16)
    assert db_session.query(Notification).count() == 1


def test_dedupe_key_single(db_session):
    u = mk_student(db_session, "a@x.edu")
    assert ns.notify(db_session, u.id, "event_reminder", "T", dedupe_key="k")
    db_session.commit()
    assert ns.notify(db_session, u.id, "event_reminder", "T", dedupe_key="k") is None
    db_session.commit()
    assert db_session.query(Notification).count() == 1


def test_api_only_own_read_and_unread_count(client, db_session):
    a, b = mk_student(db_session, "a@x.edu"), mk_student(db_session, "b@x.edu")
    ns.notify(db_session, a.id, "event_reminder", "A1")
    ns.notify(db_session, a.id, "event_reminder", "A2")
    nb = ns.notify(db_session, b.id, "event_reminder", "B1")
    db_session.commit()
    h = login(client, "a@x.edu")
    out = client.get("/api/v1/notifications").json()
    assert (
        out["unread"] == 2
        and out["total"] == 2
        and {i["title"] for i in out["items"]} == {"A1", "A2"}
    )
    assert client.patch(f"/api/v1/notifications/{nb.id}/read", headers=h).status_code == 404
    nid = out["items"][0]["id"]
    assert client.patch(f"/api/v1/notifications/{nid}/read", headers=h).json()["is_read"] is True
    assert client.get("/api/v1/notifications").json()["unread"] == 1
    assert client.post("/api/v1/notifications/read-all", headers=h).status_code == 204
    assert client.get("/api/v1/notifications?unread_only=true").json()["total"] == 0


def test_notifications_require_login(client):
    assert client.get("/api/v1/notifications").status_code == 401


def test_waitlist_promotion_notifies_with_email(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, cap=1)
    for n in ("s0", "s1"):
        mk_student(db_session, f"{n}@x.edu")
    reg(client, "s0@x.edu", ev.id)
    h1 = login(client, "s1@x.edu")
    client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h1)
    h0 = login(client, "s0@x.edu")
    client.delete(f"/api/v1/events/{ev.id}/registrations/me", headers=h0)
    n = db_session.scalar(select(Notification).where(Notification.type == "waitlist_promoted"))
    assert n and n.title.startswith("Bekleme listesinden")
    assert [m["to"] for m in mailer.outbox] == ["s1@x.edu"]


def test_core_team_decision_and_event_approval_notify(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr, is_core_team_recruiting=True)
    mk_student(db_session, "s@x.edu")
    mk_student(db_session, "adm@x.edu", "admin")
    sh = login(client, "s@x.edu")
    aid = client.post(
        f"/api/v1/clubs/{club.id}/core-team/apply", json={"department": "Design"}, headers=sh
    ).json()["id"]
    mh = login(client, "m@x.edu")
    client.post(f"/api/v1/core-team/{aid}/approve", headers=mh)
    d = (now_tr() + timedelta(days=3)).date().isoformat()
    eid = client.post(
        "/api/v1/events",
        json={"title": "Etk", "event_date": d, "event_time": "10:00:00"},
        headers=mh,
    ).json()["id"]
    ah = login(client, "adm@x.edu")
    client.post(f"/api/v1/events/{eid}/approve", headers=ah)
    types = {n.type for n in db_session.query(Notification)}
    assert types == {"core_team_result", "event_approved"}


def test_reminders_once_even_if_run_twice(db_session):
    from cli import send_reminders

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    start = now_tr() + timedelta(hours=24)
    e = Event(
        club_id=club.id,
        title="Yarın",
        location="A",
        event_date=start.date(),
        event_time=time(start.hour, start.minute),
        max_participants=5,
        is_approved=True,
    )
    far = Event(
        club_id=club.id,
        title="Uzak",
        location="B",
        event_date=(start + timedelta(days=3)).date(),
        event_time=time(10, 0),
        max_participants=5,
        is_approved=True,
    )
    db_session.add_all([e, far])
    u = mk_student(db_session, "s@x.edu")
    db_session.commit()
    sid = db_session.scalar(select(Student.id).where(Student.user_id == u.id))
    db_session.add_all(
        [
            EventRegistration(event_id=e.id, student_id=sid),
            EventRegistration(event_id=far.id, student_id=sid),
        ]
    )
    db_session.commit()
    assert send_reminders.run(db_session) == 1
    assert send_reminders.run(db_session) == 0  # TC-19
    assert db_session.query(Notification).filter_by(type="event_reminder").count() == 1


def test_prune_notifications_after_90_days_read_or_unread(db_session):
    """ADR-015 / KVKK envanteri: okunma durumundan bağımsız 90 gün; tam eşik dahil."""
    from datetime import UTC, datetime

    from cli import prune_notifications

    u = mk_student(db_session, "s@x.edu")
    now = datetime.now(UTC).replace(tzinfo=None)
    day90 = timedelta(days=90)
    old = now - timedelta(days=100)
    db_session.add_all(
        [
            Notification(
                user_id=u.id,
                type="event_reminder",
                title="eski okunmuş",
                is_read=True,
                created_at=old,
            ),
            Notification(
                user_id=u.id,
                type="event_reminder",
                title="eski okunmamış",
                is_read=False,
                created_at=old,
            ),
            Notification(user_id=u.id, type="event_reminder", title="yeni okunmuş", is_read=True),
            Notification(
                user_id=u.id, type="event_reminder", title="tam 90 gün", created_at=now - day90
            ),
            Notification(
                user_id=u.id,
                type="event_reminder",
                title="89 gün",
                created_at=now - day90 + timedelta(days=1),
            ),
        ]
    )
    db_session.commit()
    assert prune_notifications.run(db_session, now=now)["notifications"] == 3
    assert {n.title for n in db_session.query(Notification)} == {"yeni okunmuş", "89 gün"}
    assert prune_notifications.run(db_session, now=now)["notifications"] == 0  # tekrar güvenli


def test_create_admin_cli(db_session):
    from cli import create_admin

    u = create_admin.run(db_session, "A@X.edu", "Passw0rd!x")
    assert u.role == "admin" and u.email == "a@x.edu"


def test_delete_account_anonymizes_and_certificate_stays_nameless(client, db_session):
    from app.modules.certificates.models import Certificate

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    # sertifika gerçekleşmiş etkinliğe aittir (R4-X-004: gelecek tarihli etkinliğinki geçersiz)
    ev = mk_event(db_session, club, days=-2)
    u = mk_student(db_session, "s@x.edu", name="Gerçek Ad")
    sid = db_session.scalar(select(Student.id).where(Student.user_id == u.id))
    c = Certificate(student_id=sid, event_id=ev.id)
    db_session.add(c)
    db_session.commit()
    h = login(client, "s@x.edu")
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    r = client.post("/api/v1/auth/login", json={"email": "s@x.edu", "password": "Passw0rd!x"})
    assert r.status_code == 401
    assert (
        client.get(f"/api/v1/certificates/verify/{c.code}").json()["full_name"]
        == "Silinmiş Kullanıcı"
    )
    assert db_session.get(Student, sid).email.endswith("@anon.invalid")


def test_delete_account_clears_rating_comment_keeps_score(client, db_session):
    """KVKK envanteri: serbest metin yorum hesapla birlikte silinir; puan analitik için kalır."""
    from app.modules.events.models import EventRating

    club = mk_club(db_session, "A", mk_student(db_session, "m@x.edu", "club_manager"))
    ev = mk_event(db_session, club)
    u = mk_student(db_session, "s@x.edu")
    other = mk_student(db_session, "o@x.edu")
    sid, oid = (
        db_session.scalar(select(Student.id).where(Student.user_id == x.id)) for x in (u, other)
    )
    db_session.add_all(
        [
            EventRating(event_id=ev.id, student_id=sid, score=4, comment="Benim numaram 123"),
            EventRating(event_id=ev.id, student_id=oid, score=5, comment="Güzeldi"),
        ]
    )
    db_session.commit()
    assert client.delete("/api/v1/users/me", headers=login(client, "s@x.edu")).status_code == 204
    db_session.expire_all()
    rows = {r.student_id: r for r in db_session.query(EventRating)}
    assert (rows[sid].score, rows[sid].comment) == (4, "")
    assert rows[oid].comment == "Güzeldi"


def test_manager_and_admin_cannot_self_delete(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    assert client.delete("/api/v1/users/me", headers=h).status_code == 409


def test_seed_loads_and_refuses_second_run(db_session):
    import pytest

    from cli import seed
    from tests.test_badges import seed_catalog

    seed_catalog(db_session)  # rozet kataloğu üretimde migration 0002 ile gelir
    out = seed.run(db_session)
    assert out["users"] == 8 and out["events"] == 3 and out["certificates"] == 4
    from app.modules.events.models import Event

    assert db_session.query(Event).count() == 3
    # M22: seed'deki katılım ve puanlar profilde rozet olarak da görünür
    from app.modules.auth.models import User
    from app.modules.badges.models import Badge, StudentBadge

    def codes(email):
        sid = db_session.query(User).filter_by(email=email).one().student.id
        rows = db_session.query(Badge.code).join(StudentBadge)
        return {c for (c,) in rows.filter(StudentBadge.student_id == sid)}

    assert codes("ogrenci1@demo.edu") == {"first_step", "critic"}
    assert codes("ogrenci4@demo.edu") == {"first_step"}
    assert codes("ogrenci5@demo.edu") == set()
    with pytest.raises(SystemExit):
        seed.run(db_session)
