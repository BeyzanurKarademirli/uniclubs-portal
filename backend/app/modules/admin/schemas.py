from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class StudentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    full_name: str
    student_id: str | None
    department: str
    faculty: str
    grade: int | None
    email: str
    year: int | None
    role: str = "student"  # student | club_manager (B10)

    @model_validator(mode="before")
    @classmethod
    def _role(cls, obj):
        user = getattr(obj, "user", None)
        if user is not None and not isinstance(obj, dict):
            return {
                **{k: getattr(obj, k) for k in cls.model_fields if k != "role"},
                "role": user.role,
            }
        return obj


class StudentCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=150)
    student_id: str | None = Field(default=None, max_length=30)
    department: str = "General"
    faculty: str = ""
    grade: int | None = Field(default=None, ge=1, le=8)


class StudentUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    student_id: str | None = Field(default=None, max_length=30)
    department: str | None = None
    faculty: str | None = None
    grade: int | None = Field(default=None, ge=1, le=8)


class StudentPage(BaseModel):
    items: list[StudentOut]
    total: int
    page: int
    size: int


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: int | None
    actor_email: str | None = None
    action: str
    target_type: str
    target_id: int | None
    target_repr: str
    ip_address: str | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditOut]
    total: int
    page: int
    size: int
