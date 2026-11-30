from datetime import timedelta

from sqlalchemy import select

from app.modules.audit.models import AuditLog
from app.modules.auth.models import Student, User
from app.modules.events.models import EventRegistration
from app.modules.events.service import now_tr
from app.modules.notifications.models import Notification
from tests.conftest import login, mk_club, mk_student
from tests.test_registrations import mk_event

ADMIN_URLS = [
    ("get", "/api/v1/admin/stats"),
    ("get", "/api/v1/admin/pending"),
    ("get", "/api/v1/admin/audit-log"),
    ("get", "/api/v1/students"),
    ("get", "/api/v1/students/1"),
    ("post", "/api/v1/students"),
    ("patch", "/api/v1/students/1"),
    ("delete", "/api/v1/students/1"),
    ("post", "/api/v1/events/1/reject"),
]


def world(db):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    mk_student(db, "adm@x.edu", "admin")
    mk_student(db, "s@x.edu", name="Ali Veli")
    return mk_club(db, "A", mgr)


def test_all_admin_endpoints_deny_visitor_student_manager(client, db_session):
    world(db_session)
    for who in (None, "s@x.edu", "m@x.edu"):
        client.cookies.clear()
        h = login(client, who) if who else {}
        for method, url in ADMIN_URLS:
            r = getattr(client, method)(url, headers=h)
            assert r.status_code == (401 if who is None else 403), (who, method, url)


def test_stats_match_database(client, db_session):
    club = world(db_session)
    ev = mk_event(db_session, club)
    st = db_session.scalar(select(Student.id).where(Student.email == "s@x.edu"))
    db_session.add(EventRegistration(event_id=ev.id, student_id=st, attended=True))
    mk_club(db_session, "Onaysız").is_approved = False
    db_session.commit()
    login(client, "adm@x.edu")
    out = client.get("/api/v1/admin/stats").json()
    assert out["users"] == {"total": 3, "students": 1, "club_managers": 1, "admins": 1}
    assert (
        out["clubs"]["total"] == 2
        and out["clubs"]["pending"]
        == 0 + db_session.query(type(club)).filter_by(is_approved=False).count()
    )
    assert out["registrations"] == 1 and out["attendances"] == 1
    assert out["recent_registrations"][0] == {
        "student": "Ali Veli",
        "event": "E",
        "registered_at": out["recent_registrations"][0]["registered_at"],
    }


def test_pending_lists_unapproved(client, db_session):
    club = world(db_session)
    mk_event(db_session, club, approved=False)
    mk_event(db_session, club)
    login(client, "adm@x.edu")
    out = client.get("/api/v1/admin/pending").json()
    assert len(out["events"]) == 1 and out["clubs"] == []


def test_reject_event_notifies_audits_and_deletes(client, db_session):
    club = world(db_session)
    ev = mk_event(db_session, club, approved=False)
    ah = login(client, "adm@x.edu")
    assert (
        client.post(
            f"/api/v1/events/{ev.id}/reject", json={"reason": "Tarih uygun değil"}, headers=ah
        ).status_code
        == 204
    )
    assert db_session.query(AuditLog).filter_by(action="event.reject").count() == 1
    n = db_session.scalar(select(Notification).where(Notification.type == "event_rejected"))
    assert n and n.body == "Tarih uygun değil"
    assert client.get(f"/api/v1/events/{ev.id}").status_code == 404


def test_cannot_reject_approved_event(client, db_session):
    club = world(db_session)
    ev = mk_event(db_session, club)
    ah = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/reject", headers=ah).status_code == 409


def test_student_crud(client, db_session):
    world(db_session)
    h = login(client, "adm@x.edu")
    body = {
        "email": "New@x.edu",
        "password": "Passw0rd!x",
        "full_name": "Yeni Öğrenci",
        "student_id": "240500001",
    }
    r = client.post("/api/v1/students", json=body, headers=h)
    assert r.status_code == 201 and r.json()["email"] == "new@x.edu"
    sid = r.json()["id"]
    assert client.post("/api/v1/students", json=body, headers=h).status_code == 409
    assert client.get("/api/v1/students?q=yeni").json()["total"] == 1
    assert client.get("/api/v1/students?q=240500").json()["total"] == 1
    r = client.patch(f"/api/v1/students/{sid}", json={"department": "Yazılım"}, headers=h)
    assert r.json()["department"] == "Yazılım"
    assert client.delete(f"/api/v1/students/{sid}", headers=h).status_code == 204
    assert client.get(f"/api/v1/students/{sid}", headers=h).status_code == 404
    actions = [a.action for a in db_session.query(AuditLog).order_by(AuditLog.id)]
    assert actions == ["student.create", "student.update", "student.delete"]
    assert db_session.query(User).filter_by(email="new@x.edu").count() == 0  # anonimleşti


def test_delete_student_releases_upcoming_registrations(client, db_session):
    """Admin silmesi öz-silmeyle aynı yol (N1): gelecek kayıt iptal edilir, satır anonim kalır."""
    club = world(db_session)
    ev = mk_event(db_session, club)
    st = db_session.scalar(select(Student).where(Student.email == "s@x.edu"))
    db_session.add(EventRegistration(event_id=ev.id, student_id=st.id))
    db_session.commit()
    h = login(client, "adm@x.edu")
    assert client.delete(f"/api/v1/students/{st.id}", headers=h).status_code == 204
    db_session.expire_all()
    assert [r.status for r in db_session.query(EventRegistration)] == ["cancelled"]


def test_cannot_delete_manager_via_student_endpoint(client, db_session):
    world(db_session)
    mid = db_session.scalar(select(Student.id).where(Student.email == "m@x.edu"))
    h = login(client, "adm@x.edu")
    assert client.delete(f"/api/v1/students/{mid}", headers=h).status_code == 409


def test_audit_log_filters_and_pagination(client, db_session):
    world(db_session)
    h = login(client, "adm@x.edu")
    adm = db_session.scalar(select(User.id).where(User.email == "adm@x.edu"))
    for i in range(3):
        client.post(
            "/api/v1/students",
            json={"email": f"n{i}@x.edu", "password": "Passw0rd!x", "full_name": "Ad Soyad"},
            headers=h,
        )
    client.delete("/api/v1/students/999", headers=h)
    out = client.get(f"/api/v1/admin/audit-log?actor_id={adm}&action=student.create&size=2").json()
    assert (
        out["total"] == 3
        and len(out["items"]) == 2
        and out["items"][0]["actor_email"] == "adm@x.edu"
    )
    future = (now_tr() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    assert client.get(f"/api/v1/admin/audit-log?date_from={future}").json()["total"] == 0
    assert client.get("/api/v1/admin/audit-log?target_type=student").json()["total"] == 3
