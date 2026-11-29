import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.modules.auth.models import Student
from app.modules.events.models import Event, EventRegistration, EventWaitlist
from app.modules.events.service import now_tr
from app.modules.registrations import service
from tests.conftest import login, mk_club, mk_student


def mk_event(db, club, cap=2, days=3, loc="A101", hours=14, minutes=120, approved=True):
    d = (now_tr() + timedelta(days=days)).date()
    from datetime import time

    e = Event(
        club_id=club.id,
        title="E",
        location=loc,
        event_date=d,
        event_time=time(hours, 0),
        duration_minutes=minutes,
        max_participants=cap,
        is_approved=approved,
    )
    db.add(e)
    db.commit()
    return e


def world(db, n=4, cap=2):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    ev = mk_event(db, club, cap)
    for i in range(n):
        mk_student(db, f"s{i}@x.edu", name=f"S{i}")
    return club, ev


def reg(client, email, eid):
    h = login(client, email)
    return client.post(f"/api/v1/events/{eid}/registrations", headers=h), h


def test_register_and_duplicate_tc05(client, db_session):
    _, ev = world(db_session)
    assert reg(client, "s0@x.edu", ev.id)[0].status_code == 201
    r, _ = reg(client, "s0@x.edu", ev.id)
    assert r.status_code == 409 and r.json()["code"] == "already_registered"


def test_full_event_goes_to_waitlist_tc06(client, db_session):
    """TC-06: dolu etkinliğe kayıt → bekleme listesine girer, sıra 1 (§11.3/1)."""
    _, ev = world(db_session)
    reg(client, "s0@x.edu", ev.id)
    reg(client, "s1@x.edu", ev.id)
    r, h = reg(client, "s2@x.edu", ev.id)
    assert r.status_code == 202
    assert r.json() == {"event_id": ev.id, "status": "waiting", "attended": False, "position": 1}
    r3, _ = reg(client, "s3@x.edu", ev.id)
    assert r3.status_code == 202 and r3.json()["position"] == 2
    h = login(client, "s2@x.edu")
    again = client.post(f"/api/v1/events/{ev.id}/registrations", headers=h)
    assert again.status_code == 409 and again.json()["code"] == "already_waiting"
    w = client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h)
    assert w.status_code == 409 and w.json()["code"] == "already_waiting"
    assert client.get(f"/api/v1/events/{ev.id}/waitlist/me", headers=h).json()["position"] == 1
    n = db_session.query(EventRegistration).filter_by(event_id=ev.id, status="registered").count()
    assert n == 2  # kontenjan aşılmadı


def test_explicit_waitlist_endpoint_still_works(client, db_session):
    _, ev = world(db_session, cap=1)
    reg(client, "s0@x.edu", ev.id)
    h = login(client, "s1@x.edu")
    w = client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h)
    assert w.status_code == 201 and w.json()["position"] == 1


def test_waitlist_not_allowed_when_space(client, db_session):
    _, ev = world(db_session)
    h = login(client, "s0@x.edu")
    r = client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "event_not_full"


def test_cancel_promotes_first_in_line_tc07(client, db_session):
    _, ev = world(db_session)
    reg(client, "s0@x.edu", ev.id)
    reg(client, "s1@x.edu", ev.id)
    for who in ("s2@x.edu", "s3@x.edu"):
        h = login(client, who)
        client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h)
    h1 = login(client, "s1@x.edu")
    assert client.delete(f"/api/v1/events/{ev.id}/registrations/me", headers=h1).status_code == 204
    n = db_session.scalar(
        select(Student.full_name)
        .join(EventRegistration, EventRegistration.student_id == Student.id)
        .where(EventRegistration.event_id == ev.id, EventRegistration.status == "registered")
        .order_by(Student.full_name.desc())
        .limit(1)
    )
    assert n == "S2"  # sıradaki (S2) yükseldi, kontenjan 2'de kaldı
    h3 = login(client, "s3@x.edu")
    assert client.get(f"/api/v1/events/{ev.id}/waitlist/me", headers=h3).json()["position"] == 1


def test_cancel_after_start_blocked_and_waitlist_closed(client, db_session):
    _, ev = world(db_session)
    _, h = reg(client, "s0@x.edu", ev.id)
    ev.event_date = (now_tr() - timedelta(days=1)).date()
    db_session.commit()
    r = client.delete(f"/api/v1/events/{ev.id}/registrations/me", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "event_started"


def test_unapproved_event_registration_404(client, db_session):
    club, _ = world(db_session)
    ev = mk_event(db_session, club, approved=False)
    assert reg(client, "s0@x.edu", ev.id)[0].status_code == 404


def test_visitor_401_and_my_registrations(client, db_session):
    _, ev = world(db_session)
    assert client.post(f"/api/v1/events/{ev.id}/registrations").status_code == 401
    _, h = reg(client, "s0@x.edu", ev.id)
    page = client.get("/api/v1/students/me/registrations").json()
    assert page["total"] == 1 and page["items"][0]["event_id"] == ev.id
    assert page["items"][0]["event_status"] == "upcoming"


def test_attendee_list_only_own_club_manager(client, db_session):
    _, ev = world(db_session)
    reg(client, "s0@x.edu", ev.id)
    mk_student(db_session, "o@x.edu", "club_manager")
    login(client, "o@x.edu")
    assert client.get(f"/api/v1/events/{ev.id}/registrations").status_code == 403
    login(client, "s0@x.edu")
    assert client.get(f"/api/v1/events/{ev.id}/registrations").status_code == 403
    login(client, "m@x.edu")
    page = client.get(f"/api/v1/events/{ev.id}/registrations").json()
    assert page["items"][0]["full_name"] == "S0" and page["total"] == 1


def test_capacity_increase_promotes_waiting(client, db_session):
    _, ev = world(db_session, cap=1)
    reg(client, "s0@x.edu", ev.id)
    h = login(client, "s1@x.edu")
    client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h)
    mh = login(client, "m@x.edu")
    client.patch(f"/api/v1/events/{ev.id}", json={"max_participants": 2}, headers=mh)
    count = (
        db_session.query(EventRegistration).filter_by(event_id=ev.id, status="registered").count()
    )
    assert count == 2


def test_left_waitlist_row_can_rejoin(client, db_session):
    _, ev = world(db_session, cap=1)
    reg(client, "s0@x.edu", ev.id)
    h = login(client, "s1@x.edu")
    client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h)
    assert client.delete(f"/api/v1/events/{ev.id}/waitlist/me", headers=h).status_code == 204
    assert client.post(f"/api/v1/events/{ev.id}/waitlist", headers=h).status_code == 201


# ---- M28 çakışma uyarısı (TC-17, TC-18) ----
def _post(client, h, **kw):
    d = (now_tr() + timedelta(days=3)).date().isoformat()
    body = {"title": "Yeni", "event_date": d, "event_time": "15:00:00", "location": "a101", **kw}
    return client.post("/api/v1/events", json=body, headers=h)


def test_tc17_overlap_warns_then_confirm_saves(client, db_session):
    club, _ = world(db_session)  # 14:00-16:00 A101 onaylı
    h = login(client, "m@x.edu")
    r = _post(client, h, location="  A101 ")
    assert r.status_code == 409 and r.json()["code"] == "event_conflict"
    assert _post(client, h, location="A101", confirm_conflict=True).status_code == 201


def test_tc18_adjacent_is_not_conflict(client, db_session):
    world(db_session)
    h = login(client, "m@x.edu")
    assert _post(client, h, event_time="16:00:00").status_code == 201


def test_different_location_no_conflict(client, db_session):
    world(db_session)
    h = login(client, "m@x.edu")
    assert _post(client, h, location="B202").status_code == 201


# ---- Eşzamanlılık (NFR-12, TC-08): CI'da PostgreSQL'de de koşar ----
def _run(threads):
    [t.start() for t in threads]
    [t.join() for t in threads]


@pytest.mark.concurrency
def test_concurrent_register_never_exceeds_capacity(concurrent_db):
    S = concurrent_db
    with S() as db:
        club, ev = world(db, n=10, cap=3)
        ev_id = ev.id
        ids = [s.id for s in db.scalars(select(Student).where(Student.email.like("s%")))]
    results = []

    def work(sid):
        with S() as db:
            try:
                results.append(service.register(db, db.get(Student, sid), ev_id))
            except Exception as e:  # noqa: BLE001
                results.append(getattr(e, "code", repr(e)))

    _run([threading.Thread(target=work, args=(i,)) for i in ids])
    with S() as db:
        n = db.query(EventRegistration).filter_by(event_id=ev_id, status="registered").count()
        w = db.query(EventWaitlist).filter_by(event_id=ev_id, status="waiting").count()
    statuses = [getattr(r, "status", r) for r in results]
    assert n == 3 and statuses.count("registered") == 3 and statuses.count("waiting") == 7
    assert w == 7
    # bekleme sıraları benzersiz ve kesintisiz (1..7)
    assert sorted(r.position for r in results if r.status == "waiting") == list(range(1, 8))


@pytest.mark.concurrency
def test_tc08_concurrent_cancels_keep_capacity_and_order(concurrent_db):
    S = concurrent_db
    with S() as db:
        club, ev = world(db, n=6, cap=2)
        ev_id = ev.id
        sts = list(db.scalars(select(Student).where(Student.email.like("s%")).order_by(Student.id)))
        for s in sts[:2]:
            service.register(db, s, ev_id)
        for s in sts[2:]:
            service.join_waitlist(db, s, ev_id)
        first_two = [s.id for s in sts[:2]]
    errors = []

    def work(sid):
        with S() as db:
            try:
                service.cancel(db, db.get(Student, sid), ev_id)
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))

    _run([threading.Thread(target=work, args=(i,)) for i in first_two])
    assert not errors
    with S() as db:
        regs = db.query(EventRegistration).filter_by(event_id=ev_id, status="registered").count()
        waiting = db.scalars(
            select(EventWaitlist)
            .where(EventWaitlist.event_id == ev_id, EventWaitlist.status == "waiting")
            .order_by(EventWaitlist.joined_at, EventWaitlist.id)
        ).all()
        promoted = db.query(EventWaitlist).filter_by(event_id=ev_id, status="promoted").count()
    assert regs == 2 and promoted == 2 and len(waiting) == 2
