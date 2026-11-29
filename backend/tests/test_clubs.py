from tests.conftest import login

NEW = {
    "name": "Robotik",
    "description": "Robot kulübü",
    "category": "Tech",
    "manager_email": "rob@x.edu",
    "manager_password": "Passw0rd!x",
}


def _create(client, h, **kw):
    return client.post("/api/v1/clubs", json={**NEW, **kw}, headers=h)


def test_admin_creates_approved_club_and_manager(client, as_admin):
    r = _create(client, as_admin)
    assert r.status_code == 201 and r.json()["is_approved"] is True
    assert client.get("/api/v1/clubs").json()["total"] == 1


def test_tc02_student_cannot_approve_403(client, as_admin, make_user):
    cid = _create(client, as_admin).json()["id"]
    client.post("/api/v1/auth/logout", headers=as_admin)
    make_user("s@x.edu")
    h = login(client, "s@x.edu")
    assert client.post(f"/api/v1/clubs/{cid}/approve", headers=h).status_code == 403


def test_tc03_visitor_approve_401(client):
    assert client.post("/api/v1/clubs/1/approve").status_code == 401


def test_student_cannot_create_club(client, make_user):
    make_user("s@x.edu")
    h = login(client, "s@x.edu")
    assert _create(client, h).status_code == 403


def test_duplicate_manager_email_409(client, as_admin):
    _create(client, as_admin)
    assert _create(client, as_admin, name="Başka").status_code == 409


def test_javascript_url_rejected_422(client, as_admin):
    assert _create(client, as_admin, website_url="javascript:alert(1)").status_code == 422


def test_filters_combine_and_empty(client, as_admin):
    _create(client, as_admin)
    _create(client, as_admin, name="Müzik", category="Art", manager_email="m@x.edu")
    assert client.get("/api/v1/clubs?category=Tech&q=rob").json()["total"] == 1
    assert client.get("/api/v1/clubs?category=Tech&q=müz").json()["total"] == 0


def test_manager_cannot_edit_other_club(client, as_admin):
    _create(client, as_admin)
    other = _create(client, as_admin, name="Müzik", manager_email="m@x.edu").json()["id"]
    client.post("/api/v1/auth/logout", headers=as_admin)
    h = login(client, "rob@x.edu")
    assert (
        client.patch(f"/api/v1/clubs/{other}", json={"description": "x"}, headers=h).status_code
        == 403
    )


def test_manager_edits_own_club(client, as_admin):
    cid = _create(client, as_admin).json()["id"]
    client.post("/api/v1/auth/logout", headers=as_admin)
    h = login(client, "rob@x.edu")
    r = client.patch(f"/api/v1/clubs/{cid}", json={"is_recruiting": True}, headers=h)
    assert r.status_code == 200 and r.json()["is_recruiting"] is True


def test_unapproved_club_hidden_from_visitors(client, as_admin, db_session):
    from app.modules.clubs.models import Club

    db_session.add(Club(name="Gizli", is_approved=False))
    db_session.commit()
    cid = db_session.query(Club).one().id
    client.post("/api/v1/auth/logout", headers=as_admin)
    assert client.get("/api/v1/clubs").json()["total"] == 0
    assert client.get(f"/api/v1/clubs/{cid}").status_code == 404


def test_delete_writes_audit(client, as_admin, db_session):
    from app.modules.audit.models import AuditLog

    cid = _create(client, as_admin).json()["id"]
    assert client.delete(f"/api/v1/clubs/{cid}", headers=as_admin).status_code == 204
    actions = {a.action for a in db_session.query(AuditLog)}
    assert {"club.create", "club.delete", "manager.assign"} <= actions


def test_manager_gets_student_profile_and_can_join_other_club(client, as_admin):
    _create(client, as_admin)
    other = _create(client, as_admin, name="Müzik", manager_email="m@x.edu").json()["id"]
    client.post("/api/v1/auth/logout", headers=as_admin)
    h = login(client, "rob@x.edu")
    assert client.get("/api/v1/users/me").json()["full_name"] == "Robotik Yöneticisi"
    assert client.post(f"/api/v1/clubs/{other}/join", headers=h).status_code == 201
