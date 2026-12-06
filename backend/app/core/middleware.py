"""Saf ASGI ara katmanları (tek yer).

`BaseHTTPMiddleware` ve `@app.middleware("http")` Starlette'in en dıştaki `ServerErrorMiddleware`
katmanının İÇİNDE kalır: işlenmemiş bir istisna 500 yanıtını bu katmanların dışında üretir, bu
yüzden 500'lerde güvenlik başlıkları ve CORS eksik kalıyordu. Burada:

- `ErrorGuard` (en içte): işlenmemiş istisnayı günlüğe yazıp kodlu 500 yanıtına çevirir; böylece
  yanıt dıştaki CORS ve güvenlik başlıkları katmanlarından geçer.
- `RequestBodyLimit` (ErrorGuard'ın içinde): istek gövdesine üst sınır; aşılırsa uygulamaya hiç
  girmeden 413 `payload_too_large` (D-007).
- `SessionAndHeaders` (en dışta): her yanıta güvenlik başlıklarını ekler ve kayan oturum
  (`request.state.renew_token`) varsa erişim + CSRF çerezlerini birlikte yeniler.
"""

import asyncio
import logging

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.errors import ErrorResponse
from app.core.security import CSRF_COOKIE, new_csrf_token, set_access_cookie, set_csrf_cookie

log = logging.getLogger("uniclubs.errors")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


class ErrorGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking)
        except Exception:
            if started:
                raise  # yanıt yarıda: ServerErrorMiddleware bağlantıyı keser
            # NFR-13: ayrıntı istemciye gösterilmez ama günlüğe yığın iziyle yazılır
            log.exception("Beklenmeyen hata: %s %s", scope.get("method"), scope.get("path"))
            body = {"code": "internal_error", "message": "Beklenmeyen hata", "details": None}
            await JSONResponse(body, 500)(scope, receive, send)


class RequestBodyLimit:
    """İstek gövdesine üst sınır koyar (D-007).

    - `Content-Length` sınırı aşıyorsa gövde okunmadan 413 `payload_too_large`; chunked ya da
      yanlış bildirilen gövde okunurken sınırı aşarsa yine 413. Multipart (görsel yükleme) için
      ayrı, daha yüksek sınır (`MAX_UPLOAD_BODY_BYTES`).
    - Gövde bellekte (en çok sınır kadar) tamponlanır ve uygulamaya tek parça verilir.
    Gövdesiz istekler (Content-Length/Transfer-Encoding yok) olduğu gibi geçer.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        declared = headers.get(b"content-length")
        chunked = b"chunked" in headers.get(b"transfer-encoding", b"").lower()
        if declared is None and not chunked:
            await self.app(scope, receive, send)
            return

        s = get_settings()
        multipart = headers.get(b"content-type", b"").lower().startswith(b"multipart/")
        limit = s.MAX_UPLOAD_BODY_BYTES if multipart else s.MAX_REQUEST_BODY_BYTES
        try:
            if declared is not None and int(declared) > limit:
                await self._too_large(scope, receive, send, limit)
                return
        except ValueError:
            pass  # geçersiz Content-Length'i HTTP sunucusu zaten reddeder

        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return  # istemci gitti: yanıt yok
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                await self._too_large(scope, receive, send, limit)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()  # sonrası: bağlantı kopması (http.disconnect)

        await self.app(scope, replay, send)

    @staticmethod
    async def _too_large(scope: Scope, receive: Receive, send: Send, limit: int) -> None:
        body = ErrorResponse(
            code="payload_too_large",
            message=f"İstek gövdesi çok büyük (en fazla {limit // 1024} KB)",
            details=None,
        )
        # Gövdenin kalanı okunmadı: bağlantı yeniden kullanılamaz
        response = JSONResponse(
            body.model_dump(), 413, headers={"Connection": "close", "Cache-Control": "no-store"}
        )
        await response(scope, receive, send)


class PostgreSQLAdmission:
    """Limit database-backed API requests through response and dependency cleanup."""

    def __init__(
        self,
        app: ASGIApp,
        prefix: str,
        limit: int | None = None,
        max_requests: int | None = None,
        wait_seconds: float | None = None,
        bypass: tuple[str, ...] = ("/chat",),
    ) -> None:
        s = get_settings()
        self.app = app
        self.prefix = prefix
        self._slots = asyncio.Semaphore(limit if limit is not None else s.API_DB_CONCURRENCY)
        self._max_requests = max_requests if max_requests is not None else s.API_DB_QUEUE
        self._wait_seconds = wait_seconds if wait_seconds is not None else s.API_DB_WAIT_SECONDS
        self._requests = 0
        # Sohbet: DB'yi yalnız kısa bir okuma için kullanır, sonra dış sağlayıcıyı (Groq)
        # bekler; o sürede slot tutulmasın (M25 hız sınırı ayrıca geçerli).
        self._bypass = bypass

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        mounted = scope.get("root_path", "").rstrip("/") + self.prefix
        matched = next(
            (p for p in (self.prefix, mounted) if path == p or path.startswith(p + "/")), None
        )
        if matched is None or self._skips(scope, path[len(matched) :]):
            await self.app(scope, receive, send)
            return

        if self._requests >= self._max_requests:
            await self._busy(scope, receive, send)
            return

        self._requests += 1
        try:
            try:
                async with asyncio.timeout(self._wait_seconds):
                    await self._slots.acquire()
            except TimeoutError:
                await self._busy(scope, receive, send)
                return

            try:
                await self.app(scope, receive, send)
            finally:
                self._slots.release()
        finally:
            self._requests -= 1

    def _skips(self, scope: Scope, subpath: str) -> bool:
        if any(subpath == p or subpath.startswith(p + "/") for p in self._bypass):
            return True
        # Dosya yüklemesi (multipart) gövde okunmadan slot alırsa yavaş bir istemci işçiyi
        # tıkar; bu uçlar yönetici işidir, havuz (DB_POOL_SIZE + DB_MAX_OVERFLOW) yine sınırlar.
        for key, value in scope.get("headers", []):
            if key == b"content-type":
                return value.lower().startswith(b"multipart/")
        return False

    @staticmethod
    async def _busy(scope: Scope, receive: Receive, send: Send) -> None:
        body = ErrorResponse(
            code="server_busy",
            message="Sunucu şu anda yoğun. Lütfen yeniden deneyin.",
            details=None,
        )
        response = JSONResponse(
            body.model_dump(),
            status_code=503,
            headers={"Retry-After": "1", "Cache-Control": "no-store"},
        )
        await response(scope, receive, send)


class SessionAndHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        scope.setdefault("state", {})  # request.state ile aynı sözlük (jeton yenileme işareti)

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                extra: dict[str, str] = dict(SECURITY_HEADERS)
                if get_settings().is_production:
                    # §13 üretim kontrol listesi (CSP yalnızca üretimde: Swagger dış betik yükler)
                    extra["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                    extra["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                for k, v in extra.items():
                    if k.lower().encode() not in present:
                        headers.append((k.lower().encode(), v.encode()))
                token = scope["state"].get("renew_token")
                if token and message["status"] < 400:
                    # kayan oturum (B3): erişim ve CSRF çerezleri aynı ömürle birlikte yazılır
                    tmp = Response()
                    set_access_cookie(tmp, token)
                    csrf = Request(scope).cookies.get(CSRF_COOKIE) or new_csrf_token()
                    set_csrf_cookie(tmp, csrf)
                    # Yalnızca çerezler: boş Response'un kendi `content-length: 0` başlığı
                    # eklenirse yanıtta iki Content-Length olur; Node/Vite vekili, tarayıcılar ve
                    # ters vekiller bunu reddeder (502 "Bad Gateway").
                    headers.extend(item for item in tmp.raw_headers if item[0] == b"set-cookie")
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, wrapped)
