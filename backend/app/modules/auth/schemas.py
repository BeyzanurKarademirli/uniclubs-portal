from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.patch import blank_to_none
from app.core.validation import InputModel, Password


class RegisterIn(InputModel):
    email: EmailStr
    password: Password = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=150)
    student_id: str | None = Field(default=None, max_length=30)
    department: str = Field(default="General", max_length=100)
    faculty: str = Field(default="", max_length=100)

    _sid = field_validator("student_id")(blank_to_none)


class LoginIn(InputModel):
    email: EmailStr
    # BİLİNÇLİ: bcrypt bayt sınırı (72) burada denetlenmez; yalnızca karakter üst sınırı var.
    # Eski sürümde 72 bayttan uzun parolayla kayıt olmuş kullanıcılar girebilsin diye giriş
    # şeması, kayıt/parola değişimi şemalarından (bayt sınırı var) daha gevşektir.
    password: str = Field(max_length=72)


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    role: str


class ProfileOut(BaseModel):
    id: int
    email: str
    role: str
    full_name: str | None = None
    student_id: str | None = None
    department: str | None = None
    faculty: str | None = None
    grade: int | None = None
    # Kulüp yöneticisinin yönettiği kulüp (ön yüz kulüp panelini buna göre açar); diğerlerinde None
    managed_club_id: int | None = None
    # E-posta doğrulaması açıkken onay bekleyen yeni adres (onaylanınca `email` olur)
    pending_email: str | None = None


class ProfileUpdate(InputModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    email: EmailStr | None = None
    # e-posta değişimi mevcut parolayı ister (oturum çalınsa da hesap devralınamaz)
    current_password: str | None = Field(default=None, max_length=72)
    student_id: str | None = Field(default=None, max_length=30)
    department: str | None = Field(default=None, max_length=100)
    faculty: str | None = Field(default=None, max_length=100)
    grade: int | None = Field(default=None, ge=1, le=8)


class PasswordChangeIn(InputModel):
    current_password: str = Field(max_length=72)
    new_password: Password = Field(min_length=8, max_length=72)


class PasswordResetRequestIn(InputModel):
    email: EmailStr


class PasswordResetConfirmIn(InputModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: Password = Field(min_length=8, max_length=72)


class StatusOut(BaseModel):
    status: Literal["ok"] = "ok"


class RegisterAcceptedOut(BaseModel):
    """Doğrulama açıkken kaydın SABİT yanıtı: hesap var olsun olmasın aynıdır (D-023)."""

    status: Literal["verification_sent"] = "verification_sent"
    message: str


class VerifyEmailConfirmIn(InputModel):
    token: str = Field(min_length=20, max_length=200)


class VerifyEmailResendIn(InputModel):
    email: EmailStr
