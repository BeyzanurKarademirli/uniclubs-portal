"""Saf ASGI ara katmanları (tek yer).

`BaseHTTPMiddleware` ve `@app.middleware("http")` Starlette'in en dıştaki `ServerErrorMiddleware`
katmanının İÇİNDE kalır: işlenmemiş bir istisna 500 yanıtını bu katmanların dışında üretir, bu
yüzden 500'lerde güvenlik başlıkları ve CORS eksik kalıyordu. Burada:

- `ErrorGuard` (en içte): işlenmemiş istisnayı günlüğe yazıp kodlu 500 yanıtına çevirir; böylece
  yanıt dıştaki CORS ve güvenlik başlıkları katmanlarından geçer.
- `SessionAndHeaders` (en dışta): her yanıta güvenlik başlıklarını ekler ve kayan oturum
  (`request.state.renew_token`) varsa erişim + CSRF çerezlerini birlikte yeniler.
"""

import logging

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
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
                    headers.extend(tmp.raw_headers)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, wrapped)
