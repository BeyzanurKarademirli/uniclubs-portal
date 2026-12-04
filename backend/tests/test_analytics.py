from datetime import datetime, time, timedelta
from time import perf_counter

import pytest
from sqlalchemy import insert, select

from app.modules.analytics import service
from app.modules.events.models import Event, EventRating, EventRegistration, EventWaitlist
from tests.conftest import login, mk_club, mk_event, mk_student
from tests.test_query_counts import count_queries

NOW = datetime(2026, 2, 2, 13)


def _path(club_id):
    return f"/api/v1/clubs/{club_id}/analytics"


def _counts(report):
    return {
        key: report[key]
        for key in (
            "event_count",
            "registered_count",
            "attended_count",
            "completed_registered_count",
            "no_show_count",
            "no_show_rate",
        )
    }


@pytest.fixture
def dataset(db_session, monkeypatch):
    monkeypatch.setattr(service, "now_tr", lambda: NOW)
    manager = mk_student(db_session, "analytics-manager@x.edu", "club_manager")
    club = mk_club(db_session, "Analitik", manager=manager)
    other = mk_club(db_session, "Diğer")
    students = [mk_student(db_session, f"analytics-s{i}@x.edu").student.id for i in range(4)]
    january = mk_event(db_session, club, start=datetime(2026, 1, 31, 23, 30))
    boundary = mk_event(db_session, club, start=NOW - timedelta(hours=1), minutes=60)
    ongoing = mk_event(db_session, club, start=NOW - timedelta(minutes=30), minutes=60)
    future = mk_event(db_session, club, start=NOW + timedelta(days=3))
    draft = mk_event(db_session, club, start=january.starts_at, approved=False)
    outside = mk_event(db_session, other, start=january.starts_at)
    empty = mk_event(db_session, club, start=NOW + timedelta(days=35))
    registered = [
        (january, 0, True, "registered"),
        (january, 1, False, "registered"),
        (january, 2, False, "cancelled"),
        (boundary, 0, True, "registered"),
        (boundary, 1, False, "registered"),
        (ongoing, 0, True, "registered"),
        (ongoing, 1, False, "registered"),
        (future, 0, False, "registered"),
        (draft, 0, True, "registered"),
        (outside, 0, True, "registered"),
    ]
    db_session.add_all(
        [
            EventRegistration(
                event_id=e.id, student_id=students[i], attended=attended, status=status
            )
            for e, i, attended, status in registered
        ]
    )
    db_session.add_all(
        [
            EventRating(event_id=e.id, student_id=students[i], score=score, comment="Özel yorum")
            for e, i, score in [(january, 0, 2), (boundary, 0, 5), (draft, 0, 4), (outside, 0, 1)]
        ]
    )
    db_session.add_all(
        [
            EventWaitlist(event_id=e.id, student_id=students[i], status=status)
            for e, i, status in [
                (january, 0, "promoted"),
                (january, 2, "left"),
                (ongoing, 2, "waiting"),
                (future, 3, "waiting"),
                (draft, 2, "waiting"),
                (outside, 3, "waiting"),
            ]
        ]
    )
    db_session.commit()
    return manager, club, empty


def test_tc21_report_matches_hand_counted_fixture(client, dataset):
    manager, club, _ = dataset
    login(client, manager.email)
    response = client.get(_path(club.id))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    report = response.json()
    assert report["club_id"] == club.id
    assert report["date_from"] is None and report["date_to"] is None
    assert _counts(report) == {
        "event_count": 5,
        "registered_count": 7,
        "attended_count": 3,
        "completed_registered_count": 4,
        "no_show_count": 2,
        "no_show_rate": 0.5,
    }
    assert report["rating_count"] == 2
    assert report["average_rating"] == 3.5
    assert report["rating_distribution"] == [
        {"score": 1, "count": 0},
        {"score": 2, "count": 1},
        {"score": 3, "count": 0},
        {"score": 4, "count": 0},
        {"score": 5, "count": 1},
    ]
    assert report["waitlist"] == {
        "waiting_count": 2,
        "promoted_count": 1,
        "left_count": 1,
        "promotion_rate": 0.25,
    }
    assert report["monthly_trend"] == [
        {
            "month": "2026-01",
            "event_count": 1,
            "registered_count": 2,
            "attended_count": 1,
            "completed_registered_count": 2,
            "no_show_count": 1,
            "no_show_rate": 0.5,
        },
        {
            "month": "2026-02",
            "event_count": 3,
            "registered_count": 5,
            "attended_count": 2,
            "completed_registered_count": 2,
            "no_show_count": 1,
            "no_show_rate": 0.5,
        },
        {
            "month": "2026-03",
            "event_count": 1,
            "registered_count": 0,
            "attended_count": 0,
            "completed_registered_count": 0,
            "no_show_count": 0,
            "no_show_rate": None,
        },
    ]
    assert "analytics-s" not in response.text
    assert "Özel yorum" not in response.text


@pytest.mark.parametrize(
    ("filters", "months", "registered"),
    [
        ({"date_from": "2026-01-31", "date_to": "2026-01-31"}, ["2026-01"], 2),
        ({"date_from": "2026-02-02", "date_to": "2026-02-02"}, ["2026-02"], 4),
        ({"date_from": "2026-02-01"}, ["2026-02", "2026-03"], 5),
        ({"date_to": "2026-02-01"}, ["2026-01"], 2),
    ],
)
def test_period_filters_local_event_date_inclusively(client, dataset, filters, months, registered):
    manager, club, _ = dataset
    login(client, manager.email)
    response = client.get(_path(club.id), params=filters)
    assert response.status_code == 200
    report = response.json()
    assert [item["month"] for item in report["monthly_trend"]] == months
    assert report["registered_count"] == registered
    assert report["date_from"] == filters.get("date_from")
    assert report["date_to"] == filters.get("date_to")


def test_empty_or_no_completed_data_returns_null_rates(client, dataset):
    manager, club, empty = dataset
    login(client, manager.email)
    empty_date = empty.event_date.isoformat()
    matching = client.get(_path(club.id), params={"date_from": empty_date, "date_to": empty_date})
    assert matching.status_code == 200
    assert matching.json()["no_show_rate"] is None
    assert matching.json()["event_count"] == 1

    absent = client.get(_path(club.id), params={"date_from": "2027-01-01"})
    assert absent.status_code == 200
    report = absent.json()
    assert report["event_count"] == 0 and report["monthly_trend"] == []
    assert report["average_rating"] is None and report["no_show_rate"] is None
    assert report["waitlist"] == {
        "waiting_count": 0,
        "promoted_count": 0,
        "left_count": 0,
        "promotion_rate": None,
    }
    assert report["rating_distribution"] == [{"score": score, "count": 0} for score in range(1, 6)]


def test_analytics_access_and_manager_handover(client, db_session, dataset):
    manager, club, _ = dataset
    student = mk_student(db_session, "analytics-student@x.edu")
    other = mk_student(db_session, "analytics-other@x.edu", "club_manager")
    successor = mk_student(db_session, "analytics-successor@x.edu")
    mk_club(db_session, "Diğer kulüp", manager=other)
    admin = mk_student(db_session, "analytics-admin@x.edu", "admin")

    url = _path(club.id)
    assert client.get(url).status_code == 401
    for account in (student, other):
        login(client, account.email)
        result = client.get(url)
        assert result.status_code == 403
        assert result.json()["code"] == "forbidden"

    club.is_active = False
    db_session.commit()
    login(client, manager.email)
    assert client.get(url).json()["registered_count"] == 7
    headers = login(client, admin.email)
    assert client.get(url).json()["registered_count"] == 7
    assert client.get(_path(2147483647)).status_code == 404
    result = client.patch(
        f"/api/v1/clubs/{club.id}/manager", headers=headers, json={"email": successor.email}
    )
    assert result.status_code == 200, result.text
    login(client, manager.email)
    assert client.get(url).status_code == 403
    login(client, successor.email)
    assert client.get(url).json()["registered_count"] == 7


def test_date_errors_use_shared_envelope(client, dataset):
    manager, club, _ = dataset
    login(client, manager.email)
    for filters in (
        {"date_from": "2026-02-30"},
        {"date_from": "2026-02-03", "date_to": "2026-02-02"},
    ):
        response = client.get(_path(club.id), params=filters)
        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"
        assert set(response.json()) == {"code", "message", "details"}


def test_nfr06_constant_query_count_at_200_events_5000_registrations(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(service, "now_tr", lambda: NOW)
    manager = mk_student(db_session, "analytics-scale-manager@x.edu", "club_manager")
    club_id = mk_club(db_session, "Performans", manager=manager).id
    login(client, manager.email)
    url = _path(club_id)
    engine = db_session.get_bind()
    db_session.expire_all()
    with count_queries(engine) as baseline:
        assert client.get(url).status_code == 200

    students = [mk_student(db_session, f"scale{i}@x.edu").student.id for i in range(25)]
    start = datetime.combine(NOW.date() - timedelta(days=3), time(10, 0))
    db_session.execute(
        insert(Event),
        [
            {
                "club_id": club_id,
                "title": f"Ölçek {i}",
                "event_date": start.date(),
                "event_time": start.time(),
                "starts_at": start,
                "ends_at": start + timedelta(hours=2),
                "is_approved": True,
            }
            for i in range(200)
        ],
    )
    event_ids = db_session.scalars(select(Event.id).where(Event.club_id == club_id)).all()
    db_session.execute(
        insert(EventRegistration),
        [
            {"event_id": event_id, "student_id": student_id, "attended": index < 15}
            for event_id in event_ids
            for index, student_id in enumerate(students)
        ],
    )
    db_session.commit()
    db_session.expire_all()
    elapsed_start = perf_counter()
    with count_queries(engine) as full:
        response = client.get(url)
    elapsed = perf_counter() - elapsed_start
    assert response.status_code == 200
    assert _counts(response.json()) == {
        "event_count": 200,
        "registered_count": 5000,
        "attended_count": 3000,
        "completed_registered_count": 5000,
        "no_show_count": 2000,
        "no_show_rate": 0.4,
    }
    assert len(baseline) == len(full) == 3
    assert elapsed < 3
    print(f"NFR-06: {len(full)} SQL statements, 200 events / 5000 registrations in {elapsed:.3f}s")
