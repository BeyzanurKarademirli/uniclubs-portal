from asyncio import sleep
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from typing import Annotated

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core import rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import current_user
from app.core.errors import AppError, ErrorResponse
from app.core.rate_limit import (
    RATE_LIMIT_RESPONSES,
    RateLimiter,
    chat_rate_user,
    check_chat_rate,
    check_message_rate,
)
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, create_access_token
from app.main import create_app
from app.modules.auth.models import User

MESSAGE = "/test/clubs/1/messages"
REPLY = "/test/messages/1/reply"
CHAT = "/test/chat"
PAYLOAD = {"text": "Merhaba"}
USER = Annotated[User, Depends(current_user)]
CHAT_USER = Annotated[User | None, Depends(chat_rate_user)]


class Input(BaseModel):
    text: str = Field(min_length=1)
    user_id: int | None = None


def _test_app(db_session):
    api = create_app()
    calls: list[str] = []

    def database():
        yield db_session

    api.dependency_overrides[get_db] = database

    def service(target: str, body: Input):
        calls.append(target)
        if body.text == "conflict":
            raise AppError(409, "test_conflict", "Test iş kuralı")
        return {"ok": True}

    @api.post("/test/clubs/{club_id}/messages", responses=RATE_LIMIT_RESPONSES)
    async def send(request: Request, club_id: int, body: Input, user: USER):
        await sleep(0)
        check_message_rate(request, user)
        return service(f"club:{club_id}", body)

    @api.post("/test/messages/{message_id}/reply", responses=RATE_LIMIT_RESPONSES)
    def reply(request: Request, message_id: int, body: Input, user: USER):
        check_message_rate(request, user)
        return service(f"reply:{message_id}", body)

    @api.post(CHAT, responses=RATE_LIMIT_RESPONSES)
    def chat(request: Request, body: Input, user: CHAT_USER):
        check_chat_rate(request, user)
        return service("chat", body)

    @api.get("/test/clubs/{club_id}/messages")
    def read(club_id: int):
        return {"club_id": club_id}

    return api, calls


@pytest.fixture
def demo(db_session):
    return _test_app(db_session)


@pytest.fixture
def time_control(monkeypatch):
    clock = SimpleNamespace(now=1_000.0)

    def read_time() -> float:
        return clock.now

    monkeypatch.setattr(rate_limit, "time", read_time)
    monkeypatch.setattr(rate_limit, "monotonic", read_time)
    return clock


def _bearer(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


def _assert_limited(response, retry_after=None):
    assert response.status_code == 429
    expected = {
        "code": "rate_limit_exceeded",
        "message": "Çok fazla istek gönderdiniz. Lütfen daha sonra tekrar deneyin.",
        "details": None,
    }
    assert response.json() == expected
    assert ErrorResponse.model_validate_json(response.content, strict=True).model_dump() == expected
    delay = int(response.headers["Retry-After"])
    assert 1 <= delay <= 60
    if retry_after is not None:
        assert delay == retry_after


def _assert_unavailable(response):
    assert response.status_code == 503
    expected = {
        "code": "rate_limiter_unavailable",
        "message": "İstek kotası şu anda denetlenemiyor.",
        "details": None,
    }
    assert response.json() == expected
    assert ErrorResponse.model_validate_json(response.content, strict=True).model_dump() == expected
    assert "Retry-After" not in response.headers


def test_message_targets_and_replies_share_only_the_verified_users_write_quota(demo, make_user):
    api, calls = demo
    sender = make_user("sender@x.edu")
    other = make_user("other@x.edu")
    with TestClient(api) as client:
        for path in (MESSAGE, "/test/clubs/2/messages", REPLY, "/test/messages/19/reply", MESSAGE):
            result = client.post(
                path, headers={**_bearer(sender), "X-User-Id": str(other.id)}, json=PAYLOAD
            )
            assert result.status_code == 200
        blocked = client.post(
            "/test/clubs/40/messages",
            headers={**_bearer(sender), "X-User-Id": "9000"},
            json={**PAYLOAD, "user_id": other.id},
        )
        _assert_limited(blocked)
        assert calls == ["club:1", "club:2", "reply:1", "reply:19", "club:1"]

        for _ in range(6):
            assert client.get(MESSAGE, headers=_bearer(sender)).status_code == 200
        assert client.post(REPLY, headers=_bearer(other), json=PAYLOAD).status_code == 200


def test_authenticated_chat_quota_is_independent_of_messaging_and_visitor_ip(demo, make_user):
    api, calls = demo
    user = make_user("chat@x.edu")
    with TestClient(api, client=("192.0.2.1", 5000)) as client:
        for _ in range(5):
            assert client.post(MESSAGE, headers=_bearer(user), json=PAYLOAD).status_code == 200
        _assert_limited(client.post(REPLY, headers=_bearer(user), json=PAYLOAD))

        for _ in range(10):
            assert client.post(CHAT, headers=_bearer(user), json=PAYLOAD).status_code == 200
        _assert_limited(client.post(CHAT, headers=_bearer(user), json=PAYLOAD))
        assert len(calls) == 15
        assert client.post(CHAT, json=PAYLOAD).status_code == 200


def test_anonymous_ip_buckets_normalize_aliases_and_ignore_untrusted_headers(demo):
    api, calls = demo
    with TestClient(api, client=("192.0.2.1", 5000)) as client:
        for value in range(10):
            assert (
                client.post(
                    CHAT,
                    json={**PAYLOAD, "user_id": value},
                    headers={"X-Forwarded-For": f"192.0.2.{value + 5}"},
                ).status_code
                == 200
            )
    with TestClient(api, client=("::ffff:c000:201", 6000)) as same:
        spoofed = {"X-Forwarded-For": "198.51.100.1", "X-Real-IP": "198.51.100.2"}
        _assert_limited(same.post(CHAT, json=PAYLOAD, headers=spoofed))
    with TestClient(api, client=("2001:db8::42", 7000)) as other:
        assert other.post(CHAT, json=PAYLOAD).status_code == 200
    assert calls == ["chat"] * 11


def test_missing_client_address_still_has_a_quota(demo):
    api, _ = demo

    async def without_client(scope, receive, send):
        await api({**scope, "client": None}, receive, send)

    with TestClient(without_client) as client:
        for _ in range(10):
            assert client.post(CHAT, json=PAYLOAD).status_code == 200
        _assert_limited(client.post(CHAT, json=PAYLOAD))


def test_invalid_session_or_csrf_never_falls_back_to_visitors(demo, make_user):
    api, calls = demo
    user = make_user("cookie@x.edu")
    with TestClient(api, client=("192.0.2.1", 5000)) as client:
        for authorization in ("Bearer invalid", "Basic invalid"):
            bad = client.post(CHAT, headers={"Authorization": authorization}, json=PAYLOAD)
            assert bad.status_code == 401 and bad.json()["code"] == "unauthenticated"
        client.cookies.set(ACCESS_COOKIE, "invalid")
        assert client.post(CHAT, json=PAYLOAD).status_code == 401

        client.cookies.set(ACCESS_COOKIE, create_access_token(user.id, user.role))
        client.cookies.set(CSRF_COOKIE, "csrf-cookie")
        bad = client.post(CHAT, headers={"X-CSRF-Token": "wrong"}, json=PAYLOAD)
        assert bad.status_code == 403 and bad.json()["code"] == "csrf_failed"
        assert client.post(MESSAGE, json=PAYLOAD).status_code == 403
        assert calls == []
        valid = client.post(CHAT, headers={"X-CSRF-Token": "csrf-cookie"}, json=PAYLOAD)
        assert valid.status_code == 200

        client.cookies.clear()
        for _ in range(9):
            assert client.post(CHAT, headers=_bearer(user), json=PAYLOAD).status_code == 200
        _assert_limited(client.post(CHAT, headers=_bearer(user), json=PAYLOAD))
        for _ in range(10):
            assert client.post(CHAT, json=PAYLOAD).status_code == 200
        _assert_limited(client.post(CHAT, json=PAYLOAD))

    api.dependency_overrides[chat_rate_user] = lambda: None
    with TestClient(api) as client:
        rejected = client.post(CHAT, headers={"Authorization": "Bearer invalid"}, json=PAYLOAD)
        assert rejected.status_code == 401 and rejected.json()["code"] == "unauthenticated"
    assert calls == ["chat"] * 20


def test_moving_window_boundary_and_retry_after(demo, make_user, time_control):
    api, _ = demo
    headers = _bearer(make_user("window@x.edu"))
    with TestClient(api) as client:
        assert client.post(MESSAGE, headers=headers, json=PAYLOAD).status_code == 200
        time_control.now = 1_030.0
        for _ in range(4):
            assert client.post(REPLY, headers=headers, json=PAYLOAD).status_code == 200
        _assert_limited(client.post(REPLY, headers=headers, json=PAYLOAD), retry_after=30)
        time_control.now = 1_059.75
        _assert_limited(client.post(REPLY, headers=headers, json=PAYLOAD), retry_after=1)
        time_control.now = 1_060.0
        assert client.post(MESSAGE, headers=headers, json=PAYLOAD).status_code == 200
        _assert_limited(client.post(MESSAGE, headers=headers, json=PAYLOAD), retry_after=30)


def test_retry_after_ignores_wall_clock_adjustments(demo, make_user, monkeypatch, time_control):
    api, _ = demo
    user = make_user("clock@x.edu")
    headers = _bearer(user)
    epoch = 1_700_000_000
    monkeypatch.setattr(rate_limit, "time", lambda: epoch + time_control.now)
    with TestClient(api) as client:
        for _ in range(5):
            assert client.post(MESSAGE, headers=headers, json=PAYLOAD).status_code == 200
        time_control.now = 1_017.25
        strategy = api.state.rate_limits._strategies[rate_limit.MESSAGE_WRITE.scope]
        stats = strategy.get_window_stats(rate_limit.MESSAGE_WRITE.limit, f"user:{user.id}")
        assert stats.reset_time == epoch + 1_060.0
        assert stats.remaining == 0
        wall_times = iter((epoch + 1_017.25, epoch + 100_000))
        monkeypatch.setattr(rate_limit, "time", lambda: next(wall_times))
        _assert_limited(client.post(REPLY, headers=headers, json=PAYLOAD), retry_after=43)


def test_validation_does_not_charge_but_a_service_failure_does(demo, make_user):
    api, calls = demo
    headers = _bearer(make_user("validation@x.edu"))
    with TestClient(api) as client:
        for _ in range(6):
            assert client.post(MESSAGE, headers=headers, json={"text": ""}).status_code == 422
        assert calls == []
        for _ in range(5):
            response = client.post(MESSAGE, headers=headers, json={"text": "conflict"})
            assert response.status_code == 409
        _assert_limited(client.post(MESSAGE, headers=headers, json=PAYLOAD))
    assert calls == ["club:1"] * 5


def test_concurrent_chat_requests_do_not_exceed_quota(demo):
    api, calls = demo
    barrier = Barrier(20, timeout=30)

    with TestClient(api, client=("192.0.2.1", 5000)) as client:

        def post(_index):
            barrier.wait()
            return client.post(CHAT, json=PAYLOAD).status_code

        with ThreadPoolExecutor(max_workers=20) as executor:
            results = list(executor.map(post, range(20)))

    assert sorted(results) == [200] * 10 + [429] * 10
    assert calls == ["chat"] * 10


@pytest.mark.parametrize(
    "paths", [(MESSAGE,), (REPLY,), (MESSAGE, REPLY)], ids=["async", "sync", "mixed"]
)
def test_concurrent_message_requests_share_exactly_five_admissions(demo, make_user, paths):
    api, calls = demo
    user = make_user("concurrent@x.edu")
    api.dependency_overrides[current_user] = lambda: user
    barrier = Barrier(12, timeout=30)

    with TestClient(api) as client:

        def post(index):
            barrier.wait()
            return client.post(paths[index % len(paths)], json=PAYLOAD).status_code

        with ThreadPoolExecutor(max_workers=12) as executor:
            results = list(executor.map(post, range(12)))

    assert sorted(results) == [200] * 5 + [429] * 7
    assert len(calls) == 5


def test_capacity_refuses_new_keys_and_releases_expired_slots(demo, make_user, time_control):
    api, calls = demo
    api.state.rate_limits = RateLimiter(max_active_keys=1)
    with (
        TestClient(api, client=("192.0.2.1", 5000)) as existing,
        TestClient(api, client=("192.0.2.2", 5000)) as new,
    ):
        assert existing.post(CHAT, json=PAYLOAD).status_code == 200
        _assert_unavailable(new.post(CHAT, json=PAYLOAD))
        assert (
            new.post(CHAT, headers=_bearer(make_user("slot@x.edu")), json=PAYLOAD).status_code
            == 200
        )
        assert calls == ["chat", "chat"]
        for _ in range(9):
            assert existing.post(CHAT, json=PAYLOAD).status_code == 200
        time_control.now = 1_059.75
        _assert_limited(existing.post(CHAT, json=PAYLOAD), retry_after=1)
        _assert_unavailable(new.post(CHAT, json=PAYLOAD))
        assert calls == ["chat"] * 11
        time_control.now = 1_060.0
        assert new.post(CHAT, json=PAYLOAD).status_code == 200


def test_storage_failure_stops_the_service(demo, monkeypatch):
    api, calls = demo

    def offline(*_args, **_kwargs):
        raise RuntimeError("private store failure")

    monkeypatch.setattr(
        api.state.rate_limits._strategies[rate_limit.CHAT_VISITOR.scope], "hit", offline
    )
    with TestClient(api) as client:
        response = client.post(CHAT, json=PAYLOAD)
    _assert_unavailable(response)
    assert calls == []


def test_create_app_isolates_counters_and_existing_routes_remain_unlimited(demo, db_session):
    api, _ = demo
    other, other_calls = _test_app(db_session)
    with TestClient(api, client=("192.0.2.10", 5000)) as first:
        for _ in range(10):
            assert first.post(CHAT, json=PAYLOAD).status_code == 200
        _assert_limited(first.post(CHAT, json=PAYLOAD))
        for _ in range(12):
            assert first.get("/api/health").status_code == 200
    with TestClient(other, client=("192.0.2.10", 5000)) as second:
        assert second.post(CHAT, json=PAYLOAD).status_code == 200
    assert other_calls == ["chat"]


def test_limiter_errors_preserve_security_headers_and_cors(monkeypatch, db_session):
    origin = "https://frontend.example"
    monkeypatch.setattr(get_settings(), "ALLOWED_ORIGINS", origin)
    api, calls = _test_app(db_session)
    api.state.rate_limits = RateLimiter(max_active_keys=1)
    headers = {"Origin": origin}
    with (
        TestClient(api, client=("192.0.2.1", 5000)) as existing,
        TestClient(api, client=("192.0.2.2", 5000)) as new,
    ):
        for _ in range(10):
            assert existing.post(CHAT, headers=headers, json=PAYLOAD).status_code == 200
        limited = existing.post(CHAT, headers=headers, json=PAYLOAD)
        unavailable = new.post(CHAT, headers=headers, json=PAYLOAD)

    _assert_limited(limited)
    _assert_unavailable(unavailable)
    for response in (limited, unavailable):
        assert response.headers["Access-Control-Allow-Origin"] == origin
        assert response.headers["Access-Control-Allow-Credentials"] == "true"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert calls == ["chat"] * 10


def test_rate_limit_response_documentation_is_reusable_and_opt_in(demo):
    api, _ = demo
    schema = api.openapi()
    responses = schema["paths"][CHAT]["post"]["responses"]
    for status in ("401", "403", "429", "503"):
        assert responses[status]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }
    assert responses["429"]["headers"]["Retry-After"]["schema"] == {
        "type": "integer",
        "minimum": 1,
    }
    production = create_app().openapi()
    assert CHAT not in production["paths"]
    assert "429" not in production["paths"]["/api/v1/auth/login"]["post"]["responses"]
