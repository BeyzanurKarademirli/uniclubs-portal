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
)
from app.modules.auth.models import User

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Swagger "Authorize" için (FR-49). Bearer başlığı çerez değildir, CSRF'ye tabi değildir.
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


def current_user(
    request: Request, db: Session = Depends(get_db), bearer: str | None = Depends(oauth2)
) -> User:
    cookie_token = request.cookies.get(ACCESS_COOKIE)
    token = bearer or cookie_token
    payload = decode_access_token(token) if token else None
    if not payload:
        raise AppError(401, "unauthenticated", "Giriş gerekli")
    sub = str(payload.get("sub", ""))
    user = db.get(User, int(sub)) if sub.isdigit() else None
    if not user or not user.is_active:
        raise AppError(401, "unauthenticated", "Giriş gerekli")
    if not bearer and request.method not in SAFE_METHODS:  # yalnızca çerez oturumunda CSRF
        cookie = request.cookies.get(CSRF_COOKIE)
        header = request.headers.get(CSRF_HEADER)
        if not cookie or not header or not secrets.compare_digest(cookie, header):
            raise AppError(403, "csrf_failed", "CSRF doğrulaması başarısız")
    if not bearer and needs_renewal(payload):  # kayan oturum: yanıtta çerez yenilenir (main.py)
        request.state.renew_token = create_access_token(user.id, user.role)
    return user


def optional_user(
    request: Request, db: Session = Depends(get_db), bearer: str | None = Depends(oauth2)
) -> User | None:
    if not (bearer or request.cookies.get(ACCESS_COOKIE)):
        return None
    try:
        return current_user(request, db, bearer)
    except AppError:
        return None


def require_role(*roles: str):
    def checker(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise AppError(403, "forbidden", "Bu işlem için yetkiniz yok")
        return user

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
