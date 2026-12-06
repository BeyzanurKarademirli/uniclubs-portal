from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import check_csrf, current_user, live_session_user, manager_club_id, oauth2
from app.core.errors import AppError
from app.core.openapi_security import BEARER, SESSION, SESSION_CSRF
from app.core.ratelimit import limiter
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, set_access_cookie, set_csrf_cookie
from app.modules.auth import repository as repo
from app.modules.auth import service
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    LoginIn,
    PasswordChangeIn,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    ProfileOut,
    ProfileUpdate,
    RegisterAcceptedOut,
    RegisterIn,
    StatusOut,
    TokenOut,
    UserOut,
    VerifyEmailConfirmIn,
    VerifyEmailResendIn,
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
        pending_email=user.pending_email,
    )


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _start_session(request: Request, response: Response, user: User) -> None:
    """Oturum çerezlerini yeniler (erişim + CSRF aynı ömürle); açık sekmelerdeki CSRF değeri
    bozulmasın diye mevcut CSRF değeri korunur."""
    set_access_cookie(response, service.issue_token(user))
    set_csrf_cookie(response, request.cookies.get(CSRF_COOKIE))


@router.post(
    "/auth/register",
    response_model=UserOut,
    status_code=201,
    dependencies=[Depends(limiter("register"))],
    responses={
        202: {
            "model": RegisterAcceptedOut,
            "description": "EMAIL_VERIFICATION_REQUIRED açıkken: her durumda aynı yanıt "
            "(hesap varlığı sızmaz); doğrulama bağlantısı e-postayla gider.",
        },
        409: {"description": "Yalnız doğrulama kapalıyken: e-posta veya öğrenci no kayıtlı."},
    },
)
def register(data: RegisterIn, db: Session = Depends(get_db)):
    user = service.register(db, data)
    if user is None:
        body = RegisterAcceptedOut(message=service.REGISTER_ACCEPTED)
        return JSONResponse(status_code=202, content=body.model_dump())
    return user


@router.post(
    "/auth/verify-email/confirm",
    response_model=StatusOut,
    dependencies=[Depends(limiter("verify"))],
    responses={
        400: {"description": "Bağlantı geçersiz, kullanılmış ya da süresi dolmuş."},
        409: {"description": "Onaylanan yeni adres bu arada başka hesapta kayıtlı."},
    },
)
def verify_email_confirm(data: VerifyEmailConfirmIn, db: Session = Depends(get_db)):
    """E-postadaki tek kullanımlık bağlantı: kaydı doğrular ya da bekleyen e-posta değişimini
    uygular (değişimde tüm oturumlar düşer)."""
    service.confirm_email_verification(db, data.token)
    return StatusOut()


@router.post(
    "/auth/verify-email/resend",
    response_model=StatusOut,
    status_code=202,
    dependencies=[Depends(limiter("verify"))],
)
def verify_email_resend(data: VerifyEmailResendIn, db: Session = Depends(get_db)):
    """Doğrulanmamış hesaba yeni bağlantı. Yanıt her durumda aynıdır (hesap varlığı sızmaz)."""
    service.request_verification_resend(db, data.email)
    return StatusOut()


@router.post(
    "/auth/login",
    response_model=UserOut,
    dependencies=[Depends(limiter("login"))],
    responses={
        401: {"description": "E-posta veya parola hatalı."},
        403: {"description": "Parola doğru ama e-posta doğrulanmamış (`email_not_verified`)."},
    },
)
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user, token = service.authenticate(db, data.email, data.password, _client_ip(request))
    set_access_cookie(response, token)
    set_csrf_cookie(response)
    return user


@router.post(
    "/auth/logout",
    status_code=204,
    openapi_extra={"security": [BEARER, {**SESSION, **SESSION_CSRF}, {}]},
    responses={
        403: {
            "description": "Geçerli bir çerez oturumu var ama CSRF doğrulanamadı: oturum açık "
            "kalır, çerezler silinmez (başka siteden zorla çıkış yok)."
        }
    },
)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    bearer: str | None = Depends(oauth2),
):
    """Bu cihazdan çıkış. Geçerli jeton (çerezde CSRF doğrulanmışsa) yalnız BU oturum için iptal
    edilir (`sid`); kullanıcının diğer cihazları açık kalır (hepsi için `POST /auth/logout-all`).

    R4-X-014: CSRF doğrulanamazsa ve oturum hâlâ geçerliyse 403 döner, çerezlere dokunulmaz:
    sahte bir siteden gelen form isteği kullanıcıyı çıkışa zorlayamaz. Oturum zaten geçersizse
    (süresi dolmuş, iptal edilmiş, jeton yok) çerezler yine temizlenir (401 dönüp bırakmaz)."""
    request.state.renew_token = None  # çıkışta kayan oturum çerezi yeniden yazmaz
    try:
        check_csrf(request, bearer)
    except AppError:
        if live_session_user(request, db, bearer) is not None:
            raise
    else:
        service.revoke_session(db, bearer or request.cookies.get(ACCESS_COOKIE))
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.post("/auth/logout-all", status_code=204)
def logout_all(
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Tüm cihazlardan çıkış: kullanıcının bütün oturumları (bu cihaz dahil) düşer."""
    request.state.renew_token = None
    service.logout_everywhere(db, user)
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.get("/users/me", response_model=ProfileOut)
def me(
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if request.cookies.get(ACCESS_COOKIE) and not request.cookies.get(CSRF_COOKIE):
        set_csrf_cookie(response)  # CSRF çerezi düşmüşse oturum açıkken yeniden üretilir
    return _profile(db, user)


@router.patch("/users/me", response_model=ProfileOut)
def update_me(
    data: ProfileUpdate,
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if service.update_profile(db, user, data, _client_ip(request)):
        request.state.renew_token = None
        _start_session(
            request, response, user
        )  # e-posta değişti: bu oturum yenilenir, diğerleri düşer
    return _profile(db, user)


@router.post(
    "/users/me/password",
    status_code=204,
    responses={403: {"description": "Mevcut parola veya CSRF doğrulaması başarısız."}},
)
def change_password(
    data: PasswordChangeIn,
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Mevcut parolayı ister; diğer tüm oturumlar düşer, bu oturum yenilenir."""
    service.change_password(db, user, data.current_password, data.new_password, _client_ip(request))
    request.state.renew_token = None
    _start_session(request, response, user)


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


@router.post(
    "/auth/password-reset/request",
    response_model=StatusOut,
    status_code=202,
    dependencies=[Depends(limiter("reset"))],
)
def password_reset_request(data: PasswordResetRequestIn, db: Session = Depends(get_db)):
    """Hesap varsa e-postayla tek kullanımlık bağlantı gider. Yanıt her durumda aynıdır
    (hesap varlığı sızmaz)."""
    service.request_password_reset(db, data.email)
    return StatusOut()


@router.post(
    "/auth/password-reset/confirm",
    response_model=StatusOut,
    dependencies=[Depends(limiter("reset"))],
)
def password_reset_confirm(data: PasswordResetConfirmIn, db: Session = Depends(get_db)):
    service.confirm_password_reset(db, data.token, data.new_password)
    return StatusOut()


@router.post(
    "/auth/token",
    include_in_schema=True,
    responses={
        200: {"model": TokenOut},
        401: {"description": "E-posta veya parola hatalı."},
    },
    dependencies=[Depends(limiter("login"))],
)
def token(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """Yalnızca Swagger 'Authorize' ve API testleri için; üretimde kapalıdır (ADR-009)."""
    if get_settings().is_production:
        raise AppError(404, "not_found", "Bulunamadı")
    _, access = service.authenticate(
        db, form.username, form.password, request.client.host if request.client else None
    )
    return {"access_token": access, "token_type": "bearer"}
