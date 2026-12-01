import secrets
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings

ALGO = "HS256"
ACCESS_COOKIE = "access_token"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False


def create_access_token(user_id: int, role: str) -> str:
    """`sub` = kullanıcı kimliği: e-posta değişse de oturum geçerli kalır (M01)."""
    s = get_settings()
    exp = datetime.now(UTC) + timedelta(minutes=s.ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, s.SECRET_KEY, ALGO)


def decode_access_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().SECRET_KEY, algorithms=[ALGO])
    except jwt.PyJWTError:
        return None


def needs_renewal(payload: dict) -> bool:
    """Kayan oturum (B3): ömrünün yarısından azı kalan çerez jetonu yenilenir.

    Böylece etkin kullanıcının oturumu (ör. 3 saat açık kalabilen yoklama ekranı) düşmez;
    `ACCESS_TOKEN_EXPIRE_MINUTES` boyunca hiç istek atmayan oturum ise sona erer.
    """
    exp = payload.get("exp")
    if not isinstance(exp, int | float):
        return False
    left = exp - datetime.now(UTC).timestamp()
    return left < get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60 / 2


def set_access_cookie(response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        ACCESS_COOKIE,
        token,
        httponly=True,
        max_age=s.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        secure=s.is_production,
        samesite="lax",
        path="/",
    )


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)
