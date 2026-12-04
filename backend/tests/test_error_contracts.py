import json

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, create_model

from app.core.config import get_settings
from app.core.errors import AppError, ErrorResponse
from app.main import create_app
from cli.export_openapi import render
from tests.conftest import login
from tests.test_events import ev
from tests.test_registrations import world

ERROR_REF = "#/components/schemas/ErrorResponse"
FASTAPI_VALIDATION_REF = "#/components/schemas/HTTPValidationError"


def _assert_error(response, status, code, message, details=None):
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    expected = {"code": code, "message": message, "details": details}
    actual = response.json()
    assert actual == expected
    assert type(actual["details"]) is type(details)
    assert ErrorResponse.model_validate_json(response.content, strict=True).model_dump() == expected


def _assert_documented_422(openapi, path, method):
    responses = openapi["paths"][path][method]["responses"]
    assert responses["422"]["content"]["application/json"]["schema"] == {"$ref": ERROR_REF}
    schema = openapi["components"]["schemas"]["ErrorResponse"]
    assert schema["type"] == "object"
    assert set(schema["required"]) == schema["properties"].keys() == {"code", "message", "details"}
    assert (
        schema["properties"]["code"]["type"] == schema["properties"]["message"]["type"] == "string"
    )
    assert set(schema["properties"]["details"]) <= {"title", "description"}


def test_validation_and_domain_errors_match_same_documented_response(client, as_admin):
    path = "/api/v1/events"
    _assert_documented_422(client.get("/openapi.json").json(), path, "post")
    body = ev()
    invalid = client.post(path, headers=as_admin, json={**body, "max_participants": 0})
    _assert_error(
        invalid,
        422,
        "validation_error",
        "Geçersiz istek",
        [
            {
                "loc": ["body", "max_participants"],
                "msg": "Input should be greater than or equal to 1",
            }
        ],
    )
    missing_club = client.post(path, headers=as_admin, json=body)
    _assert_error(missing_club, 422, "club_required", "club_id gerekli")


def test_authentication_authorization_and_unknown_route_error_bodies(client, make_user):
    _assert_error(client.get("/api/v1/users/me"), 401, "unauthenticated", "Giriş gerekli")
    make_user("member@x.edu")
    login(client, "member@x.edu")
    _assert_error(client.get("/api/v1/admin/stats"), 403, "forbidden", "Bu işlem için yetkiniz yok")
    _assert_error(client.get("/api/v1/missing-route"), 404, "http_404", "Not Found")


def test_existing_event_conflict_preserves_list_details(client, db_session):
    _, existing = world(db_session, n=0)
    headers = login(client, "m@x.edu")
    response = client.post(
        "/api/v1/events",
        headers=headers,
        json=ev(event_date=existing.event_date.isoformat(), location=existing.location),
    )
    _assert_error(
        response,
        409,
        "event_conflict",
        "Aynı yer ve saatte başka etkinlik var; onaylayarak kaydedebilirsiniz",
        [{"id": existing.id, "title": existing.title}],
    )


def test_existing_login_lock_error_body(client, make_user, monkeypatch):
    monkeypatch.setattr(get_settings(), "LOGIN_MAX_ATTEMPTS", 1)
    make_user("locked@x.edu")
    path = "/api/v1/auth/login"
    credentials = {"email": "locked@x.edu", "password": "Passw0rd!x"}
    failed = client.post(path, json={**credentials, "password": "wrong-password"})
    _assert_error(failed, 401, "invalid_credentials", "E-posta veya parola hatalı")
    locked = client.post(path, json=credentials)
    _assert_error(locked, 429, "login_locked", "Çok fazla deneme. Daha sonra tekrar deneyin")


@pytest.mark.parametrize("details", [{"registered": 4}, "context", 4, 1.5, True])
def test_domain_error_preserves_json_value_details(details):
    app = create_app()

    @app.get("/test/domain-error")
    def domain_error(value: int):
        raise AppError(422, "domain_error", "İş kuralı ihlali", details)

    with TestClient(app) as client:
        response = client.get("/test/domain-error", params={"value": 1})
        _assert_error(response, 422, "domain_error", "İş kuralı ihlali", details)
        _assert_documented_422(app.openapi(), "/test/domain-error", "get")


def test_unexpected_exception_returns_generic_error_body():
    app = create_app()

    @app.get("/test/unexpected-error")
    def unexpected_error():
        raise RuntimeError("Private exception context for this test")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/test/unexpected-error")
    _assert_error(response, 500, "internal_error", "Beklenmeyen hata")


def test_openapi_changes_only_default_422_operation_schemas(monkeypatch):
    monkeypatch.setattr("app.core.openapi.document_security", lambda *_: [])
    original = FastAPI.openapi(create_app())
    documented = create_app().openapi()
    changed = 0
    for path_item in original["paths"].values():
        for operation in path_item.values():
            schema = (
                operation.get("responses", {})
                .get("422", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            if schema == {"$ref": FASTAPI_VALIDATION_REF}:
                schema["$ref"] = ERROR_REF
                changed += 1

    assert changed >= 77
    assert original["paths"] == documented["paths"]
    assert original["components"]["securitySchemes"] == documented["components"]["securitySchemes"]


def test_new_routes_get_default_contract_and_keep_explicit_responses():
    class CustomError(BaseModel):
        reason: str

    explicit_validation = {
        "description": "Validation Error",
        "content": {"application/json": {"schema": {"$ref": FASTAPI_VALIDATION_REF}}},
    }
    app = create_app()
    cached = app.openapi()
    router = APIRouter(prefix="/test")

    @router.post("/items")
    def items(values: list[int]):
        return values

    @router.get(
        "/custom-error",
        responses={
            422: {"model": CustomError, "description": "Custom"},
            429: {"model": ErrorResponse, "description": "Rate limited"},
        },
    )
    def custom_error(value: int):
        return value

    @router.get("/explicit-validation", responses={422: explicit_validation})
    def explicit_error(value: int):
        return value

    app.include_router(router)
    openapi = app.openapi()
    assert openapi is not cached
    assert app.openapi() is openapi
    _assert_documented_422(openapi, "/test/items", "post")
    custom = openapi["paths"]["/test/custom-error"]["get"]["responses"]
    assert custom["422"] == {
        "description": "Custom",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/CustomError"}}},
    }
    assert custom["429"] == {
        "description": "Rate limited",
        "content": {"application/json": {"schema": {"$ref": ERROR_REF}}},
    }
    assert (
        openapi["paths"]["/test/explicit-validation"]["get"]["responses"]["422"]
        == explicit_validation
    )
    schemas = openapi["components"]["schemas"]
    assert schemas["CustomError"]["properties"]["reason"]["type"] == "string"
    assert schemas["HTTPValidationError"]["properties"]["detail"]["items"] == {
        "$ref": "#/components/schemas/ValidationError"
    }
    assert "ValidationError" in schemas

    with TestClient(app) as client:
        invalid_item = client.post("/test/items", json=["invalid"])
    _assert_error(
        invalid_item,
        422,
        "validation_error",
        "Geçersiz istek",
        [
            {
                "loc": ["body", 0],
                "msg": "Input should be a valid integer, unable to parse string as an integer",
            }
        ],
    )


def test_openapi_cache_factory_live_endpoint_and_cli_agree():
    app = create_app()
    schema = app.openapi()
    assert app.openapi() is schema
    separate_schema = create_app().openapi()
    assert separate_schema is not schema
    assert separate_schema == schema
    with TestClient(app) as client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json() == json.loads(render()) == schema


def test_unrelated_error_model_with_same_name_keeps_explicit_contract():
    custom_model = create_model("ErrorResponse", reason=(str, ...))
    app = create_app()

    @app.get("/test/same-name", responses={422: {"model": custom_model}})
    def same_name(value: int):
        return value

    openapi = app.openapi()
    custom = openapi["paths"]["/test/same-name"]["get"]["responses"]["422"]
    assert custom["content"]["application/json"]["schema"] == {"$ref": ERROR_REF}
    default = openapi["paths"]["/api/v1/events"]["post"]["responses"]["422"]
    default_ref = default["content"]["application/json"]["schema"]["$ref"]
    assert default_ref != ERROR_REF
    schemas = openapi["components"]["schemas"]
    assert schemas["ErrorResponse"] == custom_model.model_json_schema()
    assert schemas[default_ref.rsplit("/", 1)[-1]] == ErrorResponse.model_json_schema()
