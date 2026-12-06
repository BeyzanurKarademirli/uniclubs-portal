"""D-007: istek gövdesi üst sınırı (413 `payload_too_large`), ASGI düzeyinde ve uçtan uca."""

import asyncio
import re

import pytest
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.core.middleware import RequestBodyLimit


@pytest.fixture()
def tight(monkeypatch):
    s = get_settings()
    for key, value in {
        "MAX_REQUEST_BODY_BYTES": 100,
        "MAX_UPLOAD_BODY_BYTES": 1000,
    }.items():
        monkeypatch.setattr(s, key, value)
    return s


class Driver:
    """Elle sürülen ASGI isteği: gövde parçaları kuyruğa verilir, yanıt mesajları toplanır."""

    def __init__(self, app, path="/x", method="POST", headers=(), query=b""):
        self.app, self.sent = app, []
        self.incoming: asyncio.Queue = asyncio.Queue()
        self.scope = {
            "type": "http",
            "method": method,
            "path": path,
            "root_path": "",
            "query_string": query,
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
            "state": {},
        }

    async def receive(self):
        return await self.incoming.get()

    async def send(self, message):
        self.sent.append(message)

    def feed(self, body=b"", more=False):
        self.incoming.put_nowait({"type": "http.request", "body": body, "more_body": more})

    def disconnect(self):
        self.incoming.put_nowait({"type": "http.disconnect"})

    def start(self):
        return asyncio.create_task(self.app(self.scope, self.receive, self.send))

    @property
    def status(self):
        starts = [m for m in self.sent if m["type"] == "http.response.start"]
        return starts[0]["status"] if starts else None

    @property
    def body(self):
        return b"".join(m.get("body", b"") for m in self.sent if m["type"] == "http.response.body")


def recording_app():
    seen = {"calls": 0, "bodies": []}

    async def app(scope, receive, send):
        seen["calls"] += 1
        parts = []
        while True:
            m = await receive()
            if m["type"] != "http.request":
                break
            parts.append(m.get("body", b""))
            if not m.get("more_body"):
                break
        seen["bodies"].append(b"".join(parts))
        await JSONResponse({"ok": True})(scope, receive, send)

    return app, seen


def run(coro, timeout=5):
    return asyncio.run(asyncio.wait_for(coro, timeout))


# ---------- RequestBodyLimit ----------


def test_declared_oversize_is_rejected_without_reading_or_entering_the_app(tight):
    async def go():
        app, seen = recording_app()
        d = Driver(RequestBodyLimit(app), headers=[("content-length", "101")])
        await d.start()  # gövde hiç gönderilmedi
        assert d.status == 413
        assert b"payload_too_large" in d.body
        assert dict(d.sent[0]["headers"])[b"connection"] == b"close"
        assert seen["calls"] == 0

    run(go())


def test_chunked_overflow_is_rejected_while_streaming(tight):
    async def go():
        app, seen = recording_app()
        d = Driver(RequestBodyLimit(app), headers=[("transfer-encoding", "chunked")])
        task = d.start()
        d.feed(b"a" * 60, more=True)
        d.feed(b"b" * 60, more=True)
        await task
        assert d.status == 413 and seen["calls"] == 0

    run(go())


def test_upload_limit_is_separate_and_body_is_replayed_intact(tight):
    async def go():
        app, seen = recording_app()
        guarded = RequestBodyLimit(app, prefix="/api/v1")
        big = b"z" * 500
        d = Driver(
            guarded,
            path="/api/v1/clubs/7/logo",
            headers=[
                ("content-length", "500"),
                ("content-type", "multipart/form-data; boundary=x"),
            ],
        )
        t = d.start()
        d.feed(big[:200], more=True)
        d.feed(big[200:])
        await t
        assert d.status == 200 and seen["bodies"] == [big]
        # aynı boyut JSON ucunda sınırın üstünde
        j = Driver(
            guarded,
            path="/api/v1/auth/login",
            headers=[("content-length", "500"), ("content-type", "application/json")],
        )
        await j.start()
        assert j.status == 413

    run(go())


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/messages/2/report"),  # JSON ucu
        ("POST", "/api/v1/chat"),
        ("POST", "/api/v1/clubs/7/logo/x"),  # yükleme yolunun altı
        ("POST", "/api/v1/clubs/abc/logo"),
        ("POST", "/clubs/7/logo"),  # önek yok
        ("PUT", "/api/v1/clubs/7/logo"),  # yalnız POST
    ],
)
def test_multipart_content_type_does_not_unlock_upload_limit(tight, method, path):
    """R3-D-009: yüksek sınır Content-Type'a değil yola bağlı; JSON ucuna multipart → 413."""

    async def go():
        app, seen = recording_app()
        mp = [("content-type", "multipart/form-data; boundary=zz")]
        declared = Driver(
            RequestBodyLimit(app, prefix="/api/v1"),
            method=method,
            path=path,
            headers=[("content-length", "500"), *mp],
        )
        await declared.start()
        streamed = Driver(
            RequestBodyLimit(app, prefix="/api/v1"),
            method=method,
            path=path,
            headers=[("transfer-encoding", "chunked"), *mp],
        )
        task = streamed.start()
        streamed.feed(b"a" * 60, more=True)
        streamed.feed(b"b" * 60, more=True)
        await task
        assert (declared.status, streamed.status, seen["calls"]) == (413, 413, 0)

    run(go())


def test_upload_routes_match_mounted_root_path(tight):
    async def go():
        app, seen = recording_app()
        d = Driver(
            RequestBodyLimit(app, prefix="/api/v1"),
            path="/portal/api/v1/events/3/image",
            headers=[("content-length", "500")],
        )
        d.scope["root_path"] = "/portal"
        t = d.start()
        d.feed(b"z" * 500)
        await t
        assert d.status == 200 and seen["calls"] == 1

    run(go())


def test_upload_routes_list_matches_real_upload_endpoints():
    """Tek yerde tanımlı liste ile UploadFile alan gerçek rotalar ayrışmasın."""
    from app.core.middleware import UPLOAD_ROUTES
    from app.main import API_PREFIX, app

    uploads = set()
    for path, ops in app.openapi()["paths"].items():
        for method, op in ops.items():
            if "multipart/form-data" in op.get("requestBody", {}).get("content", {}):
                assert method == "post"
                uploads.add(re.sub(r"\{[^}]+\}", "{id}", path))
    assert uploads == {API_PREFIX + r for r in UPLOAD_ROUTES}


def test_bodyless_requests_pass_through_and_disconnect_is_silent(tight):
    async def go():
        app, seen = recording_app()
        guarded = RequestBodyLimit(app)
        g = Driver(guarded, method="GET")
        g.feed(b"")
        await g.start()
        assert g.status == 200 and seen["calls"] == 1
        gone = Driver(guarded, headers=[("content-length", "50")])
        t = gone.start()
        gone.feed(b"x", more=True)
        gone.disconnect()
        await t
        assert gone.sent == [] and seen["calls"] == 1

    run(go())


# ---------- uçtan uca ----------
def test_oversized_json_body_gets_413_with_error_contract(client):
    big = {"email": "a@x.edu", "password": "x" * (get_settings().MAX_REQUEST_BODY_BYTES + 10)}
    r = client.post("/api/v1/auth/login", json=big)
    assert r.status_code == 413
    assert r.json()["code"] == "payload_too_large"
    assert r.headers["X-Content-Type-Options"] == "nosniff"  # başlık katmanından geçer


def test_oversized_description_is_rejected_by_schema(client, as_admin):
    r = client.post(
        "/api/v1/clubs",
        json={
            "name": "Uzun Kulüp",
            "description": "x" * 5001,
            "manager_email": "yeni@x.edu",
            "manager_name": "Yeni",
            "manager_password": "Passw0rd!x",
        },
        headers=as_admin,
    )
    assert r.status_code == 422


def test_json_endpoint_with_multipart_content_type_gets_413_end_to_end(client):
    """R3-D-009: 2 MB 'multipart' gövde JSON ucuna 1 MB sınırıyla 413 alır (önce 422'ydi)."""
    body = b"A" * (2 * 1024 * 1024)
    for path in ("/api/v1/auth/login", "/api/v1/messages/1/report", "/api/v1/chat"):
        r = client.post(
            path, content=body, headers={"Content-Type": "multipart/form-data; boundary=zz"}
        )
        assert r.status_code == 413 and r.json()["code"] == "payload_too_large", path


def test_upload_endpoint_still_accepts_bodies_above_json_limit(client, db_session):
    """Yükleme ucu 1 MB üstü (≤ 6 MB) gövdeyi kabul eder; sınır aşılınca 413."""
    from tests.conftest import login, png_bytes
    from tests.test_announcements_home import world

    club_id = world(db_session)[0].id
    as_admin = login(client, "ma@x.edu")  # kulüp yöneticisi
    padded = png_bytes() + b"\0" * (3 * 1024 * 1024)  # ~3 MB, PNG sonu sonrası dolgu
    r = client.post(
        f"/api/v1/clubs/{club_id}/logo",
        files={"file": ("x.png", padded, "image/png")},
        headers=as_admin,
    )
    assert r.status_code == 200, r.text
    too_big = b"\0" * (get_settings().MAX_UPLOAD_BODY_BYTES + 1)
    r = client.post(
        f"/api/v1/clubs/{club_id}/logo",
        files={"file": ("x.png", too_big, "image/png")},
        headers=as_admin,
    )
    assert r.status_code == 413
