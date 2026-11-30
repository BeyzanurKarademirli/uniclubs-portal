from tests.conftest import login, mk_club, mk_student


def setup(db):
    mgr_a = mk_student(db, "ma@x.edu", "club_manager")
    mgr_b = mk_student(db, "mb@x.edu", "club_manager")
    a = mk_club(db, "A", mgr_a, is_core_team_recruiting=True)
    b = mk_club(db, "B", mgr_b)
    mk_student(db, "s@x.edu", name="Ali")
    return a, b


def test_join_creates_approved_membership_and_duplicate_409(client, db_session):
    a, _ = setup(db_session)
    h = login(client, "s@x.edu")
    assert client.post(f"/api/v1/clubs/{a.id}/join", headers=h).status_code == 201
    assert client.post(f"/api/v1/clubs/{a.id}/join", headers=h).status_code == 409


def test_join_requires_login_401(client, db_session):
    a, _ = setup(db_session)
    assert client.post(f"/api/v1/clubs/{a.id}/join").status_code == 401


def test_join_unapproved_club_404(client, db_session):
    from app.modules.clubs.models import Club

    setup(db_session)
    c = Club(name="Gizli", is_approved=False)
    db_session.add(c)
    db_session.commit()
    h = login(client, "s@x.edu")
    assert client.post(f"/api/v1/clubs/{c.id}/join", headers=h).status_code == 404


def test_leave_deletes_membership(client, db_session):
    a, _ = setup(db_session)
    h = login(client, "s@x.edu")
    client.post(f"/api/v1/clubs/{a.id}/join", headers=h)
    assert client.delete(f"/api/v1/clubs/{a.id}/membership", headers=h).status_code == 204
    assert client.delete(f"/api/v1/clubs/{a.id}/membership", headers=h).status_code == 404


def test_student_cannot_list_members_403(client, db_session):
    a, _ = setup(db_session)
    h = login(client, "s@x.edu")
    assert client.get(f"/api/v1/clubs/{a.id}/members", headers=h).status_code == 403


def test_manager_lists_own_not_other_club(client, db_session):
    a, b = setup(db_session)
    sh = login(client, "s@x.edu")
    client.post(f"/api/v1/clubs/{a.id}/join", headers=sh)
    login(client, "ma@x.edu")
    r = client.get(f"/api/v1/clubs/{a.id}/members")
    assert r.status_code == 200 and r.json()["items"][0]["full_name"] == "Ali"
    assert r.json()["total"] == 1 and r.json()["page"] == 1
    assert client.get(f"/api/v1/clubs/{b.id}/members").status_code == 403


def test_remove_member_own_club_only_and_audited(client, db_session):
    from app.modules.audit.models import AuditLog
    from app.modules.auth.models import Student

    a, b = setup(db_session)
    sid = db_session.query(Student).filter_by(email="s@x.edu").one().id
    sh = login(client, "s@x.edu")
    client.post(f"/api/v1/clubs/{a.id}/join", headers=sh)
    h = login(client, "mb@x.edu")
    assert client.delete(f"/api/v1/clubs/{a.id}/members/{sid}", headers=h).status_code == 403
    h = login(client, "ma@x.edu")
    assert client.delete(f"/api/v1/clubs/{a.id}/members/{sid}", headers=h).status_code == 204
    assert db_session.query(AuditLog).filter_by(action="member.remove").count() == 1


def test_core_team_flow_uc09(client, db_session):
    a, _ = setup(db_session)
    sh = login(client, "s@x.edu")
    r = client.post(
        f"/api/v1/clubs/{a.id}/core-team/apply", json={"department": "Design"}, headers=sh
    )
    assert r.status_code == 201
    aid = r.json()["id"]
    assert client.post(f"/api/v1/core-team/{aid}/approve", headers=sh).status_code == 403
    mh = login(client, "ma@x.edu")
    assert (
        client.post(f"/api/v1/core-team/{aid}/approve", headers=mh).json()["status"] == "approved"
    )
    assert client.post(f"/api/v1/core-team/{aid}/reject", headers=mh).status_code == 409


def test_core_team_invalid_dept_and_not_recruiting(client, db_session):
    a, b = setup(db_session)
    h = login(client, "s@x.edu")
    assert (
        client.post(
            f"/api/v1/clubs/{a.id}/core-team/apply", json={"department": "X"}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/clubs/{b.id}/core-team/apply", json={"department": "Design"}, headers=h
        ).status_code
        == 409
    )


def test_other_manager_cannot_decide_core_application(client, db_session):
    a, _ = setup(db_session)
    sh = login(client, "s@x.edu")
    aid = client.post(
        f"/api/v1/clubs/{a.id}/core-team/apply", json={"department": "Event"}, headers=sh
    ).json()["id"]
    bh = login(client, "mb@x.edu")
    assert client.post(f"/api/v1/core-team/{aid}/approve", headers=bh).status_code == 403


def test_core_applications_list_includes_student_name(client, db_session):
    a, _ = setup(db_session)
    sh = login(client, "s@x.edu")
    client.post(f"/api/v1/clubs/{a.id}/core-team/apply", json={"department": "Design"}, headers=sh)
    mh = login(client, "ma@x.edu")
    item = client.get(f"/api/v1/clubs/{a.id}/core-team/applications", headers=mh).json()["items"][0]
    assert item["student_name"] == "Ali"
    assert item["department"] == "Design" and item["status"] == "pending"
    assert item["applied_at"]
