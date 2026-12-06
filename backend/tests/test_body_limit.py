"""D-007: istek gövdesi üst sınırı (413 `payload_too_large`), ASGI düzeyinde ve uçtan uca."""

import asyncio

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
        guarded = RequestBodyLimit(app)
        big = b"z" * 500
        d = Driver(
            guarded,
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
        # aynı boyut JSON için sınırın üstünde
        j = Driver(
            guarded, headers=[("content-length", "500"), ("content-type", "application/json")]
        )
        await j.start()
        assert j.status == 413

    run(go())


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
