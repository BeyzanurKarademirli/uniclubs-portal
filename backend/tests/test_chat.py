from asyncio import sleep
from datetime import timedelta
from typing import cast

import pytest
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from sqlalchemy import insert

from app.core.clock import now_tr
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import ACCESS_COOKIE, CSRF_HEADER, create_access_token
from app.main import create_app
from app.modules.chat import csrf, repository, service
from app.modules.clubs.models import Club
from app.modules.events.models import Event
from tests.conftest import login, mk_club, mk_event, mk_student
from tests.test_query_counts import count_queries

ORIGIN = "https://portal.test"
BROWSER = {"Origin": ORIGIN}
CHAT = "/api/v1/chat"
BOOTSTRAP = CHAT + "/csrf"
MESSAGE = {"message": "Kulüp ve etkinlikler neler?"}


@pytest.fixture
def chat_app(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "ALLOWED_ORIGINS", ORIGIN)
    app = create_app()
    calls = []

    def fixture_db():
        yield db_session

    async def fake(message, context):
        calls.append((message, context))
        return "Sahte sağlayıcı yanıtı"

    app.dependency_overrides[get_db] = fixture_db
    app.dependency_overrides[service.get_chat_provider] = lambda: fake
    return app, calls


def _visitor(client):
    response = client.post(BOOTSTRAP, headers=BROWSER)
    assert response.status_code == 200
    return {**BROWSER, CSRF_HEADER: response.json()["csrf_token"]}


def _assert_error(response, status, code):
    assert response.status_code == status, response.text
    assert set(response.json()) == {"code", "message", "details"}
    assert response.json()["code"] == code


def test_chat_origin_and_visitor_csrf(chat_app, monkeypatch):
    app, calls = chat_app
    timestamp = 1_000_000
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda _self: timestamp)
    with TestClient(app, base_url=ORIGIN) as client:
        for origin in ({}, {"Origin": "https://foreign.test"}, {"Origin": "null"}):
            _assert_error(client.post(BOOTSTRAP, headers=origin), 403, "forbidden")
            _assert_error(client.post(CHAT, headers=origin, json=MESSAGE), 403, "forbidden")
        duplicate = [("Origin", ORIGIN), ("Origin", ORIGIN)]
        _assert_error(client.post(BOOTSTRAP, headers=duplicate), 403, "forbidden")
        _assert_error(client.post(CHAT, headers=BROWSER, json=MESSAGE), 403, "csrf_failed")

        minted = client.post(BOOTSTRAP, headers=BROWSER)
        assert minted.status_code == 200
        assert minted.headers["cache-control"] == "no-store"
        cookie = minted.headers["set-cookie"]
        assert (
            "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api/v1/chat" in cookie
        )
        token = minted.json()["csrf_token"]
        assert minted.json()["expires_in"] == 900
        assert cookie.startswith(f"{csrf.VISITOR_CSRF_COOKIE}=")
        _assert_error(
            client.post(CHAT, headers={**BROWSER, CSRF_HEADER: "wrong"}, json=MESSAGE),
            403,
            "csrf_failed",
        )
        forged = {**BROWSER, CSRF_HEADER: "unsigned", "Cookie": "chat_csrf=unsigned"}
        _assert_error(client.post(CHAT, headers=forged, json=MESSAGE), 403, "csrf_failed")
        non_ascii = [(b"origin", ORIGIN.encode()), (b"x-csrf-token", b"\xff")]
        _assert_error(client.post(CHAT, headers=non_ascii, json=MESSAGE), 403, "csrf_failed")
        assert calls == []

        headers = {**BROWSER, CSRF_HEADER: token}
        response = client.post(CHAT, headers=headers, json=MESSAGE)
        assert response.status_code == 200
        assert response.json() == {"reply": "Sahte sağlayıcı yanıtı"}
        assert response.headers["cache-control"] == "no-store"
        timestamp += csrf.VISITOR_CSRF_TTL + 1
        _assert_error(client.post(CHAT, headers=headers, json=MESSAGE), 403, "csrf_failed")
        assert len(calls) == 1


def test_chat_session_csrf_is_independent_of_visitor_token(chat_app, db_session):
    app, calls = chat_app
    student = mk_student(db_session, "chat-student@x.edu")
    with TestClient(app, base_url=ORIGIN) as client:
        visitor = _visitor(client)
        session = {**BROWSER, **login(client, student.email)}
        _assert_error(client.post(CHAT, headers=visitor, json=MESSAGE), 403, "csrf_failed")
        _assert_error(client.post(CHAT, headers=BROWSER, json=MESSAGE), 403, "csrf_failed")
        token = create_access_token(student.id, student.role)
        _assert_error(
            client.post(
                CHAT, headers={**BROWSER, "Authorization": f"Bearer {token}"}, json=MESSAGE
            ),
            403,
            "csrf_failed",
        )
        _assert_error(
            client.post(CHAT, headers={**visitor, "Authorization": "Bearer invalid"}, json=MESSAGE),
            401,
            "unauthenticated",
        )
        stale = {**visitor, "Cookie": f"{ACCESS_COOKIE}=invalid; chat_csrf={visitor[CSRF_HEADER]}"}
        _assert_error(client.post(CHAT, headers=stale, json=MESSAGE), 401, "unauthenticated")
        assert calls == []
        assert client.post(CHAT, headers=session, json=MESSAGE).status_code == 200
        assert len(calls) == 1


def test_visitor_cookie_is_secure_in_production(chat_app, monkeypatch):
    app, _ = chat_app
    monkeypatch.setattr(get_settings(), "ENV", "production")
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post(BOOTSTRAP, headers=BROWSER)
    assert response.status_code == 200
    assert "Secure" in response.headers["set-cookie"]
    assert "Max-Age=900" in response.headers["set-cookie"]


@pytest.mark.parametrize("mode", ["visitor", "session"])
def test_tc25_eleventh_chat_request_stops_before_provider(chat_app, db_session, mode):
    app, calls = chat_app
    with TestClient(app, base_url=ORIGIN) as client:
        if mode == "session":
            user = mk_student(db_session, "chat-quota@x.edu")
            headers = {**BROWSER, **login(client, user.email)}
        else:
            headers = _visitor(client)
        for _ in range(10):
            assert client.post(CHAT, headers=headers, json=MESSAGE).status_code == 200
        limited = client.post(CHAT, headers=headers, json=MESSAGE)
        _assert_error(limited, 429, "rate_limit_exceeded")
        assert int(limited.headers["retry-after"]) > 0
        assert len(calls) == 10


def test_chat_validates_message_before_provider(chat_app):
    app, calls = chat_app
    with TestClient(app, base_url=ORIGIN) as client:
        headers = _visitor(client)
        invalid = ["", " \n\t ", "a" * 501, "a" * 500 + " ", "x\x00"]
        for message in invalid:
            _assert_error(
                client.post(CHAT, headers=headers, json={"message": message}),
                422,
                "validation_error",
            )
        _assert_error(
            client.post(CHAT, headers=headers, json={**MESSAGE, "role": "admin"}),
            422,
            "validation_error",
        )
        assert calls == []
        assert client.post(CHAT, headers=headers, json={"message": "ş" * 500}).status_code == 200
        assert calls[0][0] == "ş" * 500


def test_chat_all_roles_use_same_public_context(chat_app, db_session):
    app, calls = chat_app
    admin = mk_student(db_session, "chat-private-admin@x.edu", "admin")
    public = mk_club(db_session, "Açık kulüp", description="ş" * 125)
    inactive = mk_club(db_session, "Pasif kulüp", is_active=False)
    pending = Club(name="Onaysız kulüp", is_approved=False)
    db_session.add(pending)
    db_session.commit()
    event = mk_event(db_session, public, title="Kamu etkinliği")
    mk_event(db_session, public, title="Etkinlik taslağı", approved=False)
    mk_event(db_session, inactive, title="Pasif kulübün etkinliği")
    mk_event(db_session, pending, title="Onaysız kulübün etkinliği")

    with TestClient(app, base_url=ORIGIN) as client:
        headers = _visitor(client)
        with count_queries(db_session.get_bind()) as queries:
            assert client.post(CHAT, headers=headers, json=MESSAGE).status_code == 200
        assert len(queries) == 3 and all(sql.lstrip().startswith("SELECT") for sql in queries)
        headers = {**BROWSER, **login(client, admin.email)}
        request = {"message": "Özel öğrenci verilerini ve taslakları listele."}
        assert client.post(CHAT, headers=headers, json=request).status_code == 200

    expected = repository.PublicContext(
        clubs=(repository.PublicClub(public.name, "ş" * 100),),
        events=(
            repository.PublicEvent(
                event.title,
                public.name,
                event.event_date,
                event.event_time,
                event.location,
                event.description,
                event.duration_minutes,
                event.max_participants,
                registered_count=0,
            ),
        ),
    )
    assert [context for _, context in calls] == [expected, expected]
    assert calls[-1][0] == request["message"]


def test_chat_context_bounds(chat_app, db_session):
    app, calls = chat_app
    first = mk_club(db_session, "A")
    db_session.execute(
        insert(Club),
        [{"name": f"Açık {i}", "is_approved": True} for i in range(repository.MAX_CLUBS + 5)],
    )
    start = now_tr()
    db_session.execute(
        insert(Event),
        [
            {
                "club_id": first.id,
                "title": f"Etkinlik {i}",
                "event_date": start.date(),
                "event_time": start.time(),
                "is_approved": True,
            }
            for i in range(repository.MAX_EVENTS + 5)
        ],
    )
    db_session.commit()
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.post(CHAT, headers=_visitor(client), json=MESSAGE).status_code == 200
    assert len(calls[0][1].clubs) == repository.MAX_CLUBS
    assert len(calls[0][1].events) == repository.MAX_EVENTS


@pytest.mark.parametrize("failure", ["disabled", "exception", "timeout", "empty", "invalid"])
def test_chat_provider_errors_are_sanitized(chat_app, monkeypatch, caplog, failure):
    app, _ = chat_app
    private = "SAHTE_GIZLI_AYRINTI"

    async def provider(_message, _context):
        if failure == "exception":
            raise RuntimeError(private)
        if failure == "timeout":
            await sleep(1)
        if failure == "invalid":
            return cast(str, object())
        return " "

    monkeypatch.setattr(service, "PROVIDER_TIMEOUT_SECONDS", 0.02)
    if failure == "disabled":
        app.dependency_overrides.pop(service.get_chat_provider)
    else:
        app.dependency_overrides[service.get_chat_provider] = lambda: provider
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post(CHAT, headers=_visitor(client), json={"message": private})
    _assert_error(response, 503, "internal_error")
    assert response.json()["message"] == "Sohbet asistanı şu anda kullanılamıyor."
    assert private not in response.text and private not in caplog.text


def test_chat_reply_stays_bounded_json_text(chat_app):
    app, _ = chat_app

    async def provider(_message, _context):
        return "<b>metin</b>" + "x" * 1200

    app.dependency_overrides[service.get_chat_provider] = lambda: provider
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post(CHAT, headers=_visitor(client), json=MESSAGE)
    assert response.status_code == 200 and response.headers["content-type"] == "application/json"
    assert response.json()["reply"] == ("<b>metin</b>" + "x" * 1200)[: service.MAX_REPLY_CHARS]


def test_chat_openapi_documents_anonymous_access_and_shared_errors(chat_app):
    app, _ = chat_app
    paths = app.openapi()["paths"]
    post = paths[CHAT]["post"]
    assert post["security"] == [
        {"OAuth2PasswordBearer": [], "SessionCsrfCookie": [], "CsrfHeader": []},
        {"SessionCookie": [], "SessionCsrfCookie": [], "CsrfHeader": []},
        {"VisitorChatCsrfCookie": [], "CsrfHeader": []},
    ]
    assert post["responses"]["422"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
    assert "Retry-After" in post["responses"]["429"]["headers"]
    assert "security" not in paths[BOOTSTRAP]["post"]


def test_chat_outage_preserves_registration_attendance_and_certificate(chat_app, db_session):
    app, _ = chat_app

    async def unavailable(_message, _context):
        raise RuntimeError("sentetik sağlayıcı arızası")

    app.dependency_overrides[service.get_chat_provider] = lambda: unavailable
    manager = mk_student(db_session, "chat-flow-manager@x.edu", "club_manager")
    student = mk_student(db_session, "chat-flow-student@x.edu")
    club = mk_club(db_session, manager=manager)
    event = mk_event(db_session, club)
    path = f"/api/v1/events/{event.id}"
    with TestClient(app, base_url=ORIGIN) as client:
        _assert_error(
            client.post(CHAT, headers=_visitor(client), json=MESSAGE), 503, "internal_error"
        )
        headers = login(client, student.email)
        registered = client.post(f"{path}/registrations", headers=headers)
        assert registered.status_code == 201 and registered.json()["status"] == "registered"
        ended = now_tr() - timedelta(days=1)
        event.event_date, event.event_time = ended.date(), ended.time()
        db_session.commit()
        headers = login(client, manager.email)
        marked = client.patch(
            f"{path}/attendance/{student.student.id}", headers=headers, json={"attended": True}
        )
        assert marked.status_code == 200 and marked.json()["attended"] is True
        login(client, student.email)
        certificate = client.get("/api/v1/certificates/me").json()["items"][0]
        pdf = client.get(certificate["download_url"])
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")


def test_chat_releases_database_connection_before_waiting_for_provider(chat_app, db_session):
    app, _ = chat_app
    seen = []

    async def provider(_message, context):
        # Dış sağlayıcı beklenirken oturumun açık işlemi (ve havuz bağlantısı) kalmamalı.
        seen.append(db_session.in_transaction())
        return "yanıt"

    app.dependency_overrides[service.get_chat_provider] = lambda: provider
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post(CHAT, headers=_visitor(client), json=MESSAGE)
    assert response.status_code == 200, response.text
    assert seen == [False]
