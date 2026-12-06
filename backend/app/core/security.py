import math
import secrets
from datetime import UTC, datetime
from functools import lru_cache
from typing import TypeGuard

import bcrypt
import jwt

from app.core.config import get_settings

ALGO = "HS256"
ACCESS_COOKIE = "access_token"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"
_CLOCK_SKEW_SECONDS = 60


def hash_password(pw: str) -> str:
    # bcrypt yalnızca ilk 72 bayta bakar; girişte >72 bayt reddedilir (schemas.Password),
    # eski kayıtların özetleri bozulmasın diye doğrulama kırpmayı sürdürür.
    rounds = get_settings().BCRYPT_ROUNDS
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt(rounds)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False


@lru_cache
def _dummy_hash(rounds: int) -> str:
    return bcrypt.hashpw(b"uniclubs-dummy-password", bcrypt.gensalt(rounds)).decode()


def verify_dummy(pw: str) -> None:
    """Var olmayan/pasif hesapta da gerçek doğrulamayla aynı maliyeti öder (zamanlamayla
    hesap varlığı sızmasın, FR-47)."""
    verify_password(pw, _dummy_hash(get_settings().BCRYPT_ROUNDS))


def new_session_id() -> str:
    return secrets.token_urlsafe(16)


def create_access_token(
    user_id: int,
    role: str,
    *,
    token_version: int = 0,
    orig_iat: float | None = None,
    sid: str | None = None,
) -> str:
    """`sub` = kullanıcı kimliği: e-posta değişse de oturum geçerli kalır (M01).

    `orig_iat` oturumun ilk açıldığı an; kayan yenileme bunu korur ve jeton ömrü
    `orig_iat + SESSION_MAX_HOURS`'u aşamaz (mutlak oturum ömrü). `tv` kullanıcının
    `token_version` değeri: tüm cihazlardan çıkış, parola değişimi/sıfırlama ve hesap kapatmada
    artar, kullanıcının TÜM jetonları düşer. `sid` oturum (cihaz) kimliği: girişte üretilir, kayan
    yenilemede korunur; `POST /auth/logout` yalnız bu oturumu iptal eder (`revoked_sessions`).
    """
    s = get_settings()
    now = datetime.now(UTC)
    start = orig_iat if orig_iat is not None else now.timestamp()
    cap = start + s.SESSION_MAX_HOURS * 3600
    exp = min(now.timestamp() + s.ACCESS_TOKEN_EXPIRE_MINUTES * 60, cap)
    claims = {
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "orig_iat": int(start),
        "exp": int(exp),
        "tv": token_version,
    }
    if sid is not None:
        claims["sid"] = sid
    return jwt.encode(claims, s.SECRET_KEY, ALGO)


def decode_access_token(token: str) -> dict | None:
    try:
        return jwt.decode(
            token,
            get_settings().SECRET_KEY,
            algorithms=[ALGO],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return None


def _finite_number(v: object) -> TypeGuard[int | float]:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def session_start(payload: dict) -> float:
    """Oturumun ilk açıldığı an (eski jetonlarda iat, o da yoksa exp - ömür).

    `orig_iat` varsa sayı olmalı ve gelecekte olmamalı; aksi halde 0.0 döner (oturum süresi
    dolmuş sayılır, 401). Geçersiz tipin sessizce `iat`'a düşmesi mutlak oturum ömrünü atlatırdı.
    """
    if "orig_iat" in payload:
        v = payload["orig_iat"]
        if not _finite_number(v) or v > datetime.now(UTC).timestamp() + _CLOCK_SKEW_SECONDS:
            return 0.0
        return float(v)
    v = payload.get("iat")
    if _finite_number(v):
        return float(v)
    exp = payload.get("exp")
    ttl = get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60
    return float(exp) - ttl if _finite_number(exp) else 0.0


def session_end(payload: dict) -> float:
    """Oturumun hiçbir jetonunun geçemeyeceği an (mutlak ömür sonu, saat kayması payıyla)."""
    return session_start(payload) + get_settings().SESSION_MAX_HOURS * 3600 + _CLOCK_SKEW_SECONDS


def session_expired(payload: dict) -> bool:
    return datetime.now(UTC).timestamp() > session_start(payload) + (
        get_settings().SESSION_MAX_HOURS * 3600
    )


def needs_renewal(payload: dict) -> bool:
    """Kayan oturum (B3): ömrünün yarısından azı kalan çerez jetonu yenilenir.

    Böylece etkin kullanıcının oturumu (ör. 3 saat açık kalabilen yoklama ekranı) düşmez;
    `ACCESS_TOKEN_EXPIRE_MINUTES` boyunca hiç istek atmayan oturum ise sona erer. Mutlak oturum
    ömrüne (`SESSION_MAX_HOURS`) ulaşan jeton uzatılamaz: kullanıcı yeniden giriş yapar.
    """
    exp = payload.get("exp")
    if not isinstance(exp, int | float):
        return False
    s = get_settings()
    left = exp - datetime.now(UTC).timestamp()
    if left >= s.ACCESS_TOKEN_EXPIRE_MINUTES * 60 / 2:
        return False
    return exp < session_start(payload) + s.SESSION_MAX_HOURS * 3600 - 1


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


def set_csrf_cookie(response, value: str | None = None) -> str:
    """CSRF çerezi erişim çerezi ile aynı ömürdedir (yoksa oturum çerezi kalır, CSRF çerezi
    tarayıcı kapanınca düşer ve yazma istekleri 403 verirdi)."""
    s = get_settings()
    value = value or new_csrf_token()
    response.set_cookie(
        CSRF_COOKIE,
        value,
        httponly=False,
        max_age=s.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        secure=s.is_production,
        samesite="lax",
        path="/",
    )
    return value


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)
