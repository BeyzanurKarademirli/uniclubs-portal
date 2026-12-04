import asyncio

import httpx
import pytest
from sqlalchemy.engine import URL
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.core.middleware import PostgreSQLAdmission
from app.main import create_app

PREFIX = "/api/v1"


@pytest.mark.parametrize(
    ("url", "enabled"),
    [(URL.create("postgresql+psycopg", database="fixture"), True), (URL.create("sqlite"), False)],
)
def test_admission_is_enabled_only_for_postgresql(monkeypatch, url, enabled):
    monkeypatch.setattr(get_settings(), "DATABASE_URL", url.render_as_string())
    app = create_app()
    assert any(item.cls is PostgreSQLAdmission for item in app.user_middleware) is enabled

    paths = app.openapi()["paths"]
    busy = paths[f"{PREFIX}/clubs"]["get"]["responses"]["503"]
    assert busy["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
    assert busy["headers"]["Retry-After"]["schema"] == {"type": "integer", "minimum": 1}
    assert "503" not in paths["/api/health"]["get"]["responses"]
    assert paths[f"{PREFIX}/chat"]["post"]["responses"]["503"]["description"] == (
        "Sohbet veya kota geçici olarak kapalı."
    )


def test_admission_holds_the_slot_until_response_cleanup_finishes():
    async def exercise():
        sent = asyncio.Event()
        finish_cleanup = asyncio.Event()
        started_second = asyncio.Event()

        async def upstream(scope, receive, send):
            await JSONResponse({"ok": True})(scope, receive, send)
            if scope["path"].endswith("/first"):
                sent.set()
                await finish_cleanup.wait()
            else:
                started_second.set()

        app = PostgreSQLAdmission(upstream, prefix=PREFIX, limit=1, max_requests=2)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, root_path="/portal"),
            base_url="http://testserver",
        ) as http:
            first = asyncio.create_task(http.get(f"/portal{PREFIX}/first"))
            await sent.wait()
            second = asyncio.create_task(http.get(f"/portal{PREFIX}/second"))
            await asyncio.sleep(0)
            assert not started_second.is_set()
            finish_cleanup.set()
            assert [(await task).status_code for task in (first, second)] == [200, 200]
            assert started_second.is_set()

    asyncio.run(asyncio.wait_for(exercise(), timeout=3))


def test_rejected_and_cancelled_waiters_do_not_enter_the_application():
    async def exercise():
        entered = asyncio.Event()
        finish = asyncio.Event()
        paths = []

        async def upstream(scope, receive, send):
            paths.append(scope["path"])
            if scope["path"].endswith("/active"):
                entered.set()
                await finish.wait()
            if scope["path"].endswith("/exception"):
                raise RuntimeError("fixture failure")
            await JSONResponse({"ok": True})(scope, receive, send)

        app = PostgreSQLAdmission(upstream, prefix=PREFIX, limit=1, max_requests=2)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as http:
            active = asyncio.create_task(http.get(f"{PREFIX}/active"))
            await entered.wait()
            queued = asyncio.create_task(http.get(f"{PREFIX}/queued"))
            await asyncio.sleep(0)
            assert (await http.get(f"{PREFIX}/overflow")).status_code == 503
            queued.cancel()
            with pytest.raises(asyncio.CancelledError):
                await queued

            finish.set()
            assert (await active).status_code == 200
            with pytest.raises(RuntimeError, match="fixture failure"):
                await http.get(f"{PREFIX}/exception")
            assert (await http.get(f"{PREFIX}/next")).status_code == 200
            assert paths == [f"{PREFIX}/active", f"{PREFIX}/exception", f"{PREFIX}/next"]

    asyncio.run(asyncio.wait_for(exercise(), timeout=3))


def test_admission_timeout_uses_shared_error_without_blocking_health_or_cors(monkeypatch):
    origin = "http://frontend.test"
    monkeypatch.setattr(get_settings(), "DATABASE_URL", "postgresql+psycopg:///fixture")
    monkeypatch.setattr(get_settings(), "ALLOWED_ORIGINS", origin)

    def short_gate(app, prefix):
        return PostgreSQLAdmission(app, prefix=prefix, limit=1, max_requests=2, wait_seconds=0.05)

    monkeypatch.setattr("app.main.PostgreSQLAdmission", short_gate)
    app = create_app()

    async def exercise():
        entered = asyncio.Event()
        finish = asyncio.Event()
        reached = []

        @app.get(f"{PREFIX}/test-hold", include_in_schema=False)
        async def hold():
            reached.append(True)
            entered.set()
            await finish.wait()
            return {"ok": True}

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as http:
            active = asyncio.create_task(http.get(f"{PREFIX}/test-hold"))
            await entered.wait()
            response = await http.get(f"{PREFIX}/test-hold", headers={"Origin": origin})
            assert response.status_code == 503
            assert response.json() == {
                "code": "internal_error",
                "message": "Sunucu şu anda yoğun. Lütfen yeniden deneyin.",
                "details": None,
            }
            assert response.headers["retry-after"] == "1"
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["access-control-allow-origin"] == origin
            assert response.headers["x-frame-options"] == "DENY"
            assert (await http.get("/healthz")).json() == {"status": "ok"}
            assert (
                await http.options(
                    f"{PREFIX}/test-hold",
                    headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
                )
            ).status_code == 200
            assert reached == [True]
            finish.set()
            assert (await active).status_code == 200

    asyncio.run(asyncio.wait_for(exercise(), timeout=3))


def test_chat_and_uploads_do_not_hold_a_slot_while_waiting():
    async def exercise():
        entered = asyncio.Event()
        finish = asyncio.Event()

        async def upstream(scope, receive, send):
            if scope["path"].endswith("/active"):
                entered.set()
                await finish.wait()
            await JSONResponse({"ok": True})(scope, receive, send)

        app = PostgreSQLAdmission(upstream, prefix=PREFIX, limit=1, max_requests=1)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as http:
            active = asyncio.create_task(http.get(f"{PREFIX}/active"))
            await entered.wait()
            # kapı dolu: normal istek reddedilir, sohbet ve dosya yüklemesi kapıya girmez
            assert (await http.get(f"{PREFIX}/clubs")).status_code == 503
            assert (await http.post(f"{PREFIX}/chat", json={})).status_code == 200
            upload = await http.post(
                f"{PREFIX}/events/1/image", files={"file": ("a.png", b"x", "image/png")}
            )
            assert upload.status_code == 200
            assert (await http.get(f"{PREFIX}/chatroom")).status_code == 503  # yalnız /chat
            finish.set()
            assert (await active).status_code == 200

    asyncio.run(asyncio.wait_for(exercise(), timeout=3))


def test_admission_and_pool_come_from_settings_and_must_fit(monkeypatch):
    from app.core.config import Settings
    from app.core.database import make_engine

    settings = get_settings()
    monkeypatch.setattr(settings, "API_DB_CONCURRENCY", 3)
    monkeypatch.setattr(settings, "API_DB_QUEUE", 7)
    monkeypatch.setattr(settings, "API_DB_WAIT_SECONDS", 0.5)
    gate = PostgreSQLAdmission(None, prefix=PREFIX)
    assert (gate._slots._value, gate._max_requests, gate._wait_seconds) == (3, 7, 0.5)

    engine = make_engine("postgresql+psycopg://u@localhost/fixture")  # bağlanmaz
    try:
        assert engine.pool.size() == settings.DB_POOL_SIZE
        assert engine.pool._max_overflow == settings.DB_MAX_OVERFLOW
        assert engine.pool._pre_ping is True
        assert engine.pool._recycle == settings.DB_POOL_RECYCLE_SECONDS
    finally:
        engine.dispose()

    with pytest.raises(ValueError, match="havuzu"):
        Settings(_env_file=None, API_DB_CONCURRENCY=11)  # 11 + 5 > 5 + 10
    with pytest.raises(ValueError, match="en az 1"):
        Settings(_env_file=None, API_DB_CONCURRENCY=0)
    assert Settings(_env_file=None, DB_MAX_OVERFLOW=20, API_DB_CONCURRENCY=20).API_DB_CONCURRENCY
