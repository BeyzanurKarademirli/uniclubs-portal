"""D-003: `async def` uç noktalar olay döngüsünde bloklayan DB/Pillow işi yapmamalı."""

import asyncio
import inspect
import time

import httpx

from app.core.database import get_db
from app.main import app
from tests.conftest import api_routes, mk_club, mk_event, mk_student, png_bytes

# Yalnız bunlar `async def` olabilir ve DB'ye yalnız `run_in_threadpool` ile dokunur (chat/service).
ASYNC_DB_ALLOWED = {"chat"}


def _uses_db(dependant) -> bool:
    return any(dep.call is get_db or _uses_db(dep) for dep in dependant.dependencies)


def test_no_async_endpoint_uses_a_synchronous_session_directly():
    offenders = []
    for path, methods, dependant in api_routes(app):
        call = dependant.call
        if inspect.iscoroutinefunction(call) and _uses_db(dependant):
            if call.__name__ not in ASYNC_DB_ALLOWED:
                offenders.append((path, sorted(methods), call.__name__))
    assert not offenders, f"async def + senkron Session olay döngüsünü bloklar: {offenders}"


def test_image_upload_does_not_block_the_event_loop(db_session, monkeypatch):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    club = mk_club(db_session, "Kulüp", mgr)
    event = mk_event(db_session, club)

    def slow_attach(db, obj, attr, url):  # kilitli satır/dolu havuz: DB işi uzun sürer
        time.sleep(1.0)

    monkeypatch.setattr("app.core.images.attach_image", slow_attach)

    def _get_db():
        yield db_session

    app.dependency_overrides[get_db] = _get_db

    async def go():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            r = await http.post(
                "/api/v1/auth/login", json={"email": "m@x.edu", "password": "Passw0rd!x"}
            )
            assert r.status_code == 200
            headers = {"X-CSRF-Token": http.cookies.get("csrf_token")}
            upload = asyncio.create_task(
                http.post(
                    f"/api/v1/events/{event.id}/image",
                    files={"file": ("a.png", png_bytes(), "image/png")},
                    headers=headers,
                )
            )
            await asyncio.sleep(0.2)  # yükleme DB işinde (iş parçacığında) bekliyor
            started = time.monotonic()
            health = await http.get("/api/health")
            elapsed = time.monotonic() - started
            await upload
            return health.status_code, elapsed

    try:
        status, elapsed = asyncio.run(go())
    finally:
        app.dependency_overrides.clear()
    assert status == 200
    assert elapsed < 0.5, f"/api/health yüklemenin DB işi yüzünden {elapsed:.2f} sn bloklandı"
