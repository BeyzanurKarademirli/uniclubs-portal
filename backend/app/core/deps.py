import secrets

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    CSRF_HEADER,
    create_access_token,
    decode_access_token,
    needs_renewal,
    session_expired,
    session_start,
)
from app.modules.auth.models import RevokedSession, User

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Swagger "Authorize" için (FR-49). Bearer başlığı çerez değildir, CSRF'ye tabi değildir.
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


MAX_ID = 2**31 - 1  # PostgreSQL INTEGER üst sınırı


def user_id_of(payload: dict) -> int | None:
    """`sub` güvenli ayrıştırılır: ASCII olmayan rakamlar ("²") ve taşan değerler kimliksizdir."""
    sub = str(payload.get("sub", ""))
    if not (sub.isascii() and sub.isdigit()):
        return None
    n = int(sub)
    return n if 1 <= n <= MAX_ID else None


def _resolve_user(request: Request, db: Session, bearer: str | None) -> tuple[User, dict]:
    """Jetonu çözer ve kullanıcıyı döner; kimlik sorunlarında 401 `unauthenticated`."""
    token = bearer or request.cookies.get(ACCESS_COOKIE)
    payload = decode_access_token(token) if token else None
    if not payload or session_expired(payload):
        raise AppError(401, "unauthenticated", "Giriş gerekli")
    uid = user_id_of(payload)
    user = _load_user(db, uid, payload) if uid else None
    if not user or not user.is_active or payload.get("tv", 0) != user.token_version:
        raise AppError(401, "unauthenticated", "Giriş gerekli")
    return user, payload


def _load_user(db: Session, uid: int, payload: dict) -> User | None:
    """Kullanıcıyı ve oturum iptalini (D-025) TEK sorguda denetler: `sid` iptal listesindeyse
    (bu cihazdan çıkış yapıldı) None. `sid` taşımayan eski jetonlar geçiş süresince yalnız
    `tv` ile denetlenir; biçimi bozuk `sid` geçersizdir."""
    if "sid" not in payload:
        return db.get(User, uid)
    sid = payload["sid"]
    if not isinstance(sid, str) or not 0 < len(sid) <= 64:
        return None
    revoked = select(RevokedSession.id).where(RevokedSession.sid == sid).exists()
    row = db.execute(select(User, revoked).where(User.id == uid)).first()
    if row is None or row[1]:
        return None
    return row[0]


def check_csrf(request: Request, bearer: str | None) -> None:
    if not bearer and request.method not in SAFE_METHODS:  # yalnızca çerez oturumunda CSRF
        cookie = request.cookies.get(CSRF_COOKIE)
        header = request.headers.get(CSRF_HEADER)
        if not cookie or not header or not secrets.compare_digest(cookie, header):
            raise AppError(403, "csrf_failed", "CSRF doğrulaması başarısız")


def _mark_renewal(request: Request, user: User, payload: dict, bearer: str | None) -> None:
    if not bearer and needs_renewal(payload):  # kayan oturum: yanıtta çerez yenilenir (main.py)
        request.state.renew_token = create_access_token(
            user.id,
            user.role,
            token_version=user.token_version,
            orig_iat=session_start(payload),
            sid=payload.get("sid"),  # aynı oturum (cihaz): bu cihazdan çıkış yenilenmişi de kapsar
        )


def current_user(
    request: Request, db: Session = Depends(get_db), bearer: str | None = Depends(oauth2)
) -> User:
    user, payload = _resolve_user(request, db, bearer)
    check_csrf(request, bearer)
    _mark_renewal(request, user, payload, bearer)
    return user


def live_session_user(request: Request, db: Session, bearer: str | None) -> User | None:
    """Jeton geçerli ve iptal edilmemiş bir oturuma aitse kullanıcı, değilse None (CSRF'ye
    bakmaz; yalnız çıkışın "geçersiz oturumda çerez temizliği" kararı için)."""
    try:
        return _resolve_user(request, db, bearer)[0]
    except AppError:
        return None


def optional_user(
    request: Request, db: Session = Depends(get_db), bearer: str | None = Depends(oauth2)
) -> User | None:
    """Giriş isteğe bağlı uçlar için (herkese açık GET'ler). Yalnızca kimlik hatası (geçersiz/
    süresi dolmuş/iptal edilmiş jeton) ziyaretçi sayılır; CSRF hatası yutulmaz. Yazma
    uçlarında kullanılmaz (tests/test_security_hardening.py bunu sabitler)."""
    if not (bearer or request.cookies.get(ACCESS_COOKIE)):
        return None
    try:
        user, payload = _resolve_user(request, db, bearer)
    except AppError:
        return None
    check_csrf(request, bearer)
    _mark_renewal(request, user, payload, bearer)
    return user


def require_role(*roles: str):
    def checker(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise AppError(403, "forbidden", "Bu işlem için yetkiniz yok")
        return user

    checker.__dict__["required_roles"] = roles  # OpenAPI documents the role check's 403.
    return checker


def current_student(
    user: User = Depends(require_role("student", "club_manager", "admin")),
    db: Session = Depends(get_db),
):
    from app.modules.auth.models import Student

    st = db.scalar(select(Student).where(Student.user_id == user.id))
    if not st:
        raise AppError(403, "no_student_profile", "Bu işlem için öğrenci profili gerekli")
    return st


def manager_club_id(db: Session, user: User) -> int | None:
    from app.modules.clubs.models import Club

    return db.scalar(select(Club.id).where(Club.manager_id == user.id))
