"""Denetim düzeltmeleri (B1–B13, N1–N5): her madde için davranış testi."""

from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import ALGO
from app.modules.auth.models import Student, User
from app.modules.clubs.models import Club, CoreTeamApplication, MembershipRequest
from app.modules.events.models import EventRegistration, EventWaitlist
from app.modules.teams.models import ProjectTeam
from tests.conftest import login, mk_club, mk_student
from tests.test_registrations import mk_event, reg


def _swap_token(client, token: str) -> None:
    csrf = client.cookies.get("csrf_token")
    client.cookies.clear()
    client.cookies.set("access_token", token)
    client.cookies.set("csrf_token", csrf)


def _sid(db, email) -> int:
    return db.scalar(select(Student.id).where(Student.email == email))


# ---------- B3: kayan oturum ----------
def test_sliding_session_renews_cookie_near_expiry(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    assert "access_token" not in client.get("/api/v1/users/me").headers.get("set-cookie", "")
    s = get_settings()
    near = datetime.now(UTC) + timedelta(minutes=5)
    old = jwt.encode({"sub": str(u.id), "role": "student", "exp": near}, s.SECRET_KEY, ALGO)
    _swap_token(client, old)
    r = client.get("/api/v1/users/me", headers=h)
    assert r.status_code == 200
    assert "access_token=" in r.headers.get("set-cookie", "")
    assert "access_token=" in r.headers["set-cookie"] and old not in r.headers["set-cookie"]
    # yenileme yanıtı tek Content-Length taşır (çift başlık vekilde 502 üretiyordu)
    assert r.headers.get_list("content-length") == [str(len(r.content))]


def test_logout_does_not_reissue_cookie(client, db_session):
    u = mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    s = get_settings()
    near = datetime.now(UTC) + timedelta(minutes=5)
    _swap_token(
        client, jwt.encode({"sub": str(u.id), "role": "student", "exp": near}, s.SECRET_KEY, ALGO)
    )
    r = client.post("/api/v1/auth/logout", headers=h)
    assert r.status_code == 204
    assert 'access_token=""' in r.headers.get("set-cookie", "") or "Max-Age=0" in r.headers.get(
        "set-cookie", ""
    )


# ---------- B1 + N1: hesap kapatma ----------
def _account_world(db):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    ev = mk_event(db, club, cap=1)
    mk_student(db, "s0@x.edu", name="S0")
    mk_student(db, "s1@x.edu", name="S1")
    return club, ev


def _closure_effects(client, db, club, ev, delete):
    reg(client, "s0@x.edu", ev.id)  # koltuğu s0 alır
    reg(client, "s1@x.edu", ev.id)  # s1 bekler
    s0 = _sid(db, "s0@x.edu")
    db.add(MembershipRequest(club_id=club.id, student_id=s0, status="approved"))
    db.add(CoreTeamApplication(club_id=club.id, student_id=s0, department="Yazılım"))
    db.add(ProjectTeam(owner_id=s0, title="T", competition="X", needed_count=2))
    db.commit()
    delete()
    db.expire_all()
    s1 = _sid(db, "s1@x.edu")
    regs = db.scalars(select(EventRegistration).where(EventRegistration.event_id == ev.id)).all()
    assert {(r.student_id, r.status) for r in regs} == {(s0, "cancelled"), (s1, "registered")}
    assert db.scalar(select(MembershipRequest).where(MembershipRequest.student_id == s0)) is None
    apps = select(CoreTeamApplication).where(CoreTeamApplication.student_id == s0)
    assert db.scalar(apps) is None
    assert db.scalar(select(ProjectTeam.status).where(ProjectTeam.owner_id == s0)) == "closed"


def test_self_delete_releases_seat_and_ties(client, db_session):
    club, ev = _account_world(db_session)

    def delete():
        h = login(client, "s0@x.edu")
        assert client.delete("/api/v1/users/me", headers=h).status_code == 204

    _closure_effects(client, db_session, club, ev, delete)


def test_admin_delete_uses_same_closure_and_keeps_rows(client, db_session, make_user):
    club, ev = _account_world(db_session)
    make_user("admin@x.edu", "admin")

    def delete():
        h = login(client, "admin@x.edu")
        sid = _sid(db_session, "s0@x.edu")
        assert client.delete(f"/api/v1/students/{sid}", headers=h).status_code == 204
        assert client.get(f"/api/v1/students/{sid}", headers=h).status_code == 404

    _closure_effects(client, db_session, club, ev, delete)
    # kalıcı silme yok: satır anonim olarak kalır
    st = db_session.scalar(select(Student).where(Student.full_name == "Silinmiş Kullanıcı"))
    assert st is not None and st.user.is_active is False


def test_waitlisted_user_leaves_queue_on_delete(client, db_session):
    _, ev = _account_world(db_session)
    reg(client, "s0@x.edu", ev.id)
    reg(client, "s1@x.edu", ev.id)
    h = login(client, "s1@x.edu")
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    db_session.expire_all()
    w = db_session.scalar(select(EventWaitlist).where(EventWaitlist.event_id == ev.id))
    assert w.status == "left"


# ---------- N2: katılımı olan etkinlik/kulüp silinmez ----------
def test_event_and_club_with_attendance_cannot_be_deleted(client, db_session, as_admin):
    club, ev = _account_world(db_session)
    reg(client, "s0@x.edu", ev.id)
    r = db_session.scalar(select(EventRegistration))
    r.attended = True
    db_session.commit()
    h = login(client, "admin@x.edu")
    res = client.delete(f"/api/v1/events/{ev.id}", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "has_certificates"
    res = client.delete(f"/api/v1/clubs/{club.id}", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "has_certificates"


# ---------- B6/N5: yönetici atama, kulüp silinince rol geri alınır ----------
def test_club_delete_demotes_manager_and_assign_existing_user(client, db_session, as_admin):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    mk_student(db_session, "new@x.edu")
    h = login(client, "admin@x.edu")
    r = client.patch(f"/api/v1/clubs/{club.id}/manager", json={"email": "new@x.edu"}, headers=h)
    assert r.status_code == 200 and r.json()["manager_email"] == "new@x.edu"
    db_session.expire_all()
    assert db_session.get(User, mgr.id).role == "student"
    new = db_session.scalar(select(User).where(User.email == "new@x.edu"))
    assert new.role == "club_manager"
    assert client.delete(f"/api/v1/clubs/{club.id}", headers=h).status_code == 204
    db_session.expire_all()
    assert db_session.get(User, new.id).role == "student"


def test_assign_manager_rejects_manager_of_other_club(client, db_session, as_admin):
    m1 = mk_student(db_session, "m1@x.edu", "club_manager")
    mk_club(db_session, "A", m1)
    c2 = mk_club(db_session, "B")
    h = login(client, "admin@x.edu")
    r = client.patch(f"/api/v1/clubs/{c2.id}/manager", json={"email": "m1@x.edu"}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "already_manager"


# ---------- B4 + N4: herkese açık listeler ----------
def test_public_lists_hide_pending_unless_panel_asks(client, db_session, as_admin):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    mk_event(db_session, club, approved=True)
    mk_event(db_session, club, approved=False, loc="B")
    h = login(client, "admin@x.edu")
    assert client.get("/api/v1/events").json()["total"] == 1
    assert client.get("/api/v1/events?include_pending=true").json()["total"] == 2
    login(client, "m@x.edu")
    assert client.get(f"/api/v1/events?club_id={club.id}").json()["total"] == 1
    url = f"/api/v1/events?club_id={club.id}&include_pending=true"
    assert client.get(url).json()["total"] == 2
    assert h


def test_inactive_club_events_hidden_and_closed(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr, is_active=False)
    ev = mk_event(db_session, club)
    mk_student(db_session, "s0@x.edu")
    assert client.get("/api/v1/events").json()["total"] == 0
    assert client.get(f"/api/v1/events/{ev.id}").status_code == 404
    assert reg(client, "s0@x.edu", ev.id)[0].status_code == 404


def test_announcement_drafts_only_with_flag(client, db_session):
    from app.modules.announcements.models import Announcement

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    db_session.add(
        Announcement(
            club_id=club.id, title="T", content="", announcement_type="club", is_published=False
        )
    )
    db_session.commit()
    login(client, "m@x.edu")
    assert client.get("/api/v1/announcements").json()["total"] == 0
    assert client.get("/api/v1/announcements?include_drafts=true").json()["total"] == 1


def test_admin_clubs_list_needs_flag_for_inactive(client, db_session, as_admin):
    mk_club(db_session, "A")
    mk_club(db_session, "B", is_active=False)
    login(client, "admin@x.edu")
    assert client.get("/api/v1/clubs").json()["total"] == 1
    assert client.get("/api/v1/clubs?include_inactive=true").json()["total"] == 2


# ---------- N3/B11: etkinlik ve kulüp alanları ----------
def test_event_out_has_counts_club_and_my_status(client, db_session):
    _, ev = _account_world(db_session)
    reg(client, "s0@x.edu", ev.id)
    reg(client, "s1@x.edu", ev.id)
    e = client.get(f"/api/v1/events/{ev.id}").json()
    assert e["registered_count"] == 1 and e["club_name"] == "A"
    assert e["my_status"] == "waiting" and e["my_position"] == 1
    login(client, "s0@x.edu")
    assert client.get(f"/api/v1/events/{ev.id}").json()["my_status"] == "registered"


def test_club_out_member_fields(client, db_session):
    club = mk_club(db_session, "A")
    mk_student(db_session, "s0@x.edu")
    sid = _sid(db_session, "s0@x.edu")
    db_session.add(MembershipRequest(club_id=club.id, student_id=sid, status="approved"))
    db_session.commit()
    anon = client.get(f"/api/v1/clubs/{club.id}").json()
    assert anon["member_count"] == 1 and anon["is_member"] is None
    assert anon["manager_email"] is None
    login(client, "s0@x.edu")
    assert client.get(f"/api/v1/clubs/{club.id}").json()["is_member"] is True


# ---------- B8: yoklama sayıları ve arama ----------
def test_attendance_list_counts_and_search(client, db_session):
    _, ev = _account_world(db_session)
    ev.max_participants = 5
    db_session.commit()
    reg(client, "s0@x.edu", ev.id)
    reg(client, "s1@x.edu", ev.id)
    r = db_session.scalar(select(EventRegistration))
    r.attended = True
    db_session.commit()
    login(client, "m@x.edu")
    body = client.get(f"/api/v1/events/{ev.id}/registrations").json()
    assert body["registered_count"] == 2 and body["attended_count"] == 1
    assert client.get(f"/api/v1/events/{ev.id}/registrations?q=s1").json()["total"] == 1


# ---------- B10: istatistikler etkin öğrenciyi sayar ----------
def test_student_counts_exclude_deleted_and_managers(client, db_session, as_admin):
    mk_student(db_session, "m@x.edu", "club_manager")
    mk_student(db_session, "s0@x.edu")
    mk_student(db_session, "s1@x.edu")
    h = login(client, "s1@x.edu")
    client.delete("/api/v1/users/me", headers=h)
    login(client, "admin@x.edu")
    items = client.get("/api/v1/students").json()["items"]
    assert {i["role"] for i in items} == {"student", "club_manager"} and len(items) == 2
    from app.modules.stats.repository import count_students

    assert count_students(db_session) == 1


# ---------- B2: bekleme sıraları "kayıtlarım"da ----------
def test_my_registrations_include_waiting(client, db_session):
    _, ev = _account_world(db_session)
    reg(client, "s0@x.edu", ev.id)
    reg(client, "s1@x.edu", ev.id)
    items = client.get("/api/v1/students/me/registrations").json()["items"]
    assert items == [
        {
            "event_id": ev.id,
            "title": "E",
            "event_date": ev.event_date.isoformat(),
            "event_time": ev.event_time.isoformat(),
            "event_status": "upcoming",
            "status": "waiting",
            "attended": False,
            "position": 1,
        }
    ]


# ---------- B13 / B9: filtreler ----------
def test_archive_filters_and_application_status_filter(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    other = mk_club(db_session, "B")
    mk_event(db_session, club, days=-3)
    mk_event(db_session, other, days=-3, loc="Z")
    assert client.get("/api/v1/events/archive").json()["total"] == 2
    assert client.get(f"/api/v1/events/archive?club_id={club.id}").json()["total"] == 1
    mk_student(db_session, "s0@x.edu")
    sid = _sid(db_session, "s0@x.edu")
    db_session.add(
        CoreTeamApplication(club_id=club.id, student_id=sid, department="Y", status="rejected")
    )
    db_session.commit()
    login(client, "m@x.edu")
    base = f"/api/v1/clubs/{club.id}/core-team/applications"
    assert client.get(base).json()["total"] == 1
    assert client.get(base + "?status=pending").json()["total"] == 0


# ---------- B7: ekip ilanı sahibi/isteği ----------
def test_team_out_owner_and_request_flags(client, db_session):
    mk_student(db_session, "o@x.edu")
    mk_student(db_session, "s0@x.edu")
    h = login(client, "o@x.edu")
    body = {"title": "Takım", "competition": "TEKNOFEST", "needed_count": 2, "needed_roles": []}
    tid = client.post("/api/v1/teams", json=body, headers=h).json()["id"]
    assert client.get(f"/api/v1/teams/{tid}").json()["is_owner"] is True
    h = login(client, "s0@x.edu")
    client.post(f"/api/v1/teams/{tid}/join", json={"message": "merhaba"}, headers=h)
    t = client.get(f"/api/v1/teams/{tid}").json()
    assert t["is_owner"] is False and t["my_request_status"] == "pending"


def test_club_model_import_kept():
    assert Club.__tablename__ == "clubs"


# ---------- İkinci tur: ana sayfa, kendi puanım, kategoriler, var olan yönetici ----------
def test_home_stats_hide_inactive_club_content(client, db_session):
    from app.modules.announcements.models import Announcement
    from app.modules.stats.service import clear_cache

    club = mk_club(db_session, "A", is_active=False)
    mk_event(db_session, club)
    db_session.add(Announcement(club_id=club.id, title="T", content="", announcement_type="club"))
    db_session.commit()
    clear_cache()
    body = client.get("/api/v1/stats/home").json()
    assert body["counts"]["upcoming_events"] == 0 and body["slides"] == []
    ann = db_session.scalar(select(Announcement))
    assert client.get(f"/api/v1/announcements/{ann.id}").status_code == 404


def test_my_rating_endpoint(client, db_session):
    _, ev = _account_world(db_session)
    login(client, "s0@x.edu")
    assert client.get(f"/api/v1/events/{ev.id}/ratings/me").json() is None
    from app.modules.events.models import EventRating

    db_session.add(EventRating(event_id=ev.id, student_id=_sid(db_session, "s0@x.edu"), score=4))
    db_session.commit()
    assert client.get(f"/api/v1/events/{ev.id}/ratings/me").json()["score"] == 4


def test_club_categories_public_only(client, db_session):
    mk_club(db_session, "A", category="Bilim")
    mk_club(db_session, "B", category="Spor", is_active=False)
    mk_club(db_session, "C", category="Bilim")
    assert client.get("/api/v1/clubs/categories").json() == ["Bilim"]


def test_create_club_with_existing_user_as_manager(client, db_session, as_admin):
    mk_student(db_session, "s0@x.edu")
    h = login(client, "admin@x.edu")
    body = {"name": "Yeni", "manager_email": "s0@x.edu"}
    r = client.post("/api/v1/clubs", json=body, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["manager_email"] == "s0@x.edu"
    db_session.expire_all()
    assert db_session.scalar(select(User.role).where(User.email == "s0@x.edu")) == "club_manager"
    r = client.post("/api/v1/clubs", json={"name": "Yeni2", "manager_email": "s0@x.edu"}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "already_manager"
    r = client.post("/api/v1/clubs", json={"name": "Y3", "manager_email": "yok@x.edu"}, headers=h)
    assert r.status_code == 404


def test_admin_stats_and_pending_have_schema(client, db_session, as_admin):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    mk_event(db_session, club, approved=False)
    login(client, "admin@x.edu")
    p = client.get("/api/v1/admin/pending").json()
    assert p["events"][0]["club_name"] == "A"
    assert set(client.get("/api/v1/admin/stats").json()) >= {"users", "clubs", "events"}
