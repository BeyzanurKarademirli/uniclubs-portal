"""NFR-06: liste uç noktaları sabit sayıda sorgu çalıştırır (N+1 yok).

Her uç nokta önce az, sonra çok kayıtla çağrılır; çalışan SQL ifadesi sayısı aynı kalmalıdır.
"""

from collections.abc import Callable
from contextlib import contextmanager
from datetime import time, timedelta

import pytest
from sqlalchemy import event, select

from app.modules.announcements.models import Announcement
from app.modules.auth.models import Student
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import Club, MembershipRequest
from app.modules.events.models import Event, EventRating, EventRegistration
from app.modules.events.service import now_tr
from app.modules.notifications.models import Notification
from app.modules.teams.models import ProjectTeam, TeamJoinRequest
from tests.conftest import login, mk_club, mk_student


@contextmanager
def count_queries(engine):
    stmts: list[str] = []

    def spy(_conn, _cursor, statement, *_a):
        stmts.append(statement)

    event.listen(engine, "before_cursor_execute", spy)
    try:
        yield stmts
    finally:
        event.remove(engine, "before_cursor_execute", spy)


def _sid(db, user) -> int:
    return db.scalar(select(Student.id).where(Student.user_id == user.id))


class World:
    """Her `grow()` çağrısında her listeye birer kayıt daha ekler."""

    def __init__(self, db):
        self.db = db
        self.n = 0
        self.me = mk_student(db, "me@x.edu", name="Ben")
        self.mgr = mk_student(db, "m@x.edu", "club_manager", name="Yönetici")
        self.club = mk_club(db, "Ana", self.mgr)
        self.rated = self._event(days=-2)

    def _event(self, days: int) -> Event:
        start = now_tr() + timedelta(days=days)
        e = Event(
            club_id=self.club.id,
            title=f"E{self.n}",
            location=f"L{self.n}",
            event_date=start.date(),
            event_time=time(12, 0),
            duration_minutes=60,
            max_participants=100,
            is_approved=True,
        )
        self.db.add(e)
        self.db.flush()
        return e

    def grow(self, k: int) -> None:
        db = self.db
        me = _sid(db, self.me)
        for _ in range(k):
            self.n += 1
            i = self.n
            other = mk_student(db, f"u{i}@x.edu", name=f"U{i}")
            oid = _sid(db, other)
            club = Club(name=f"K{i}", is_approved=True)
            db.add(club)
            db.flush()
            db.add(MembershipRequest(student_id=me, club_id=club.id, status="approved"))
            db.add(MembershipRequest(student_id=oid, club_id=self.club.id, status="approved"))
            future = self._event(days=3 + i)
            db.add(EventRegistration(event_id=future.id, student_id=me))
            db.add(EventRegistration(event_id=future.id, student_id=oid))
            past = self._event(days=-3 - i)
            db.add(Certificate(event_id=past.id, student_id=me, code=f"C{i}"))
            db.add(EventRating(event_id=self.rated.id, student_id=oid, score=4))
            db.add(Announcement(title=f"D{i}", content="", announcement_type="general"))
            db.add(Notification(user_id=self.me.id, type="event_reminder", title=f"N{i}"))
            team = ProjectTeam(owner_id=oid, title=f"T{i}", competition="Diğer", needed_count=3)
            db.add(team)
            db.flush()
            db.add(TeamJoinRequest(team_id=team.id, student_id=me, status="approved"))
        db.commit()


def _student_urls(w: World) -> list[str]:
    return [
        "/api/v1/events",
        "/api/v1/events/archive",
        "/api/v1/clubs",
        "/api/v1/announcements",
        "/api/v1/teams",
        "/api/v1/notifications",
        "/api/v1/certificates/me",
        "/api/v1/students/me/registrations",
        "/api/v1/students/me/clubs",
        "/api/v1/students/me/core-team-applications",
        f"/api/v1/events/{w.rated.id}/ratings",
        "/api/v1/stats/home",
    ]


def _manager_urls(w: World) -> list[str]:
    return [
        f"/api/v1/clubs/{w.club.id}/members",
        f"/api/v1/clubs/{w.club.id}/meetings",
        f"/api/v1/clubs/{w.club.id}/core-team/applications",
    ]


def _measure(client, engine, url: str) -> int:
    with count_queries(engine) as stmts:
        r = client.get(url)
    assert r.status_code == 200, (url, r.text)
    return len(stmts)


@pytest.mark.parametrize(
    ("who", "urls"),
    [("me@x.edu", _student_urls), ("m@x.edu", _manager_urls)],
    ids=["öğrenci", "kulüp-yöneticisi"],
)
def test_list_endpoints_have_constant_query_count(
    client, db_session, who: str, urls: Callable[[World], list[str]]
):
    w = World(db_session)
    engine = db_session.get_bind()
    w.grow(2)
    login(client, who)
    small = {u: _measure(client, engine, u) for u in urls(w)}
    w.grow(8)
    login(client, who)
    big = {u: _measure(client, engine, u) for u in urls(w)}
    assert big == small, {u: (small[u], big[u]) for u in small if small[u] != big[u]}


def test_admin_lists_have_constant_query_count(client, db_session, as_admin):
    w = World(db_session)
    engine = db_session.get_bind()
    urls = ["/api/v1/students", "/api/v1/admin/audit-log", "/api/v1/admin/stats"]
    w.grow(2)
    small = {u: _measure(client, engine, u) for u in urls}
    w.grow(8)
    big = {u: _measure(client, engine, u) for u in urls}
    assert big == small
