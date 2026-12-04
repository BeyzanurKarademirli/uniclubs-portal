from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import select
from starlette.requests import Request

from app.core.clock import now_tr
from app.jobs import run_maintenance
from app.modules.attendance import service as attendance
from app.modules.auth.models import User
from app.modules.badges import repository as badge_repo
from app.modules.badges.models import Badge, StudentBadge
from app.modules.events.models import EventRating, EventRegistration
from app.modules.teams.models import ProjectTeam, TeamJoinRequest
from tests.conftest import login, mk_club, mk_student, student_of
from tests.test_attendance_certs_ratings import mk_event, register, sid, world

BADGES_PATH = "/api/v1/students/me/badges"
CODES = ("first_step", "regular", "campus_star", "critic", "team_spirit")


def seed_catalog(db):
    db.add_all([Badge(code=code, name=code, icon=code) for code in CODES])
    db.commit()


def earned_codes(db):
    return set(db.scalars(select(Badge.code).join(StudentBadge)))


def closed_event(db, club, student_id, *, open_until=None):
    event = mk_event(db, club, start_delta_min=-240)
    event.attendance_open_until = open_until
    db.add(EventRegistration(event_id=event.id, student_id=student_id, attended=True))
    db.commit()
    return event


def test_attendance_awards_on_close_and_endpoint_is_private(client, db_session, make_user):
    db = db_session
    seed_catalog(db)
    event, users = world(db)
    ali = sid(db, users["ali"])
    register(db, event, users["ali"])
    assert client.get(BADGES_PATH).status_code == 401
    h = login(client, "m@x.edu")
    path = f"/api/v1/events/{event.id}/attendance"
    assert client.post(f"{path}/open", headers=h).status_code == 200
    token = client.get(f"{path}/token").json()["token"]
    h = login(client, "ali@x.edu")
    assert (
        client.post(
            f"/api/v1/events/{event.id}/check-in", json={"token": token}, headers=h
        ).status_code
        == 200
    )
    assert client.get(BADGES_PATH).json()["items"] == []
    assert client.post(f"{path}/close", headers=h).status_code == 403
    h = login(client, "m@x.edu")
    assert client.post(f"{path}/close", headers=h).status_code == 200
    awarded_at = db.scalar(select(StudentBadge.awarded_at))
    assert client.post(f"{path}/close", headers=h).status_code == 200
    assert client.patch(f"{path}/{ali}", json={"attended": False}, headers=h).status_code == 200
    login(client, "ali@x.edu")
    res = client.get(BADGES_PATH)
    assert res.status_code == 200
    assert res.headers["cache-control"] == "private, no-store"
    assert res.json() == {
        "items": [
            {
                "code": "first_step",
                "name": "first_step",
                "description": "",
                "icon": "first_step",
                "awarded_at": awarded_at.isoformat(),
            }
        ],
        "total": 1,
        "page": 1,
        "size": 20,
    }
    assert client.get(f"{BADGES_PATH}?page=2&size=1").json()["items"] == []
    assert client.get(f"{BADGES_PATH}?page=0").status_code == 422
    login(client, "veli@x.edu")
    assert client.get(f"{BADGES_PATH}?student_id={ali}").json()["total"] == 0
    make_user("admin-no-student@x.edu", "admin")
    login(client, "admin-no-student@x.edu")
    assert client.get(BADGES_PATH).json()["code"] == "no_student_profile"


def test_thresholds_on_manual_and_timed_closures(client, db_session):
    db = db_session
    seed_catalog(db)
    event, users = world(db)
    student_id = sid(db, users["ali"])
    for _ in range(4):
        closed_event(db, event.club, student_id)
    register(db, event, users["ali"])
    h = login(client, "m@x.edu")
    assert (
        client.patch(
            f"/api/v1/events/{event.id}/attendance/{student_id}",
            json={"attended": True},
            headers=h,
        ).status_code
        == 200
    )
    assert earned_codes(db) == {"first_step", "regular"}

    for _ in range(4):
        closed_event(db, event.club, student_id)
    now = now_tr()
    pending = closed_event(db, event.club, student_id, open_until=now + timedelta(minutes=1))
    future = closed_event(db, event.club, student_id, open_until=now + timedelta(minutes=2))
    assert run_maintenance(db, now)["attendance_finalized"] == 0
    assert earned_codes(db) == {"first_step", "regular"}
    out = run_maintenance(db, now + timedelta(seconds=61))
    assert (out["attendance_finalized"], out["errors"]) == (1, 0)
    assert pending.attendance_open_until is None and future.attendance_open_until is not None
    assert earned_codes(db) == {"first_step", "regular", "campus_star"}
    assert run_maintenance(db, now + timedelta(seconds=61))["attendance_finalized"] == 0


def test_critic_awarded_once_after_valid_rating(client, db_session, monkeypatch):
    db = db_session
    seed_catalog(db)
    event, users = world(db, start_delta_min=-240)
    h = login(client, "ali@x.edu")
    path = f"/api/v1/events/{event.id}/ratings"
    assert client.post(path, json={"score": 3}, headers=h).status_code == 403
    assert not earned_codes(db)
    student_id = sid(db, users["ali"])
    db.add(EventRegistration(event_id=event.id, student_id=student_id, attended=True))
    db.commit()
    assert client.post(path, json={"score": 3}, headers=h).status_code == 200
    awarded_at = db.scalar(select(StudentBadge.awarded_at))
    monkeypatch.setattr("app.modules.badges.service.utcnow", lambda: datetime(2030, 1, 1))
    assert client.post(path, json={"score": 5}, headers=h).status_code == 200
    assert db.scalars(select(StudentBadge.awarded_at)).all() == [awarded_at]
    assert earned_codes(db) == {"critic"}
    assert db.scalars(select(EventRating.score)).all() == [5]


def test_team_award_rolls_back_with_failed_approval(client, db_session, monkeypatch):
    db = db_session
    seed_catalog(db)
    owner = student_of(db, mk_student(db, "owner@x.edu"))
    accepted = student_of(db, mk_student(db, "accepted@x.edu"))
    rejected = student_of(db, mk_student(db, "rejected@x.edu"))
    team = ProjectTeam(title="Test", owner_id=owner.id)
    db.add(team)
    db.flush()
    positive = TeamJoinRequest(team_id=team.id, student_id=accepted.id)
    negative = TeamJoinRequest(team_id=team.id, student_id=rejected.id)
    db.add_all([positive, negative])
    db.commit()
    h = login(client, "owner@x.edu")
    assert client.post(f"/api/v1/teams/requests/{negative.id}/reject", headers=h).status_code == 200
    assert not earned_codes(db)

    def fail_notify(*args, **kwargs):
        raise RuntimeError("test transaction failure")

    path = f"/api/v1/teams/requests/{positive.id}/approve"
    with monkeypatch.context() as patch:
        patch.setattr("app.modules.teams.service.notify", fail_notify)
        assert client.post(path, headers=h).status_code == 500
    db.rollback()  # The test dependency shares a session, unlike production's request session.
    assert positive.status == "pending"
    assert not earned_codes(db)
    assert client.post(path, headers=h).status_code == 200
    assert client.post(path, headers=h).status_code == 409
    assert earned_codes(db) == {"team_spirit"}
    assert db.scalars(select(StudentBadge.student_id)).all() == [accepted.id]


@pytest.mark.postgres
def test_concurrent_closures_of_different_events_reach_threshold(concurrent_db, monkeypatch):
    with concurrent_db() as db:
        seed_catalog(db)
        manager = mk_student(db, "manager@x.edu", "club_manager")
        learner = student_of(db, mk_student(db, "student@x.edu"))
        club = mk_club(db, manager=manager)
        for _ in range(3):
            closed_event(db, club, learner.id)
        future = now_tr() + timedelta(minutes=5)
        event_ids = [closed_event(db, club, learner.id, open_until=future).id for _ in range(2)]
        manager_id = manager.id

    barrier = Barrier(2, timeout=10)
    counts = badge_repo.closed_attendance_counts

    def after_both_events_written(db, student_ids, now):
        barrier.wait()
        return counts(db, student_ids, now)

    monkeypatch.setattr(badge_repo, "closed_attendance_counts", after_both_events_written)

    def close(event_id):
        with concurrent_db() as db:
            assert db.get_bind().dialect.name == "postgresql"
            manager = db.get_one(User, manager_id)
            request = Request({"type": "http", "headers": []})
            return attendance.close_attendance(db, manager, event_id, request)

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert list(workers.map(close, event_ids)) == [1, 1]
    with concurrent_db() as db:
        assert earned_codes(db) == {"first_step", "regular"}
        assert len(db.scalars(select(StudentBadge)).all()) == 2
