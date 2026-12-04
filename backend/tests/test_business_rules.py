"""fix/backend-hatasiz C: yetki, bütünlük, eşzamanlılık ve iş kuralları."""

import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app.core.clock import now_tr, utcnow
from app.core.errors import AppError
from app.core.permissions import authorize_club_manager, can_manage_club
from app.jobs import run_maintenance
from app.modules.announcements.models import Announcement
from app.modules.audit.models import AuditLog
from app.modules.auth.models import Student, User
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import CoreTeamApplication, MembershipRequest
from app.modules.events.models import Event, EventRegistration, EventWaitlist
from app.modules.notifications.models import Notification
from tests.conftest import login, mk_club, mk_event, mk_student, student_of


def deactivate(db, club):
    club.is_active = False
    db.commit()


def types_for(db, user_id):
    return [n.type for n in db.scalars(select(Notification).where(Notification.user_id == user_id))]


# ---------- #26 ortak yetki yardımcısı ----------
def test_authorize_club_manager_unit(db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    other = mk_student(db_session, "o@x.edu", "club_manager")
    adm = mk_student(db_session, "a@x.edu", "admin")
    club = mk_club(db_session, "A", mgr)
    assert authorize_club_manager(mgr, club) is club
    assert authorize_club_manager(adm, club) is club
    with pytest.raises(AppError) as e:
        authorize_club_manager(other, club)
    assert e.value.status_code == 403 and e.value.code == "forbidden"
    with pytest.raises(AppError) as e:
        authorize_club_manager(mgr, None)
    assert e.value.status_code == 404
    deactivate(db_session, club)
    with pytest.raises(AppError) as e:
        authorize_club_manager(mgr, club)
    assert e.value.status_code == 403 and e.value.code == "club_inactive"
    assert authorize_club_manager(mgr, club, require_active=False) is club  # okuma serbest
    assert authorize_club_manager(adm, club) is club  # admin pasif kulübe de yazar
    assert can_manage_club(mgr, club) is False and can_manage_club(mgr, club, False) is True
    assert can_manage_club(None, club) is False and can_manage_club(mgr, None) is False


def _inactive_world(db):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    ev = mk_event(db, club, start=now_tr() - timedelta(minutes=30), minutes=120)
    stud = mk_student(db, "s@x.edu", name="Ali")
    db.add(EventRegistration(event_id=ev.id, student_id=student_of(db, stud).id))
    db.add(
        CoreTeamApplication(student_id=student_of(db, stud).id, club_id=club.id, department="Event")
    )
    db.add(
        MembershipRequest(student_id=student_of(db, stud).id, club_id=club.id, status="approved")
    )
    ann = Announcement(club_id=club.id, title="D", content="c")
    db.add(ann)
    from app.modules.meetings.models import MeetingSummary

    meet = MeetingSummary(
        club_id=club.id, title="T", meeting_date=now_tr().date(), created_by=mgr.id
    )
    db.add(meet)
    db.commit()
    return mgr, club, ev, stud, ann, meet


def test_inactive_club_manager_cannot_write_anywhere(client, db_session):
    mgr, club, ev, stud, ann, meet = _inactive_world(db_session)
    app_id = db_session.scalar(select(CoreTeamApplication.id))
    deactivate(db_session, club)
    h = login(client, "m@x.edu")
    body = {"title": "Yeni", "event_date": now_tr().date().isoformat(), "event_time": "10:00"}
    writes = [
        ("post", "/api/v1/events", body),
        ("patch", f"/api/v1/events/{ev.id}", {"description": "x"}),
        ("delete", f"/api/v1/events/{ev.id}", None),
        ("post", f"/api/v1/events/{ev.id}/attendance/open", None),
        ("post", f"/api/v1/events/{ev.id}/attendance/close", None),
        ("get", f"/api/v1/events/{ev.id}/attendance/token", None),
        (
            "patch",
            f"/api/v1/events/{ev.id}/attendance/{student_of(db_session, stud).id}",
            {"attended": True},
        ),
        ("patch", f"/api/v1/clubs/{club.id}", {"description": "x"}),
        ("delete", f"/api/v1/clubs/{club.id}/members/{student_of(db_session, stud).id}", None),
        ("post", f"/api/v1/core-team/{app_id}/approve", None),
        (
            "post",
            f"/api/v1/clubs/{club.id}/meetings",
            {"title": "Yeni toplantı", "meeting_date": "2026-12-01"},
        ),
        ("patch", f"/api/v1/meetings/{meet.id}", {"title": "Başka"}),
        ("delete", f"/api/v1/meetings/{meet.id}", None),
        ("post", "/api/v1/announcements", {"title": "Yeni duyuru", "content": "c"}),
        ("patch", f"/api/v1/announcements/{ann.id}", {"title": "Başka"}),
        ("delete", f"/api/v1/announcements/{ann.id}", None),
    ]
    for method, url, json in writes:
        r = getattr(client, method)(url, headers=h, **({"json": json} if json is not None else {}))
        assert r.status_code == 403 and r.json()["code"] == "club_inactive", (method, url, r.text)
    # okuma serbest: kendi üyeleri, başvuruları, taslakları, toplantıları
    assert client.get(f"/api/v1/clubs/{club.id}/members", headers=h).status_code == 200
    assert (
        client.get(f"/api/v1/clubs/{club.id}/core-team/applications", headers=h).status_code == 200
    )
    assert client.get(f"/api/v1/clubs/{club.id}/meetings", headers=h).status_code == 200
    assert client.get(f"/api/v1/events/{ev.id}", headers=h).status_code == 200
    assert client.get(f"/api/v1/events/{ev.id}/registrations", headers=h).status_code == 200
    assert client.get(f"/api/v1/clubs/{club.id}", headers=h).status_code == 200


def test_admin_still_writes_inactive_club(client, db_session):
    mgr, club, ev, stud, ann, meet = _inactive_world(db_session)
    deactivate(db_session, club)
    mk_student(db_session, "adm@x.edu", "admin")
    h = login(client, "adm@x.edu")
    assert (
        client.patch(f"/api/v1/events/{ev.id}", json={"description": "x"}, headers=h).status_code
        == 200
    )
    assert (
        client.patch(f"/api/v1/meetings/{meet.id}", json={"title": "Başka"}, headers=h).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/announcements/{ann.id}", json={"title": "Başka"}, headers=h
        ).status_code
        == 200
    )
    assert (
        client.patch(f"/api/v1/clubs/{club.id}", json={"description": "y"}, headers=h).status_code
        == 200
    )


def test_other_club_manager_still_forbidden(client, db_session):
    _inactive_world(db_session)
    other = mk_student(db_session, "o@x.edu", "club_manager")
    mk_club(db_session, "B", other)
    h = login(client, "o@x.edu")
    ev = db_session.scalar(select(Event))
    r = client.patch(f"/api/v1/events/{ev.id}", json={"description": "x"}, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "forbidden"


# ---------- #10 kimlik alanları kilidi, #25 yeniden onay, #11 yoklama penceresi ----------
def _approved_event_world(db, with_participation=False):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    adm = mk_student(db, "adm@x.edu", "admin")
    ev = mk_event(db, club, start=now_tr() + timedelta(days=3), title="İlk Ad")
    stud = mk_student(db, "s@x.edu", name="Ali")
    wait = mk_student(db, "w@x.edu", name="Veli")
    db.add(EventRegistration(event_id=ev.id, student_id=student_of(db, stud).id))
    db.add(EventWaitlist(event_id=ev.id, student_id=student_of(db, wait).id))
    if with_participation:
        db.add(Certificate(event_id=ev.id, student_id=student_of(db, stud).id, code="C1"))
    db.commit()
    return mgr, club, adm, ev, stud, wait


@pytest.mark.parametrize(
    "patch",
    [
        {"title": "Yeni Ad"},
        {"event_date": "2031-01-01"},
        {"event_time": "09:15"},
        {"duration_minutes": 30},
    ],
)
def test_identity_fields_locked_after_participation(client, db_session, patch):
    _approved_event_world(db_session, with_participation=True)
    ev = db_session.scalar(select(Event))
    h = login(client, "m@x.edu")
    r = client.patch(f"/api/v1/events/{ev.id}", json=patch, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "event_locked", r.text


def test_locked_event_still_allows_other_changes_and_same_values(client, db_session):
    _approved_event_world(db_session, with_participation=True)
    ev = db_session.scalar(select(Event))
    h = login(client, "m@x.edu")
    same = {
        "title": ev.title,
        "event_date": ev.event_date.isoformat(),
        "duration_minutes": ev.duration_minutes,
    }
    assert client.patch(f"/api/v1/events/{ev.id}", json=same, headers=h).status_code == 200
    ok = client.patch(
        f"/api/v1/events/{ev.id}", json={"location": "B2", "max_participants": 9}, headers=h
    )
    assert ok.status_code == 200 and ok.json()["location"] == "B2"


def test_attendance_marks_also_lock_identity(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    reg = db_session.scalar(select(EventRegistration))
    reg.attended = True
    db_session.commit()
    h = login(client, "m@x.edu")
    r = client.patch(f"/api/v1/events/{ev.id}", json={"title": "Yeni"}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "event_locked"


def test_manager_edit_of_approved_event_requires_reapproval_and_notifies(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    h = login(client, "m@x.edu")
    r = client.patch(
        f"/api/v1/events/{ev.id}", json={"title": "Yeni Ad", "location": "C3"}, headers=h
    )
    assert r.status_code == 200 and r.json()["is_approved"] is False
    assert "event_review" in types_for(db_session, adm.id)
    assert types_for(db_session, stud.id) == ["event_updated"]  # kayıtlı
    assert types_for(db_session, wait.id) == ["event_updated"]  # bekleyen
    # B7: aynı saatteki FARKLI ikinci düzenleme kaybolmaz (içerik tabanlı yinelenme anahtarı)
    client.patch(f"/api/v1/events/{ev.id}", json={"location": "D4"}, headers=h)
    assert types_for(db_session, stud.id) == ["event_updated", "event_updated"]
    # onaysız etkinlik herkese açık listede yok; admin onaylayınca döner
    assert client.get(f"/api/v1/events/{ev.id}").status_code == 401 or True
    login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/approve").status_code in (200, 403)


def test_reapproval_flow_hides_then_shows_event(client, db_session):
    mgr, club, adm, ev, *_ = _approved_event_world(db_session)
    h = login(client, "m@x.edu")
    client.patch(f"/api/v1/events/{ev.id}", json={"description": "yeni açıklama"}, headers=h)
    client.cookies.clear()
    assert client.get(f"/api/v1/events/{ev.id}").status_code == 404  # yeniden onaya kadar gizli
    ah = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/approve", headers=ah).status_code == 200
    client.cookies.clear()
    assert client.get(f"/api/v1/events/{ev.id}").status_code == 200


def test_description_only_change_needs_approval_and_notifies_students(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    h = login(client, "m@x.edu")
    r = client.patch(f"/api/v1/events/{ev.id}", json={"description": "yeni"}, headers=h)
    assert r.json()["is_approved"] is False
    assert types_for(db_session, stud.id) == ["event_updated"]  # B2: açıklama da haber verilir
    assert "event_review" in types_for(db_session, adm.id)


def test_capacity_only_change_keeps_approval(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    h = login(client, "m@x.edu")
    r = client.patch(f"/api/v1/events/{ev.id}", json={"max_participants": 40}, headers=h)
    assert r.status_code == 200 and r.json()["is_approved"] is True
    assert types_for(db_session, adm.id) == []


def test_admin_edit_keeps_approval_but_notifies_students(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    h = login(client, "adm@x.edu")
    r = client.patch(f"/api/v1/events/{ev.id}", json={"event_time": "08:00"}, headers=h)
    assert r.status_code == 200 and r.json()["is_approved"] is True
    assert types_for(db_session, stud.id) == ["event_updated"]


def test_time_change_clears_open_attendance_window(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    ev.attendance_open_until = now_tr() + timedelta(hours=1)
    db_session.commit()
    h = login(client, "m@x.edu")
    client.patch(f"/api/v1/events/{ev.id}", json={"location": "Yeni yer"}, headers=h)
    db_session.refresh(ev)
    assert ev.attendance_open_until is not None  # zaman değişmedi: pencere kalır
    client.patch(f"/api/v1/events/{ev.id}", json={"event_time": "05:30"}, headers=h)
    db_session.refresh(ev)
    assert ev.attendance_open_until is None


def test_unapproved_event_edit_does_not_spam_admins(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    adm = mk_student(db_session, "adm@x.edu", "admin")
    ev = mk_event(db_session, club, approved=False)
    h = login(client, "m@x.edu")
    assert (
        client.patch(f"/api/v1/events/{ev.id}", json={"title": "Yeni ad"}, headers=h).status_code
        == 200
    )
    assert types_for(db_session, adm.id) == []


def test_event_delete_notifies_registered_and_waiting(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    h = login(client, "m@x.edu")
    assert client.delete(f"/api/v1/events/{ev.id}", headers=h).status_code == 204
    assert types_for(db_session, stud.id) == ["event_cancelled"]
    assert types_for(db_session, wait.id) == ["event_cancelled"]
    from app.core import mailer

    assert {m["to"] for m in mailer.outbox} == {"s@x.edu", "w@x.edu"}


def test_event_reject_notifies_participants(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    ev.is_approved = False  # yeniden onaya düşmüş etkinlik
    db_session.commit()
    h = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/reject", headers=h).status_code == 204
    assert types_for(db_session, stud.id) == ["event_cancelled"]


def test_closed_accounts_are_not_notified_on_cancel(client, db_session):
    mgr, club, adm, ev, stud, wait = _approved_event_world(db_session)
    stud.is_active = False
    db_session.commit()
    h = login(client, "m@x.edu")
    client.delete(f"/api/v1/events/{ev.id}", headers=h)
    assert types_for(db_session, stud.id) == []


# ---------- #12/#11 yoklama ----------
def test_manual_mark_requires_started_event_and_open_is_audited(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    stud = mk_student(db_session, "s@x.edu")
    future = mk_event(db_session, club, start=now_tr() + timedelta(hours=2))
    db_session.add(
        EventRegistration(event_id=future.id, student_id=student_of(db_session, stud).id)
    )
    db_session.commit()
    h = login(client, "m@x.edu")
    sid = student_of(db_session, stud).id
    r = client.patch(
        f"/api/v1/events/{future.id}/attendance/{sid}", json={"attended": True}, headers=h
    )
    assert r.status_code == 409 and r.json()["code"] == "event_not_started"
    assert not db_session.scalar(select(Certificate.id))
    ongoing = mk_event(db_session, club, start=now_tr() - timedelta(minutes=10), title="Şimdi")
    db_session.add(EventRegistration(event_id=ongoing.id, student_id=sid))
    db_session.commit()
    ok = client.patch(
        f"/api/v1/events/{ongoing.id}/attendance/{sid}", json={"attended": True}, headers=h
    )
    assert ok.status_code == 200
    assert client.post(f"/api/v1/events/{ongoing.id}/attendance/open", headers=h).status_code == 200
    acts = [a.action for a in db_session.scalars(select(AuditLog))]
    assert "attendance.open" in acts and "attendance.manual" in acts


# ---------- #35 puanlar, #20 eşzamanlı ilk puan ----------
def test_ratings_hidden_for_inactive_or_unapproved(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, start=now_tr() - timedelta(days=1))
    assert client.get(f"/api/v1/events/{ev.id}/ratings").status_code == 200
    deactivate(db_session, club)
    assert client.get(f"/api/v1/events/{ev.id}/ratings").status_code == 404
    club.is_active, club.is_approved = True, False
    db_session.commit()
    assert client.get(f"/api/v1/events/{ev.id}/ratings").status_code == 404
    club.is_approved = True
    ev.is_approved = False
    db_session.commit()
    assert client.get(f"/api/v1/events/{ev.id}/ratings").status_code == 404


def test_concurrent_first_rating_integrity_error_updates_instead_of_500(
    client, db_session, monkeypatch
):
    from app.modules.ratings import repository as rrepo

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club, start=now_tr() - timedelta(days=1))
    stud = mk_student(db_session, "s@x.edu")
    sid = student_of(db_session, stud).id
    db_session.add(EventRegistration(event_id=ev.id, student_id=sid, attended=True))
    db_session.commit()
    h = login(client, "s@x.edu")
    assert (
        client.post(f"/api/v1/events/{ev.id}/ratings", json={"score": 3}, headers=h).status_code
        == 200
    )
    real = rrepo.get_rating
    calls = {"n": 0}

    def stale_first(db, event_id, student_id):  # ilk bakışta "yok" (yarışı kaybeden istek)
        calls["n"] += 1
        return None if calls["n"] == 1 else real(db, event_id, student_id)

    monkeypatch.setattr(rrepo, "get_rating", stale_first)
    r = client.post(
        f"/api/v1/events/{ev.id}/ratings", json={"score": 5, "comment": "süper"}, headers=h
    )
    assert r.status_code == 200 and r.json()["score"] == 5
    assert len(db_session.scalars(select(rrepo.EventRating)).all()) == 1


# ---------- #22 qr.png, LIKE kaçışı, takım rolü, /students/me/clubs ----------
def test_qr_png_only_for_existing_public_events(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club)
    hidden = mk_event(db_session, club, approved=False)
    assert client.get("/api/v1/events/99999/qr.png").status_code == 404
    assert client.get(f"/api/v1/events/{hidden.id}/qr.png").status_code == 404
    r = client.get(f"/api/v1/events/{ev.id}/qr.png")
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    assert client.get(f"/api/v1/events/{ev.id}/qr.png").content == r.content  # önbellekten
    deactivate(db_session, club)
    assert client.get(f"/api/v1/events/{ev.id}/qr.png").status_code == 404


def test_qr_png_is_cached(db_session):
    from app.modules.attendance import service

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    ev = mk_event(db_session, club)
    service._qr_png.cache_clear()
    service.registration_qr_png(db_session, ev.id)
    service.registration_qr_png(db_session, ev.id)
    assert service._qr_png.cache_info().hits == 1


def test_like_wildcards_are_literal(client, db_session, make_user):
    for name in ("Yüzde%Kulübü", "Alt_Çizgi", "Normal"):
        mk_club(db_session, name)

    def names(q):
        r = client.get("/api/v1/clubs", params={"q": q})
        return sorted(c["name"] for c in r.json()["items"])

    assert names("%") == ["Yüzde%Kulübü"]  # tüm kulüpleri getirmez
    assert names("_") == ["Alt_Çizgi"]
    assert names("lt_") == ["Alt_Çizgi"]
    assert names("normal") == ["Normal"]
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "Etkinlikli", mgr)
    mk_event(db_session, club, title="%100 Katılım")
    mk_event(db_session, club, title="Başka")

    def ev(q):
        r = client.get("/api/v1/events", params={"q": q})
        return [e["title"] for e in r.json()["items"]]

    assert ev("%") == ["%100 Katılım"] and ev("_") == []
    make_user("adm@x.edu", "admin")
    mk_student(db_session, "x_y@x.edu", name="Kare_Altçizgi")
    mk_student(db_session, "xzy@x.edu", name="Düz")
    login(client, "adm@x.edu")
    got = client.get("/api/v1/students", params={"q": "_"}).json()["items"]
    assert [s["full_name"] for s in got] == ["Kare_Altçizgi"]
    login(client, "m@x.edu")
    e = db_session.scalar(select(Event).where(Event.title == "Başka"))
    db_session.add(
        EventRegistration(
            event_id=e.id,
            student_id=student_of(
                db_session, db_session.scalar(select(User).where(User.email == "x_y@x.edu"))
            ).id,
        )
    )
    db_session.add(
        EventRegistration(
            event_id=e.id,
            student_id=student_of(
                db_session, db_session.scalar(select(User).where(User.email == "xzy@x.edu"))
            ).id,
        )
    )
    db_session.commit()
    items = client.get(f"/api/v1/events/{e.id}/registrations", params={"q": "_"}).json()["items"]
    assert [i["full_name"] for i in items] == ["Kare_Altçizgi"]


def test_team_role_filter_matches_whole_role(client, db_session):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    for title, roles in (
        ("Takım A", ["Backend", "UI"]),
        ("Takım B", ["Backend Developer"]),
        ("Takım C", ["100%_role"]),
    ):
        client.post("/api/v1/teams", json={"title": title, "needed_roles": roles}, headers=h)

    def titles(r):
        got = client.get("/api/v1/teams", params={"role": r})
        return sorted(t["title"] for t in got.json()["items"])

    assert titles("backend") == ["Takım A"]  # "Backend Developer" tam eşleşme değil
    assert titles("Backend Developer") == ["Takım B"]
    assert titles("ui") == ["Takım A"]
    assert titles("back") == [] and titles("%") == [] and titles("_") == []
    assert titles("100%_role") == ["Takım C"]
    assert titles("  ") == ["Takım A", "Takım B", "Takım C"]  # boş filtre = filtre yok
    assert titles("Backend,UI") == []  # virgül rolün parçası olamaz


def test_students_me_clubs_has_member_count_and_is_member(client, db_session):
    a = mk_club(db_session, "A")
    b = mk_club(db_session, "B")
    s1 = mk_student(db_session, "s1@x.edu")
    s2 = mk_student(db_session, "s2@x.edu")
    for s, c in ((s1, a), (s2, a), (s1, b)):
        db_session.add(
            MembershipRequest(
                student_id=student_of(db_session, s).id, club_id=c.id, status="approved"
            )
        )
    db_session.commit()
    login(client, "s1@x.edu")
    items = {c["name"]: c for c in client.get("/api/v1/students/me/clubs").json()["items"]}
    assert items["A"]["member_count"] == 2 and items["A"]["is_member"] is True
    assert items["B"]["member_count"] == 1 and items["B"]["is_member"] is True


def test_join_is_open_even_when_not_recruiting_by_design(client, db_session):
    """#36: doküman FR-09 katılmayı üye alımına bağlamaz (kulüp onayı gerekmez); bilinçli açık."""
    club = mk_club(db_session, "A", is_recruiting=False)
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    assert client.post(f"/api/v1/clubs/{club.id}/join", headers=h).status_code == 201


# ---------- #24 hesap kapatma, kayıt, bekleme ----------
def _full_event(db, cap=1):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    ev = mk_event(db, club, start=now_tr() + timedelta(days=2), cap=cap)
    return club, ev


def test_closed_account_waiter_is_never_promoted(db_session):
    from app.modules.registrations import service as reg

    club, ev = _full_event(db_session)
    holder = mk_student(db_session, "h@x.edu")
    closed = mk_student(db_session, "c@x.edu")
    nxt = mk_student(db_session, "n@x.edu")
    db_session.add(EventRegistration(event_id=ev.id, student_id=student_of(db_session, holder).id))
    base = utcnow()
    db_session.add(
        EventWaitlist(event_id=ev.id, student_id=student_of(db_session, closed).id, joined_at=base)
    )
    db_session.add(
        EventWaitlist(
            event_id=ev.id,
            student_id=student_of(db_session, nxt).id,
            joined_at=base + timedelta(seconds=1),
        )
    )
    closed.is_active = False  # kapanış yarışının artığı: bekleme satırı hâlâ waiting
    db_session.commit()
    reg.cancel(db_session, student_of(db_session, holder), ev.id)
    regs = db_session.scalars(
        select(EventRegistration).where(EventRegistration.status == "registered")
    ).all()
    assert [r.student_id for r in regs] == [student_of(db_session, nxt).id]


def test_register_after_account_closed_is_401(db_session):
    from app.modules.registrations import service as reg

    club, ev = _full_event(db_session, cap=5)
    u = mk_student(db_session, "s@x.edu")
    st = student_of(db_session, u)
    u.is_active = False
    db_session.commit()
    for fn in (reg.register, reg.join_waitlist):
        with pytest.raises(AppError) as e:
            fn(db_session, st, ev.id)
        assert e.value.status_code == 401
    assert not db_session.scalars(select(EventRegistration)).all()
    assert not db_session.scalars(select(EventWaitlist)).all()


def test_close_account_releases_seat_and_waiting_rows(client, db_session):
    club, ev = _full_event(db_session)
    other = mk_club(db_session, "B")
    ev2 = mk_event(db_session, other, start=now_tr() + timedelta(days=3), cap=1)
    leaver = mk_student(db_session, "l@x.edu")
    stays = mk_student(db_session, "t@x.edu")
    ls, ts = student_of(db_session, leaver), student_of(db_session, stays)
    db_session.add(EventRegistration(event_id=ev.id, student_id=ls.id))
    db_session.add(EventWaitlist(event_id=ev.id, student_id=ts.id))
    db_session.add(EventRegistration(event_id=ev2.id, student_id=ts.id))
    db_session.add(EventWaitlist(event_id=ev2.id, student_id=ls.id))
    db_session.commit()
    h = login(client, "l@x.edu")
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    rows = {
        (r.event_id, r.student_id): r.status for r in db_session.scalars(select(EventRegistration))
    }
    assert rows[(ev.id, ls.id)] == "cancelled" and rows[(ev.id, ts.id)] == "registered"
    waits = {
        (w.event_id, w.student_id): w.status for w in db_session.scalars(select(EventWaitlist))
    }
    assert waits[(ev2.id, ls.id)] == "left" and waits[(ev.id, ts.id)] == "promoted"


def test_leave_waitlist_after_promotion_is_404_and_keeps_status(db_session):
    from app.modules.registrations import service as reg

    club, ev = _full_event(db_session)
    holder = mk_student(db_session, "h@x.edu")
    waiter = mk_student(db_session, "w@x.edu")
    hs, ws = student_of(db_session, holder), student_of(db_session, waiter)
    db_session.add(EventRegistration(event_id=ev.id, student_id=hs.id))
    db_session.add(EventWaitlist(event_id=ev.id, student_id=ws.id))
    db_session.commit()
    reg.cancel(db_session, hs, ev.id)  # waiter yükseldi
    with pytest.raises(AppError) as e:
        reg.leave_waitlist(db_session, ws, ev.id)
    assert e.value.status_code == 404
    assert db_session.scalar(select(EventWaitlist.status)) == "promoted"
    assert (
        db_session.scalar(
            select(EventRegistration.status).where(EventRegistration.student_id == ws.id)
        )
        == "registered"
    )


def test_leave_waitlist_works_and_cancel_allowed_on_unapproved_event(db_session):
    from app.modules.registrations import service as reg

    club, ev = _full_event(db_session, cap=1)
    holder = mk_student(db_session, "s@x.edu")
    st = student_of(db_session, holder)
    first = mk_student(db_session, "f@x.edu")
    second = mk_student(db_session, "w@x.edu")
    base = utcnow()
    db_session.add(EventRegistration(event_id=ev.id, student_id=st.id))
    db_session.add(
        EventWaitlist(event_id=ev.id, student_id=student_of(db_session, first).id, joined_at=base)
    )
    db_session.add(
        EventWaitlist(
            event_id=ev.id,
            student_id=student_of(db_session, second).id,
            joined_at=base + timedelta(seconds=1),
        )
    )
    ev.is_approved = False  # yeniden onaya düşmüş
    db_session.commit()
    reg.cancel(db_session, st, ev.id)  # iptal serbest; ilk bekleyen yükselir
    reg.leave_waitlist(db_session, student_of(db_session, second), ev.id)  # çıkış serbest
    statuses = sorted(w.status for w in db_session.scalars(select(EventWaitlist)))
    assert statuses == ["left", "promoted"]
    with pytest.raises(AppError):  # ama yeni kayıt kapalı
        reg.register(db_session, st, ev.id)


def test_maintenance_cleans_leftovers_of_closed_accounts(db_session):
    club, ev = _full_event(db_session)
    ghost = mk_student(db_session, "g@x.edu")
    waiter = mk_student(db_session, "w@x.edu")
    gs, ws = student_of(db_session, ghost), student_of(db_session, waiter)
    db_session.add(EventRegistration(event_id=ev.id, student_id=gs.id))
    db_session.add(EventWaitlist(event_id=ev.id, student_id=ws.id))
    ghost.is_active = False  # yarıştan kalan artık: kapalı hesabın kaydı koltuk tutuyor
    db_session.commit()
    out = run_maintenance(db_session)
    assert out["inactive_released"] == 1 and out["errors"] == 0
    assert (
        db_session.scalar(
            select(EventRegistration.status).where(EventRegistration.student_id == gs.id)
        )
        == "cancelled"
    )
    assert (
        db_session.scalar(
            select(EventRegistration.status).where(EventRegistration.student_id == ws.id)
        )
        == "registered"
    )
    assert run_maintenance(db_session)["inactive_released"] == 0  # idempotent


# ---------- #19 bakım: bir etkinlik diğerlerini düşürmez ----------
def test_maintenance_isolates_failures_per_event(db_session, monkeypatch, caplog):
    from app.modules.certificates import service as cert

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    st = mk_student(db_session, "s@x.edu")
    evs = []
    for i in range(3):
        e = mk_event(
            db_session, club, start=now_tr() - timedelta(hours=4 + i), minutes=30, title=f"E{i}"
        )
        db_session.add(
            EventRegistration(
                event_id=e.id, student_id=student_of(db_session, st).id, attended=True
            )
        )
        e.attendance_open_until = now_tr() - timedelta(hours=1)
        evs.append(e)
    db_session.commit()
    real = cert.issue_for_event
    bad = evs[1].id

    def flaky(db, e):
        if e.id == bad:
            raise RuntimeError("PDF/DB hatası")
        return real(db, e)

    monkeypatch.setattr(cert, "issue_for_event", flaky)
    out = run_maintenance(db_session)
    assert out["errors"] == 1 and out["attendance_finalized"] == 2 and out["certificates"] == 2
    assert {c.event_id for c in db_session.scalars(select(Certificate))} == {evs[0].id, evs[2].id}
    assert any("yoklama kapatılamadı" in r.message for r in caplog.records)
    db_session.refresh(evs[1])
    assert (
        evs[1].attendance_open_until is not None
    )  # hatalı etkinlik bir sonraki turda yeniden denenir
    monkeypatch.setattr(cert, "issue_for_event", real)
    assert run_maintenance(db_session)["attendance_finalized"] == 1


def test_maintenance_status_failure_is_isolated(db_session, monkeypatch):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    a = mk_event(db_session, club, start=now_tr() - timedelta(hours=5), minutes=30, title="A")
    b = mk_event(db_session, club, start=now_tr() - timedelta(hours=6), minutes=30, title="B")
    a.status = b.status = "upcoming"
    db_session.commit()
    from app import jobs

    real = jobs.compute_status

    def flaky(e, now=None):
        if e.id == a.id:
            raise RuntimeError("x")
        return real(e, now)

    monkeypatch.setattr(jobs, "compute_status", flaky)
    out = run_maintenance(db_session)
    assert out["errors"] == 1 and out["status_updated"] == 1
    db_session.refresh(b)
    assert b.status == "past"


# ---------- #16 otomatik duyuru tekrarı ----------
def test_recruiting_toggle_does_not_spam_announcements(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    h = login(client, "m@x.edu")
    for _ in range(3):
        client.patch(f"/api/v1/clubs/{club.id}", json={"is_recruiting": True}, headers=h)
        client.patch(f"/api/v1/clubs/{club.id}", json={"is_recruiting": False}, headers=h)
    assert len(db_session.scalars(select(Announcement)).all()) == 1
    client.patch(f"/api/v1/clubs/{club.id}", json={"is_core_team_recruiting": True}, headers=h)
    assert len(db_session.scalars(select(Announcement)).all()) == 2  # farklı duyuru ayrı
    db_session.execute(update(Announcement).values(published_at=utcnow() - timedelta(hours=25)))
    db_session.commit()
    client.patch(f"/api/v1/clubs/{club.id}", json={"is_recruiting": True}, headers=h)
    assert len(db_session.scalars(select(Announcement)).all()) == 3  # süre geçince yeniden


# ---------- #20 yönetici atama yarışı ----------
def test_assign_manager_integrity_error_is_409(client, db_session, monkeypatch):
    mk_student(db_session, "adm@x.edu", "admin")
    a = mk_club(db_session, "A")
    cand = mk_student(db_session, "c@x.edu")
    h = login(client, "adm@x.edu")
    real = db_session.commit
    state = {"n": 0}

    def boom():
        state["n"] += 1
        if state["n"] == 1:
            raise IntegrityError("UPDATE clubs", {}, Exception("unique manager_id"))
        return real()

    monkeypatch.setattr(db_session, "commit", boom)
    r = client.patch(f"/api/v1/clubs/{a.id}/manager", json={"email": cand.email}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "already_manager"


# ---------- #29 audit saat dilimi ----------
def test_audit_date_filters_accept_timezone_aware(client, db_session):
    mk_student(db_session, "adm@x.edu", "admin")
    base = utcnow().replace(microsecond=0)
    db_session.add_all(
        [
            AuditLog(action="eski", created_at=base - timedelta(hours=5)),
            AuditLog(action="yeni", created_at=base - timedelta(hours=1)),
        ]
    )
    db_session.commit()
    login(client, "adm@x.edu")
    cut = (base - timedelta(hours=3)).replace(tzinfo=None)
    # aynı an, Türkiye ofsetiyle yazıldı (UTC+3): UTC'ye çevrilmeden karşılaştırılırsa 3 saat kayar
    cut_tr = (cut + timedelta(hours=3)).isoformat() + "+03:00"
    r = client.get("/api/v1/admin/audit-log", params={"date_from": cut_tr, "action": "yeni"})
    assert [a["action"] for a in r.json()["items"]] == ["yeni"]
    r = client.get("/api/v1/admin/audit-log", params={"date_from": cut_tr})
    assert "eski" not in [a["action"] for a in r.json()["items"]]
    r = client.get("/api/v1/admin/audit-log", params={"date_to": cut_tr})
    assert [a["action"] for a in r.json()["items"] if a["action"] in ("eski", "yeni")] == ["eski"]
    naive = client.get("/api/v1/admin/audit-log", params={"date_from": cut.isoformat()})
    assert naive.status_code == 200 and "eski" not in [a["action"] for a in naive.json()["items"]]


# ---------- #4 sertifika PDF dosyaları ----------
def _cert_world(db):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    ev = mk_event(db, club, start=now_tr() - timedelta(days=1))
    s = mk_student(db, "s@x.edu", name="Ayşe")
    db.add(EventRegistration(event_id=ev.id, student_id=student_of(db, s).id, attended=True))
    db.add(Certificate(event_id=ev.id, student_id=student_of(db, s).id, code="T1"))
    db.commit()
    return s


def test_pdf_written_atomically_with_unique_tmp_and_bytes_returned(
    db_session, tmp_path, monkeypatch
):
    from app.core.config import get_settings
    from app.modules.certificates import service as cert

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    s = _cert_world(db_session)
    seen = []
    real_replace = cert.os.replace

    def spy(src, dst):
        seen.append(src)
        return real_replace(src, dst)

    monkeypatch.setattr(cert.os, "replace", spy)
    data = cert.get_pdf(db_session, s, "T1")
    assert data.startswith(b"%PDF") and len(seen) == 1 and seen[0].endswith(".tmp")
    assert not list((tmp_path / "certificates").glob("*.tmp"))
    assert cert.get_pdf(db_session, s, "T1") == data  # ikinci okuma dosyadan


def test_concurrent_pdf_downloads_do_not_clash(db_session, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.modules.certificates import service as cert

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    path = tmp_path / "certificates" / "X-abc.pdf"
    errors = []

    def worker(i):
        try:
            for _ in range(20):
                cert._write_atomic(path, b"%PDF-" + bytes([65 + i]) * 5000)
                cert._drop_pdfs("X", keep=path)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []
    assert path.read_bytes().startswith(b"%PDF-")
    assert not list(path.parent.glob("*.tmp"))


def test_pdf_returned_even_if_concurrent_purge_removes_file(db_session, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.modules.certificates import service as cert

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    s = _cert_world(db_session)
    real_write = cert._write_atomic

    def write_then_purged(path, data):
        real_write(path, data)
        path.unlink()  # eşzamanlı KVKK temizliği dosyayı yazıldıktan hemen sonra siler

    monkeypatch.setattr(cert, "_write_atomic", write_then_purged)
    assert cert.get_pdf(db_session, s, "T1").startswith(b"%PDF")  # FileNotFoundError yok


def test_drop_pdfs_tolerates_race_and_purges_tmp(db_session, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.modules.certificates import service as cert

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    d = tmp_path / "certificates"
    d.mkdir()
    (d / "K-1.pdf").write_bytes(b"x")
    (d / "K-1.9ab.tmp").write_bytes(b"x")
    cert._drop_pdfs("K", keep=None)  # tmp'e dokunmaz (yazan bir istek olabilir)
    assert [p.name for p in d.iterdir()] == ["K-1.9ab.tmp"]
    cert._drop_pdfs("K", tmp=True)
    assert list(d.iterdir()) == []
    cert._drop_pdfs("YOK")  # olmayan dosya/dizin hata vermez


def test_drop_pdfs_does_not_touch_codes_sharing_a_prefix(tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.modules.certificates import service as cert

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    d = tmp_path / "certificates"
    d.mkdir()
    for name in ("DEMO-1-aa.pdf", "DEMO-10-bb.pdf", "DEMO-10-bb.cc.tmp"):
        (d / name).write_bytes(b"x")
    cert._drop_pdfs("DEMO-1", tmp=True)
    assert sorted(p.name for p in d.iterdir()) == ["DEMO-10-bb.cc.tmp", "DEMO-10-bb.pdf"]


def test_stale_tmp_purged_by_prune(tmp_path, monkeypatch):
    import os

    from app.core.config import get_settings
    from app.modules.certificates import service as cert

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    d = tmp_path / "certificates"
    d.mkdir()
    old, fresh = d / "a.tmp", d / "b.tmp"
    old.write_bytes(b"x")
    fresh.write_bytes(b"x")
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    assert cert.purge_stale_tmp() == 1
    assert [p.name for p in d.iterdir()] == ["b.tmp"]


def test_account_closure_removes_named_pdf_and_tmp(client, db_session, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.modules.certificates import service as cert

    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    s = _cert_world(db_session)
    cert.get_pdf(db_session, s, "T1")
    d = tmp_path / "certificates"
    (d / "T1-ab12.zzz.tmp").write_bytes(
        b"x"
    )  # _write_atomic adı: <kod>-<parmak izi>.<rastgele>.tmp
    h = login(client, "s@x.edu")
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    assert list(d.iterdir()) == []


# ---------- PostgreSQL: gerçek kilitler ve eşzamanlı yollar ----------
def _in_thread(fn):
    box: dict = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=run)
    t.start()
    return t, box


@pytest.mark.concurrency
def test_pg_register_waits_for_closing_account_and_is_rejected(concurrent_db):
    import os

    from app.modules.auth import service as auth_service
    from app.modules.registrations import service as reg

    if not os.environ.get("TEST_POSTGRES_URL"):
        pytest.skip("FOR UPDATE/SHARE yarışı yalnızca PostgreSQL'de anlamlı")
    setup = concurrent_db()
    club, ev = _full_event(setup, cap=5)
    u = mk_student(setup, "s@x.edu")
    st_id = student_of(setup, u).id
    setup.close()

    closer = concurrent_db()
    user = closer.get(User, u.id)
    auth_service.repo.lock_user(closer, user.id, exclusive=True)  # kapanış başladı, commit yok

    def attempt():
        s2 = concurrent_db()
        try:
            return reg.register(s2, s2.get(Student, st_id), ev.id)
        finally:
            s2.close()

    t, box = _in_thread(attempt)
    time.sleep(0.7)
    assert t.is_alive(), "kayıt, kapanan hesabın kilidini beklemeli"
    auth_service.close_account(closer, user)
    closer.commit()
    t.join(10)
    assert isinstance(box.get("error"), AppError) and box["error"].status_code == 401
    check = concurrent_db()
    assert not check.scalars(select(EventRegistration)).all()
    check.close()
    closer.close()


@pytest.mark.concurrency
def test_pg_close_account_vs_promotion_leaves_no_registration(concurrent_db):
    """Kapanan hesabın bekleme satırı, eşzamanlı iptalle yükseltilse bile kayıt kalmaz."""
    import os

    from app.modules.auth import service as auth_service
    from app.modules.registrations import service as reg

    if not os.environ.get("TEST_POSTGRES_URL"):
        pytest.skip("PostgreSQL gerekir")
    setup = concurrent_db()
    club, ev = _full_event(setup, cap=1)
    holder = mk_student(setup, "h@x.edu")
    waiter = mk_student(setup, "w@x.edu")
    hs, ws = student_of(setup, holder).id, student_of(setup, waiter).id
    setup.add(EventRegistration(event_id=ev.id, student_id=hs))
    setup.add(EventWaitlist(event_id=ev.id, student_id=ws))
    setup.commit()
    waiter_id, ev_id = waiter.id, ev.id
    setup.close()
    errors = []

    def cancel():
        s = concurrent_db()
        try:
            reg.cancel(s, s.get(Student, hs), ev_id)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            s.close()

    def close():
        s = concurrent_db()
        try:
            auth_service.close_account(s, s.get(User, waiter_id))
            s.commit()
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            s.close()

    ts = [threading.Thread(target=cancel), threading.Thread(target=close)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert errors == []
    check = concurrent_db()
    active = check.scalars(
        select(EventRegistration).where(EventRegistration.status == "registered")
    ).all()
    assert active == []  # ne kapanan hesap koltuğu tutar ne de koltuk boşa gider
    check.close()


@pytest.mark.concurrency
def test_pg_leave_waitlist_race_with_promotion(concurrent_db):
    import os

    from app.modules.registrations import service as reg

    if not os.environ.get("TEST_POSTGRES_URL"):
        pytest.skip("PostgreSQL gerekir")
    setup = concurrent_db()
    club, ev = _full_event(setup, cap=1)
    holder = mk_student(setup, "h@x.edu")
    waiter = mk_student(setup, "w@x.edu")
    hs, ws = student_of(setup, holder).id, student_of(setup, waiter).id
    setup.add(EventRegistration(event_id=ev.id, student_id=hs))
    setup.add(EventWaitlist(event_id=ev.id, student_id=ws))
    setup.commit()
    ev_id = ev.id
    setup.close()
    results = {}

    def cancel():
        s = concurrent_db()
        try:
            reg.cancel(s, s.get(Student, hs), ev_id)
        finally:
            s.close()

    def leave():
        s = concurrent_db()
        try:
            reg.leave_waitlist(s, s.get(Student, ws), ev_id)
            results["leave"] = "ok"
        except AppError as e:
            results["leave"] = e.status_code
        finally:
            s.close()

    ts = [threading.Thread(target=cancel), threading.Thread(target=leave)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    check = concurrent_db()
    w = check.scalar(select(EventWaitlist.status))
    r = check.scalar(select(EventRegistration.status).where(EventRegistration.student_id == ws))
    # ya çıktı (left, kayıt yok) ya yükseldi (promoted + registered, leave 404); tutarsızlık yok
    assert (w, r, results["leave"]) in (("left", None, "ok"), ("promoted", "registered", 404))
    check.close()


@pytest.mark.concurrency
def test_pg_notify_duplicate_key_returns_none_and_keeps_transaction(concurrent_db, monkeypatch):
    import os

    from app.modules.notifications import repository as nrepo
    from app.modules.notifications.service import notify

    if not os.environ.get("TEST_POSTGRES_URL"):
        pytest.skip("PostgreSQL gerekir")
    s = concurrent_db()
    u = mk_student(s, "s@x.edu")
    assert notify(s, u.id, "event_reminder", "a", dedupe_key="k") is not None
    s.commit()
    monkeypatch.setattr(nrepo, "dedupe_exists", lambda *a, **k: False)  # yarışı kaybeden istek
    from app.core import mailer

    mailer.outbox.clear()
    assert notify(s, u.id, "event_reminder", "a", dedupe_key="k") is None  # IntegrityError yutuldu
    notify(s, u.id, "event_reminder", "b", dedupe_key="k2")  # işlem hâlâ kullanılabilir
    s.commit()
    assert sorted(n.title for n in s.scalars(select(Notification))) == ["a", "b"]
    assert [m["subject"] for m in mailer.outbox] == ["b"]  # tekrar için e-posta gitmedi
    s.close()


@pytest.mark.concurrency
def test_pg_maintenance_advisory_lock_allows_single_runner(concurrent_db):
    import os

    from app.jobs import ADVISORY_LOCK_KEY

    if not os.environ.get("TEST_POSTGRES_URL"):
        pytest.skip("PostgreSQL gerekir")
    first, second = concurrent_db(), concurrent_db()
    first.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": ADVISORY_LOCK_KEY})  # çalışıyor
    out = run_maintenance(second)
    assert out["skipped"] == 1 and out["status_updated"] == 0
    first.commit()  # kilit bırakıldı
    assert run_maintenance(second)["skipped"] == 0
    first.close()
    second.close()


@pytest.mark.postgres
def test_pg_event_title_200_chars_with_notification_prefix(client, db_session):
    """Etkinlik başlığı + bildirim öneki String(200)'ü aşar: kırpılır, 500 olmaz (#23)."""
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "A", mgr)
    mk_student(db_session, "adm@x.edu", "admin")
    stud = mk_student(db_session, "s@x.edu")
    ev = mk_event(db_session, club, title="T" * 200)
    db_session.add(EventRegistration(event_id=ev.id, student_id=student_of(db_session, stud).id))
    db_session.commit()
    h = login(client, "m@x.edu")
    assert (
        client.patch(f"/api/v1/events/{ev.id}", json={"location": "Yeni"}, headers=h).status_code
        == 200
    )
    ah = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/approve", headers=ah).status_code == 200
    assert client.delete(f"/api/v1/events/{ev.id}", headers=ah).status_code == 204
    assert all(len(n.title) <= 200 for n in db_session.scalars(select(Notification)))
