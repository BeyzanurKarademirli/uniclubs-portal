import secrets

from fastapi import Request, Response
from itsdangerous import BadData, URLSafeTimedSerializer

from app.core.config import get_settings
from app.core.deps import check_csrf
from app.core.errors import AppError
from app.core.security import CSRF_COOKIE, CSRF_HEADER, new_csrf_token
from app.modules.auth.models import User
from app.modules.chat.schemas import VisitorCsrfOut

VISITOR_CSRF_COOKIE = "chat_csrf"
VISITOR_CSRF_TTL = 15 * 60


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().SECRET_KEY, salt="uniclubs-visitor-chat-csrf-v1")


def _csrf_error() -> AppError:
    return AppError(403, "csrf_failed", "CSRF doğrulaması başarısız")


def require_chat_origin(request: Request) -> None:
    origins = request.headers.getlist("origin")
    if len(origins) != 1 or origins[0] not in get_settings().origins:
        raise AppError(403, "forbidden", "Sohbet için istek kaynağına izin verilmiyor")
    # Oturum CSRF denetimindeki sabit zamanlı karşılaştırma yalnız ASCII dize kabul eder.
    for value in (request.headers.get(CSRF_HEADER), request.cookies.get(CSRF_COOKIE)):
        if value is not None and not value.isascii():
            raise _csrf_error()


def issue_visitor_token(response: Response) -> VisitorCsrfOut:
    token = _signer().dumps(new_csrf_token())
    response.set_cookie(
        VISITOR_CSRF_COOKIE,
        token,
        max_age=VISITOR_CSRF_TTL,
        httponly=True,
        secure=get_settings().is_production,
        samesite="strict",
        path="/api/v1/chat",
    )
    response.headers["Cache-Control"] = "no-store"
    return VisitorCsrfOut(csrf_token=token, expires_in=VISITOR_CSRF_TTL)


def verify_chat_csrf(request: Request, user: User | None, token: str | None) -> None:
    if user is not None:
        # Sohbetin tarayıcı akışında oturum CSRF kuralı Bearer sunulsa da geçerlidir.
        check_csrf(request, None)
        return
    cookie = request.cookies.get(VISITOR_CSRF_COOKIE)
    if not cookie or not token or len(cookie) > 512 or not cookie.isascii():
        raise _csrf_error()
    if not secrets.compare_digest(cookie, token):
        raise _csrf_error()
    try:
        _signer().loads(cookie, max_age=VISITOR_CSRF_TTL)
    except BadData:
        raise _csrf_error() from None
