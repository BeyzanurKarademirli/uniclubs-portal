from fastapi import APIRouter, Depends, FastAPI

from app.core.deps import require_role
from app.core.errors import ErrorResponse
from app.core.openapi import ErrorContractFastAPI
from app.main import create_app
from tests.conftest import login, mk_student

PROFILE = "/api/v1/users/me"
LOGIN = "/api/v1/auth/login"
TOKEN = "/api/v1/auth/token"
LOGOUT = "/api/v1/auth/logout"
ADMIN = "/api/v1/admin/stats"
CLUBS = "/api/v1/clubs"
BEARER = {"OAuth2PasswordBearer": []}
SESSION = {"SessionCookie": []}
SESSION_WRITE = {"SessionCookie": [], "SessionCsrfCookie": [], "CsrfHeader": []}
ERROR_REF = {"$ref": "#/components/schemas/ErrorResponse"}


def test_security_requirements_are_declared_in_alternatives():
    document = create_app().openapi()
    paths = document["paths"]
    schemes = document["components"]["securitySchemes"]
    assert schemes["OAuth2PasswordBearer"] == {
        "type": "oauth2",
        "flows": {"password": {"scopes": {}, "tokenUrl": TOKEN}},
    }
    assert {
        key: (scheme["type"], scheme["in"], scheme["name"])
        for key, scheme in schemes.items()
        if key != "OAuth2PasswordBearer"
    } == {
        "SessionCookie": ("apiKey", "cookie", "access_token"),
        "SessionCsrfCookie": ("apiKey", "cookie", "csrf_token"),
        "CsrfHeader": ("apiKey", "header", "X-CSRF-Token"),
        "VisitorChatCsrfCookie": ("apiKey", "cookie", "chat_csrf"),
    }
    assert paths[PROFILE]["get"]["security"] == [BEARER, SESSION]
    assert paths[PROFILE]["patch"]["security"] == [BEARER, SESSION_WRITE]
    assert paths[PROFILE]["delete"]["security"] == [BEARER, SESSION_WRITE]
    assert paths[CLUBS]["get"]["security"] == [BEARER, SESSION, {}]
    assert paths[CLUBS]["post"]["security"] == [BEARER, SESSION_WRITE]
    assert paths[LOGOUT]["post"]["security"] == [BEARER, SESSION_WRITE, {}]
    assert "401" not in paths[LOGOUT]["post"]["responses"]
    # R4-X-014: geçerli oturumda CSRF'siz çıkış 403 (çerezler silinmez)
    assert "403" in paths[LOGOUT]["post"]["responses"]
    for path, method in (
        (LOGIN, "post"),
        (TOKEN, "post"),
        ("/api/v1/stats/home", "get"),
        ("/api/v1/chat/csrf", "post"),
    ):
        assert "security" not in paths[path][method]
    requirements = [
        name
        for item in paths.values()
        for operation in item.values()
        for requirement in operation.get("security", [])
        for name in requirement
    ]
    assert set(requirements) == schemes.keys()


def test_auth_and_csrf_error_metadata_agree_with_requests(client, db_session):
    email = "metadata@x.edu"
    mk_student(db_session, email)
    paths = client.get("/openapi.json").json()["paths"]

    def error(response, path, method, status, code):
        assert response.status_code == status
        assert ErrorResponse.model_validate_json(response.content, strict=True).code == code
        documented = paths[path][method]["responses"][str(status)]
        assert documented["content"]["application/json"]["schema"] == ERROR_REF

    assert client.get(CLUBS).status_code == 200
    error(client.get(PROFILE), PROFILE, "get", 401, "unauthenticated")
    invalid = {"email": email, "password": "wrong-password"}
    error(client.post(LOGIN, json=invalid), LOGIN, "post", 401, "invalid_credentials")
    bad_form = {"username": email, "password": "wrong-password"}
    error(client.post(TOKEN, data=bad_form), TOKEN, "post", 401, "invalid_credentials")
    csrf = login(client, email)
    assert client.get(PROFILE).status_code == 200
    assert "403" not in paths[PROFILE]["get"]["responses"]
    error(client.get(ADMIN), ADMIN, "get", 403, "forbidden")
    value = {"full_name": "API Metadata"}
    error(client.patch(PROFILE, json=value), PROFILE, "patch", 403, "csrf_failed")
    assert client.patch(PROFILE, json=value, headers=csrf).status_code == 200

    client.cookies.clear()
    assert client.post(LOGOUT).status_code == 204
    form = {"username": email, "password": "Passw0rd!x"}
    response = client.post(TOKEN, data=form)
    assert response.status_code == 200
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.patch(PROFILE, json=value, headers=headers).status_code == 200


def test_nested_router_role_errors_have_shared_schema_without_request_validation():
    app = ErrorContractFastAPI()
    router = APIRouter()

    @router.get("/protected")
    def protected():
        return {}

    app.include_router(router, prefix="/api", dependencies=[Depends(require_role("admin"))])
    document = app.openapi()
    get = document["paths"]["/api/protected"]["get"]
    assert get["security"] == [BEARER, SESSION]
    assert set(get["responses"]) == {"200", "401", "403"}
    for status in ("401", "403"):
        assert get["responses"][status]["content"]["application/json"]["schema"] == ERROR_REF
    assert document["components"]["schemas"]["ErrorResponse"] == ErrorResponse.model_json_schema()


def test_existing_success_and_explicit_error_contracts_are_preserved():
    raw = FastAPI.openapi(create_app())["paths"]
    actual = create_app().openapi()["paths"]
    assert raw.keys() == actual.keys()
    for path, item in raw.items():
        assert item.keys() == actual[path].keys()
        for method, operation in item.items():
            for status, response in operation["responses"].items():
                if status.startswith(("2", "3")) or (
                    status in {"401", "403"} and "content" in response
                ):
                    assert actual[path][method]["responses"][status] == response
