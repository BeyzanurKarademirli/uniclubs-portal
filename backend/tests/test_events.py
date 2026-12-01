from datetime import timedelta

from app.modules.events.service import now_tr
from tests.conftest import login, mk_club, mk_student


def ev(days=3, **kw):
    d = (now_tr() + timedelta(days=days)).date()
    return {"title": "Workshop", "event_date": d.isoformat(), "event_time": "14:00:00", **kw}


def setup(db):
    ma = mk_student(db, "ma@x.edu", "club_manager")
    mb = mk_student(db, "mb@x.edu", "club_manager")
    mk_student(db, "adm@x.edu", "admin")
    mk_student(db, "s@x.edu")
    return mk_club(db, "A", ma), mk_club(db, "B", mb)


def test_manager_creates_unapproved_in_own_club_hidden_from_public(client, db_session):
    a, _ = setup(db_session)
    h = login(client, "ma@x.edu")
    r = client.post("/api/v1/events", json=ev(club_id=999), headers=h)
    assert r.status_code == 201 and r.json()["club_id"] == a.id and r.json()["is_approved"] is False
    eid = r.json()["id"]
    assert client.get(f"/api/v1/events/{eid}").status_code == 200  # sahibi görür
    client.post("/api/v1/auth/logout", headers=h)
    assert client.get("/api/v1/events").json()["total"] == 0
    assert client.get(f"/api/v1/events/{eid}").status_code == 404


def test_only_admin_approves_then_public(client, db_session):
    setup(db_session)
    h = login(client, "ma@x.edu")
    eid = client.post("/api/v1/events", json=ev(), headers=h).json()["id"]
    assert client.post(f"/api/v1/events/{eid}/approve", headers=h).status_code == 403
    ah = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{eid}/approve", headers=ah).json()["is_approved"] is True
    client.post("/api/v1/auth/logout", headers=ah)
    assert client.get("/api/v1/events").json()["total"] == 1


def test_tc04_manager_cannot_delete_other_clubs_event(client, db_session):
    setup(db_session)
    ha = login(client, "ma@x.edu")
    eid = client.post("/api/v1/events", json=ev(), headers=ha).json()["id"]
    hb = login(client, "mb@x.edu")
    assert client.delete(f"/api/v1/events/{eid}", headers=hb).status_code == 403
    assert (
        client.patch(f"/api/v1/events/{eid}", json={"title": "Yeni ad"}, headers=hb).status_code
        == 403
    )
    ha = login(client, "ma@x.edu")
    assert client.delete(f"/api/v1/events/{eid}", headers=ha).status_code == 204


def test_student_cannot_create_403_visitor_401(client, db_session):
    setup(db_session)
    assert client.post("/api/v1/events", json=ev()).status_code == 401
    h = login(client, "s@x.edu")
    assert client.post("/api/v1/events", json=ev(), headers=h).status_code == 403


def test_admin_needs_club_id(client, db_session):
    a, _ = setup(db_session)
    h = login(client, "adm@x.edu")
    assert client.post("/api/v1/events", json=ev(), headers=h).status_code == 422
    r = client.post("/api/v1/events", json=ev(club_id=a.id), headers=h)
    assert r.status_code == 201 and r.json()["is_approved"] is True


def test_status_computed_and_archive_only_approved_past(client, db_session):
    a, _ = setup(db_session)
    h = login(client, "adm@x.edu")
    client.post("/api/v1/events", json=ev(days=-5, club_id=a.id, title="Eski"), headers=h)
    client.post("/api/v1/events", json=ev(days=5, club_id=a.id, title="Yeni"), headers=h)
    h2 = login(client, "ma@x.edu")
    client.post("/api/v1/events", json=ev(days=-6, title="Onaysız eski"), headers=h2)
    client.post("/api/v1/auth/logout", headers=h2)
    arch = client.get("/api/v1/events/archive").json()
    assert [e["title"] for e in arch["items"]] == ["Eski"]
    assert client.get("/api/v1/events?status=upcoming").json()["items"][0]["title"] == "Yeni"


def test_gallery_url_must_be_drive_and_http(client, db_session):
    setup(db_session)
    h = login(client, "ma@x.edu")
    assert (
        client.post(
            "/api/v1/events", json=ev(gallery_url="javascript:alert(1)"), headers=h
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/events", json=ev(gallery_url="https://evil.com/x"), headers=h
        ).status_code
        == 422
    )
    r = client.post(
        "/api/v1/events", json=ev(gallery_url="https://drive.google.com/drive/f/1"), headers=h
    )
    assert r.status_code == 201


def test_invalid_capacity_422(client, db_session):
    setup(db_session)
    h = login(client, "ma@x.edu")
    assert client.post("/api/v1/events", json=ev(max_participants=0), headers=h).status_code == 422


def test_compute_status_boundaries():
    from datetime import datetime, time

    from app.modules.events.models import Event
    from app.modules.events.service import compute_status

    e = Event(event_date=datetime(2030, 1, 1).date(), event_time=time(10, 0), duration_minutes=60)
    assert compute_status(e, datetime(2030, 1, 1, 9, 59)) == "upcoming"
    assert compute_status(e, datetime(2030, 1, 1, 10, 0)) == "ongoing"
    assert compute_status(e, datetime(2030, 1, 1, 11, 0)) == "past"


def test_manager_lists_own_pending_events_only_with_club_filter(client, db_session):
    a, b = setup(db_session)
    h = login(client, "ma@x.edu")
    client.post("/api/v1/events", json=ev(title="Bekleyen A"), headers=h)
    hb = login(client, "mb@x.edu")
    client.post("/api/v1/events", json=ev(title="Bekleyen B"), headers=hb)

    h = login(client, "ma@x.edu")
    assert client.get(f"/api/v1/events?club_id={a.id}", headers=h).json()["total"] == 0  # B4
    own = client.get(f"/api/v1/events?club_id={a.id}&include_pending=true", headers=h).json()
    assert [e["title"] for e in own["items"]] == ["Bekleyen A"]
    assert own["items"][0]["is_approved"] is False
    # Başka kulübün onaysız etkinliği ve filtresiz genel liste gizli kalır
    url_b = f"/api/v1/events?club_id={b.id}&include_pending=true"
    assert client.get(url_b, headers=h).json()["total"] == 0
    assert client.get("/api/v1/events?include_pending=true", headers=h).json()["total"] == 0
    client.post("/api/v1/auth/logout", headers=h)
    assert client.get(f"/api/v1/events?club_id={a.id}").json()["total"] == 0
