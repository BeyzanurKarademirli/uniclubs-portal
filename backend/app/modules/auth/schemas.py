from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.patch import blank_to_none


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=150)
    student_id: str | None = Field(default=None, max_length=30)
    department: str = "General"
    faculty: str = ""

    _sid = field_validator("student_id")(blank_to_none)


class LoginIn(BaseModel):
    email: EmailStr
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


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    email: EmailStr | None = None
    student_id: str | None = Field(default=None, max_length=30)
    department: str | None = None
    faculty: str | None = None
    grade: int | None = Field(default=None, ge=1, le=8)
