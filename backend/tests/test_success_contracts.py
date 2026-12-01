from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.attendance.service import CLOSE_GRACE_MIN
from app.modules.certificates.models import Certificate
from app.modules.events.service import start_of
from tests.conftest import login, mk_club, mk_student
from tests.test_attendance_certs_ratings import register, sid
from tests.test_attendance_certs_ratings import world as attendance_world
from tests.test_meetings_teams import join, mk_team, team_world
from tests.test_registrations import reg
from tests.test_registrations import world as registration_world


@pytest.fixture()
def openapi(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    return response.json()


def _documented_response(openapi, path, method, status):
    return openapi["paths"][f"/api/v1{path}"][method]["responses"][str(status)]


def _matches_field(value, field):
    """Test edilen şemalarda kullanılan ilkel tipleri, sabitleri ve null birleşimini karşılaştır."""
    if "anyOf" in field:
        return any(_matches_field(value, option) for option in field["anyOf"])
    wire_types = {"string": str, "integer": int, "boolean": bool, "null": type(None)}
    return type(value) is wire_types[field["type"]] and (
        "const" not in field or value == field["const"]
    )


def _assert_json(response, openapi, path, status):
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    documented = _documented_response(openapi, path, response.request.method.lower(), status)
    schema = documented["content"]["application/json"]["schema"]
    if "$ref" in schema:
        schema = openapi["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
    body = response.json()
    assert schema["type"] == "object"
    assert schema["properties"] and body.keys() == schema["properties"].keys()
    assert body.keys() == set(schema["required"])
    for name, field in schema["properties"].items():
        assert _matches_field(body[name], field), (path, name, field)
    return body


def _assert_binary(response, openapi, path, mime, signature):
    documented = _documented_response(openapi, path, "get", 200)
    assert documented["content"] == {mime: {}}
    assert response.status_code == 200
    assert response.headers["content-type"] == mime
    assert response.content.startswith(signature)
    return documented


def test_swagger_token_and_club_membership_contract(client, db_session, openapi):
    mk_student(db_session, "member@x.edu")
    club = mk_club(db_session)
    join_path = f"/api/v1/clubs/{club.id}/join"
    assert client.post(join_path).status_code == 401
    assert client.get("/docs").status_code == 200
    password_flow = openapi["components"]["securitySchemes"]["OAuth2PasswordBearer"]
    assert password_flow["flows"]["password"]["tokenUrl"] == "/api/v1/auth/token"
    response = client.post(
        "/api/v1/auth/token", data={"username": "member@x.edu", "password": "Passw0rd!x"}
    )
    token = _assert_json(response, openapi, "/auth/token", 200)
    assert token["token_type"] == "bearer" and token["access_token"]
    assert "set-cookie" not in response.headers
    bearer = {"Authorization": f"Bearer {token['access_token']}"}

    response = client.post(join_path, headers=bearer)
    assert _assert_json(response, openapi, "/clubs/{club_id}/join", 201) == {"status": "approved"}

    cookie_csrf = login(client, "member@x.edu")
    leave_path = f"/api/v1/clubs/{club.id}/membership"
    rejected = client.delete(leave_path)
    assert rejected.status_code == 403 and rejected.json()["code"] == "csrf_failed"
    left = client.delete(leave_path, headers=cookie_csrf)
    assert left.status_code == 204 and left.content == b""
    assert "content" not in _documented_response(
        openapi, "/clubs/{club_id}/membership", "delete", 204
    )


def test_attendance_and_binary_contracts(client, db_session, openapi, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "ATTENDANCE_TOKEN_TTL", 180)
    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    event, students = attendance_world(db_session)
    register(db_session, event, students["ali"])
    route = f"/api/v1/events/{event.id}"
    path = "/events/{event_id}"
    qr = client.get(f"{route}/qr.png")
    _assert_binary(qr, openapi, f"{path}/qr.png", "image/png", b"\x89PNG\r\n\x1a\n")

    manager = login(client, "m@x.edu")
    opened = client.post(f"{route}/attendance/open", headers=manager)
    local_end = start_of(event) + timedelta(minutes=event.duration_minutes + CLOSE_GRACE_MIN)
    assert _assert_json(opened, openapi, f"{path}/attendance/open", 200) == {
        "open_until": local_end.isoformat()
    }
    token_response = client.get(f"{route}/attendance/token")
    token = _assert_json(token_response, openapi, f"{path}/attendance/token", 200)
    assert token["token"] and token["expires_in"] == 180 and token["refresh_every"] == 60

    student = login(client, "ali@x.edu")
    assert client.get(f"{route}/attendance/token").status_code == 403
    before_check_in = utcnow()
    checked = client.post(f"{route}/check-in", json={"token": token["token"]}, headers=student)
    check_in = _assert_json(checked, openapi, f"{path}/check-in", 200)
    assert check_in["attended"] is True
    assert before_check_in <= datetime.fromisoformat(check_in["attended_at"]) <= utcnow()

    manager = login(client, "m@x.edu")
    mark_route = f"{route}/attendance/{sid(db_session, students['ali'])}"
    mark_path = f"{path}/attendance/{{student_id}}"
    absent = client.patch(mark_route, json={"attended": False}, headers=manager)
    assert _assert_json(absent, openapi, mark_path, 200) == {"attended": False, "attended_at": None}
    before_mark = utcnow()
    present = client.patch(mark_route, json={"attended": True}, headers=manager)
    marked = _assert_json(present, openapi, mark_path, 200)
    assert marked["attended"] is True
    assert before_mark <= datetime.fromisoformat(marked["attended_at"]) <= utcnow()

    for count in (1, 0):
        closed = client.post(f"{route}/attendance/close", headers=manager)
        assert _assert_json(closed, openapi, f"{path}/attendance/close", 200) == {
            "certificates_issued": count
        }

    code = db_session.scalars(select(Certificate.code)).one()
    pdf_route = f"/api/v1/certificates/{code}/pdf"
    client.cookies.clear()
    assert client.get(pdf_route).status_code == 401
    login(client, "veli@x.edu")
    assert client.get(pdf_route).status_code == 403
    login(client, "ali@x.edu")
    pdf = client.get(pdf_route)
    documented = _assert_binary(
        pdf, openapi, "/certificates/{code}/pdf", "application/pdf", b"%PDF-"
    )
    assert documented["headers"]["Content-Disposition"]["schema"] == {"type": "string"}
    assert pdf.headers["content-disposition"] == f'attachment; filename="sertifika-{code[:8]}.pdf"'


def test_team_join_decisions_and_pagination_contract(client, db_session, openapi):
    team_world(db_session)
    team_id = mk_team(client, db_session)
    path = "/teams/{team_id}/join"
    for email in ("a@x.edu", "b@x.edu"):
        applied = join(client, email, team_id)
        assert _assert_json(applied, openapi, path, 201) == {"status": "pending"}

    requests_route = f"/api/v1/teams/{team_id}/requests"
    assert client.get(requests_route).status_code == 403
    owner = login(client, "owner@x.edu")
    request_ids = []
    for page_num in (1, 2):
        response = client.get(requests_route, params={"page": page_num, "size": 1})
        assert response.status_code == 200
        page = response.json()
        assert set(page) == {"items", "total", "page", "size"}
        assert (page["total"], page["page"], page["size"], len(page["items"])) == (
            2,
            page_num,
            1,
            1,
        )
        request_ids.append(page["items"][0]["id"])
    assert request_ids[0] != request_ids[1]

    for request_id, decision, status in zip(
        request_ids, ("approve", "reject"), ("approved", "rejected"), strict=True
    ):
        response = client.post(f"/api/v1/teams/requests/{request_id}/{decision}", headers=owner)
        assert _assert_json(
            response, openapi, f"/teams/requests/{{request_id}}/{decision}", 200
        ) == {"status": status}


def test_registration_201_and_202_contract(client, db_session, openapi):
    _, event = registration_world(db_session, n=2, cap=1)
    path = "/events/{event_id}/registrations"
    for who, status, state, position in (
        ("s0@x.edu", 201, "registered", None),
        ("s1@x.edu", 202, "waiting", 1),
    ):
        response, _ = reg(client, who, event.id)
        assert response.status_code == status
        assert response.json() == {
            "event_id": event.id,
            "status": state,
            "attended": False,
            "position": position,
        }
        schema = _documented_response(openapi, path, "post", status)["content"]["application/json"]
        assert schema["schema"] == {"$ref": "#/components/schemas/RegOut"}
