from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import current_user, manager_club_id
from app.core.errors import AppError
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, new_csrf_token, set_access_cookie
from app.modules.auth import repository as repo
from app.modules.auth import service
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    LoginIn,
    ProfileOut,
    ProfileUpdate,
    RegisterIn,
    TokenOut,
    UserOut,
)

router = APIRouter(tags=["auth"])


def _profile(db: Session, user: User) -> ProfileOut:
    st = repo.get_student_by_user(db, user.id)
    return ProfileOut(
        id=user.id,
        email=user.email,
        role=user.role,
        full_name=st.full_name if st else None,
        student_id=st.student_id if st else None,
        department=st.department if st else None,
        faculty=st.faculty if st else None,
        grade=st.grade if st else None,
        managed_club_id=manager_club_id(db, user) if user.role == "club_manager" else None,
    )


@router.post("/auth/register", response_model=UserOut, status_code=201)
def register(data: RegisterIn, db: Session = Depends(get_db)):
    return service.register(db, data)


@router.post("/auth/login", response_model=UserOut)
def login(data: LoginIn, response: Response, db: Session = Depends(get_db)):
    user, token = service.authenticate(db, data.email, data.password)
    set_access_cookie(response, token)
    response.set_cookie(
        CSRF_COOKIE,
        new_csrf_token(),
        httponly=False,
        secure=get_settings().is_production,
        samesite="lax",
        path="/",
    )
    return user


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response):
    """Oturum süresi dolmuş olsa da çerezler temizlenir (401 dönüp çerezi bırakmaz)."""
    request.state.renew_token = None  # çıkışta kayan oturum çerezi yeniden yazmaz
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.get("/users/me", response_model=ProfileOut)
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _profile(db, user)


@router.patch("/users/me", response_model=ProfileOut)
def update_me(
    data: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    service.update_profile(db, user, data)
    return _profile(db, user)


@router.delete("/users/me", status_code=204)
def delete_me(
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    request.state.renew_token = None
    service.delete_account(db, user)
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.post("/auth/token", include_in_schema=True, responses={200: {"model": TokenOut}})
def token(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Yalnızca Swagger 'Authorize' ve API testleri için; üretimde kapalıdır (ADR-009)."""
    if get_settings().is_production:
        raise AppError(404, "not_found", "Bulunamadı")
    _, access = service.authenticate(db, form.username, form.password)
    return {"access_token": access, "token_type": "bearer"}
