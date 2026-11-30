from tests.conftest import login, mk_club, mk_student

REG = {"email": "a@x.edu", "password": "Passw0rd!x", "full_name": "Ayşe Yılmaz"}


def test_register_creates_student(client):
    r = client.post("/api/v1/auth/register", json=REG)
    assert r.status_code == 201 and r.json()["role"] == "student"
    h = login(client, "a@x.edu")
    me = client.get("/api/v1/users/me").json()
    assert me["full_name"] == "Ayşe Yılmaz" and me["department"] == "General"
    assert h["X-CSRF-Token"]


def test_register_duplicate_email_409(client):
    client.post("/api/v1/auth/register", json=REG)
    assert client.post("/api/v1/auth/register", json=REG).status_code == 409


def test_register_invalid_email_422(client):
    assert client.post("/api/v1/auth/register", json={**REG, "email": "x"}).status_code == 422


def test_tc01_wrong_password_401(client):
    client.post("/api/v1/auth/register", json=REG)
    r = client.post("/api/v1/auth/login", json={"email": "a@x.edu", "password": "wrongpass1"})
    assert r.status_code == 401
    assert "access_token" not in client.cookies


def test_me_requires_login(client):
    assert client.get("/api/v1/users/me").status_code == 401


def test_csrf_required_on_state_change(client):
    client.post("/api/v1/auth/register", json=REG)
    login(client, "a@x.edu")
    assert client.patch("/api/v1/users/me", json={"department": "CS"}).status_code == 403


def test_profile_update(client):
    client.post("/api/v1/auth/register", json=REG)
    h = login(client, "a@x.edu")
    r = client.patch("/api/v1/users/me", json={"department": "CS"}, headers=h)
    assert r.json()["department"] == "CS"


def test_tc24_bruteforce_lock(client):
    client.post("/api/v1/auth/register", json=REG)
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"email": "a@x.edu", "password": "badbadbad1"})
    r = client.post("/api/v1/auth/login", json={"email": "a@x.edu", "password": "Passw0rd!x"})
    assert r.status_code == 429


def test_logout_clears_session(client):
    client.post("/api/v1/auth/register", json=REG)
    h = login(client, "a@x.edu")
    assert client.post("/api/v1/auth/logout", headers=h).status_code == 204
    assert client.get("/api/v1/users/me").status_code == 401


def test_swagger_token_bearer_works_without_csrf(client):
    client.post("/api/v1/auth/register", json=REG)
    r = client.post("/api/v1/auth/token", data={"username": "a@x.edu", "password": "Passw0rd!x"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer"
    tok = r.json()["access_token"]
    client.cookies.clear()
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/v1/users/me", headers=h).json()["email"] == "a@x.edu"
    assert client.patch("/api/v1/users/me", json={"department": "CS"}, headers=h).status_code == 200


def test_token_endpoint_wrong_password_401_and_bad_bearer_401(client):
    client.post("/api/v1/auth/register", json=REG)
    assert (
        client.post(
            "/api/v1/auth/token", data={"username": "a@x.edu", "password": "yanlisparola"}
        ).status_code
        == 401
    )
    assert (
        client.get("/api/v1/users/me", headers={"Authorization": "Bearer abc"}).status_code == 401
    )


def test_token_endpoint_disabled_in_production(client, monkeypatch):
    from app.core.config import get_settings

    client.post("/api/v1/auth/register", json=REG)
    monkeypatch.setattr(get_settings(), "ENV", "production")
    assert (
        client.post(
            "/api/v1/auth/token", data={"username": "a@x.edu", "password": "Passw0rd!x"}
        ).status_code
        == 404
    )


def test_me_managed_club_id(client, db_session):
    """Kulüp yöneticisi /users/me'de yönettiği kulübü görür; öğrenci ve kulüpsüz yöneticide None."""
    manager = mk_student(db_session, "m@x.edu", role="club_manager", name="Yönetici")
    club = mk_club(db_session, "Robotik", manager=manager)
    mk_student(db_session, "s@x.edu")
    mk_student(db_session, "m2@x.edu", role="club_manager", name="Kulüpsüz")

    login(client, "m@x.edu")
    assert client.get("/api/v1/users/me").json()["managed_club_id"] == club.id

    client.cookies.clear()
    login(client, "s@x.edu")
    assert client.get("/api/v1/users/me").json()["managed_club_id"] is None

    client.cookies.clear()
    login(client, "m2@x.edu")
    assert client.get("/api/v1/users/me").json()["managed_club_id"] is None
