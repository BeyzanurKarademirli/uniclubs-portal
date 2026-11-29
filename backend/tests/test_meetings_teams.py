import threading

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, make_engine
from app.modules.audit.models import AuditLog
from app.modules.auth.models import Student
from app.modules.notifications.models import Notification
from app.modules.teams import service as ts
from app.modules.teams.models import ProjectTeam, TeamJoinRequest
from tests.conftest import login, mk_club, mk_student

# ---------- M17 toplantı özeti ----------
M = {"title": "Haftalık toplantı", "meeting_date": "2026-11-20", "content": "Kararlar..."}


def world(db):
    ma = mk_student(db, "ma@x.edu", "club_manager")
    mb = mk_student(db, "mb@x.edu", "club_manager")
    mk_student(db, "s@x.edu")
    mk_student(db, "adm@x.edu", "admin")
    return mk_club(db, "A", ma), mk_club(db, "B", mb)


def test_meeting_crud_own_club_only(client, db_session):
    a, b = world(db_session)
    h = login(client, "ma@x.edu")
    r = client.post(f"/api/v1/clubs/{a.id}/meetings", json=M, headers=h)
    assert r.status_code == 201
    mid = r.json()["id"]
    assert client.post(f"/api/v1/clubs/{b.id}/meetings", json=M, headers=h).status_code == 403
    assert (
        client.patch(f"/api/v1/meetings/{mid}", json={"title": "Yeni başlık"}, headers=h).json()[
            "title"
        ]
        == "Yeni başlık"
    )
    hb = login(client, "mb@x.edu")
    assert (
        client.patch(f"/api/v1/meetings/{mid}", json={"title": "Hack"}, headers=hb).status_code
        == 403
    )
    assert client.delete(f"/api/v1/meetings/{mid}", headers=hb).status_code == 403
    ha = login(client, "ma@x.edu")
    assert client.delete(f"/api/v1/meetings/{mid}", headers=ha).status_code == 204


def test_student_and_visitor_cannot_write_meetings(client, db_session):
    a, _ = world(db_session)
    assert client.post(f"/api/v1/clubs/{a.id}/meetings", json=M).status_code == 401
    h = login(client, "s@x.edu")
    assert client.post(f"/api/v1/clubs/{a.id}/meetings", json=M, headers=h).status_code == 403


def test_private_meeting_hidden_from_visitor_fr35(client, db_session):
    a, _ = world(db_session)
    h = login(client, "ma@x.edu")
    client.post(f"/api/v1/clubs/{a.id}/meetings", json=M, headers=h)
    client.post(
        f"/api/v1/clubs/{a.id}/meetings",
        json={**M, "title": "Gizli", "is_public": False},
        headers=h,
    )
    assert len(client.get(f"/api/v1/clubs/{a.id}/meetings").json()) == 2  # yönetici hepsini görür
    client.cookies.clear()
    pub = client.get(f"/api/v1/clubs/{a.id}/meetings").json()
    assert [m["title"] for m in pub] == ["Haftalık toplantı"]
    login(client, "mb@x.edu")  # başka kulüp yöneticisi de gizliyi görmez
    assert len(client.get(f"/api/v1/clubs/{a.id}/meetings").json()) == 1


def test_meetings_unapproved_club_404_for_visitor(client, db_session):
    from app.modules.clubs.models import Club

    c = Club(name="Gizli", is_approved=False)
    db_session.add(c)
    db_session.commit()
    assert client.get(f"/api/v1/clubs/{c.id}/meetings").status_code == 404


# ---------- M16 proje ekipleri ----------
T = {
    "title": "Akıllı Tarım",
    "competition": "TEKNOFEST",
    "needed_roles": ["Backend", "Tasarım"],
    "needed_count": 2,
}


def team_world(db):
    for e in ("owner", "a", "b", "c"):
        mk_student(db, f"{e}@x.edu", name=e.capitalize())
    mk_student(db, "adm@x.edu", "admin")


def mk_team(client, db):
    h = login(client, "owner@x.edu")
    r = client.post("/api/v1/teams", json=T, headers=h)
    assert r.status_code == 201
    return r.json()["id"]


def join(client, who, tid, msg="Katılmak istiyorum"):
    h = login(client, who)
    return client.post(f"/api/v1/teams/{tid}/join", json={"message": msg}, headers=h)


def test_create_list_filters(client, db_session):
    team_world(db_session)
    mk_team(client, db_session)
    h = login(client, "a@x.edu")
    client.post(
        "/api/v1/teams",
        json={"title": "Dron", "competition": "TÜBİTAK", "needed_roles": ["Gömülü"]},
        headers=h,
    )
    client.cookies.clear()
    assert client.get("/api/v1/teams").json()["total"] == 2
    assert client.get("/api/v1/teams?competition=TEKNOFEST").json()["total"] == 1
    assert client.get("/api/v1/teams?role=backend").json()["total"] == 1
    assert client.get("/api/v1/teams?status=closed").json()["total"] == 0
    assert client.get("/api/v1/teams?competition=Yok").status_code == 422


def test_visitor_cannot_create_401(client, db_session):
    team_world(db_session)
    assert client.post("/api/v1/teams", json=T).status_code == 401


def test_tc29_owner_cannot_join_own_and_no_duplicate(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)
    assert join(client, "owner@x.edu", tid).status_code == 403
    assert join(client, "a@x.edu", tid).status_code == 201
    assert join(client, "a@x.edu", tid).status_code == 409


def test_join_notifies_owner(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)
    join(client, "a@x.edu", tid)
    n = db_session.scalar(select(Notification).where(Notification.type == "team_request"))
    assert n and n.body == "A ekibinize katılmak istiyor."


def test_requests_visible_only_to_owner(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)
    join(client, "a@x.edu", tid)
    login(client, "b@x.edu")
    assert client.get(f"/api/v1/teams/{tid}/requests").status_code == 403
    login(client, "owner@x.edu")
    r = client.get(f"/api/v1/teams/{tid}/requests").json()
    assert r[0]["student_name"] == "A" and r[0]["status"] == "pending"


def test_only_owner_decides(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)
    join(client, "a@x.edu", tid)
    rid = db_session.scalar(select(TeamJoinRequest.id))
    h = login(client, "b@x.edu")
    assert client.post(f"/api/v1/teams/requests/{rid}/approve", headers=h).status_code == 403
    h = login(client, "adm@x.edu")
    assert client.post(f"/api/v1/teams/requests/{rid}/approve", headers=h).status_code == 403
    h = login(client, "owner@x.edu")
    assert client.post(f"/api/v1/teams/requests/{rid}/approve", headers=h).json() == {
        "status": "approved"
    }
    assert client.post(f"/api/v1/teams/requests/{rid}/reject", headers=h).status_code == 409


def test_tc30_team_closes_when_full_and_rejects_more(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)  # needed_count=2
    for w in ("a", "b", "c"):
        join(client, f"{w}@x.edu", tid)
    ids = [r.id for r in db_session.scalars(select(TeamJoinRequest).order_by(TeamJoinRequest.id))]
    h = login(client, "owner@x.edu")
    assert client.post(f"/api/v1/teams/requests/{ids[0]}/approve", headers=h).status_code == 200
    assert client.get(f"/api/v1/teams/{tid}").json()["status"] == "open"
    assert client.post(f"/api/v1/teams/requests/{ids[1]}/approve", headers=h).status_code == 200
    assert client.get(f"/api/v1/teams/{tid}").json()["status"] == "closed"
    r = client.post(f"/api/v1/teams/requests/{ids[2]}/approve", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "team_full"
    h = login(client, "c@x.edu")
    assert client.post(f"/api/v1/teams/{tid}/join", json={}, headers=h).status_code == 409  # kapalı


def test_contact_info_only_for_owner_and_accepted(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)
    join(client, "a@x.edu", tid)
    join(client, "b@x.edu", tid)
    rid = db_session.scalar(
        select(TeamJoinRequest.id)
        .where(TeamJoinRequest.status == "pending")
        .order_by(TeamJoinRequest.id)
    )
    h = login(client, "owner@x.edu")
    client.post(f"/api/v1/teams/requests/{rid}/approve", headers=h)
    pub = client.get(f"/api/v1/teams/{tid}").json()  # sahip girişli
    assert pub["contact_email"] == "owner@x.edu" and pub["members"] == ["A"]
    login(client, "a@x.edu")  # kabul edilen
    assert client.get(f"/api/v1/teams/{tid}").json()["contact_email"] == "owner@x.edu"
    login(client, "b@x.edu")  # bekleyen
    d = client.get(f"/api/v1/teams/{tid}").json()
    assert d["contact_email"] is None and d["members"] is None and d["accepted_count"] == 1
    client.cookies.clear()
    assert client.get(f"/api/v1/teams/{tid}").json()["contact_email"] is None
    assert client.get("/api/v1/teams").json()["items"][0]["contact_email"] is None


def test_decision_notifies_applicant(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)
    join(client, "a@x.edu", tid)
    rid = db_session.scalar(select(TeamJoinRequest.id))
    h = login(client, "owner@x.edu")
    client.post(f"/api/v1/teams/requests/{rid}/reject", headers=h)
    n = db_session.scalar(select(Notification).where(Notification.type == "team_request_result"))
    assert n and "reddedildi" in n.title


def test_fr33_admin_removes_with_audit_owner_removes_without(client, db_session):
    team_world(db_session)
    tid = mk_team(client, db_session)
    h = login(client, "a@x.edu")
    assert client.delete(f"/api/v1/teams/{tid}", headers=h).status_code == 403
    h = login(client, "adm@x.edu")
    assert client.delete(f"/api/v1/teams/{tid}", headers=h).status_code == 204
    assert db_session.query(AuditLog).filter_by(action="team.remove").count() == 1
    tid2 = mk_team(client, db_session)
    h = login(client, "owner@x.edu")
    assert client.delete(f"/api/v1/teams/{tid2}", headers=h).status_code == 204
    assert db_session.query(AuditLog).filter_by(action="team.remove").count() == 1


def test_concurrent_approvals_never_exceed_needed_count(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/t.db")
    Base.metadata.create_all(engine)
    S = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with S() as db:
        owner = mk_student(db, "owner@x.edu")
        mk_student(db, "adm@x.edu", "admin")
        osid = db.scalar(select(Student.id).where(Student.user_id == owner.id))
        t = ProjectTeam(owner_id=osid, title="T", needed_count=2)
        db.add(t)
        db.flush()
        for i in range(5):
            u = mk_student(db, f"j{i}@x.edu")
            sid = db.scalar(select(Student.id).where(Student.user_id == u.id))
            db.add(TeamJoinRequest(team_id=t.id, student_id=sid))
        db.commit()
        rids = [r for r in db.scalars(select(TeamJoinRequest.id))]
        owner_id, tid = owner.id, t.id
    results = []

    def work(rid):
        with S() as db:
            from app.modules.auth.models import User

            try:
                ts.decide(db, db.get(User, owner_id), rid, True)
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(getattr(e, "code", repr(e)))

    th = [threading.Thread(target=work, args=(r,)) for r in rids]
    [x.start() for x in th]
    [x.join() for x in th]
    with S() as db:
        approved = db.query(TeamJoinRequest).filter_by(team_id=tid, status="approved").count()
        assert approved == 2 and results.count("ok") == 2 and results.count("team_full") == 3
        assert db.get(ProjectTeam, tid).status == "closed"
