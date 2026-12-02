from datetime import date, datetime, time

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.patch import blank_to_none
from app.core.validation import InputModel, Password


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


class StudentCreate(InputModel):
    email: EmailStr
    password: Password = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=150)
    student_id: str | None = Field(default=None, max_length=30)
    department: str = Field(default="General", max_length=100)
    faculty: str = Field(default="", max_length=100)
    grade: int | None = Field(default=None, ge=1, le=8)

    _sid = field_validator("student_id")(blank_to_none)


class StudentUpdate(InputModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    student_id: str | None = Field(default=None, max_length=30)
    department: str | None = Field(default=None, max_length=100)
    faculty: str | None = Field(default=None, max_length=100)
    grade: int | None = Field(default=None, ge=1, le=8)

    _sid = field_validator("student_id")(blank_to_none)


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


class UserCounts(BaseModel):
    total: int
    students: int
    club_managers: int
    admins: int


class ApprovalCounts(BaseModel):
    total: int
    approved: int
    pending: int


class RecentRegistration(BaseModel):
    student: str
    event: str
    registered_at: datetime


class AdminStats(BaseModel):
    users: UserCounts
    clubs: ApprovalCounts
    events: ApprovalCounts
    registrations: int
    attendances: int
    certificates: int
    recent_registrations: list[RecentRegistration]


class PendingClub(BaseModel):
    id: int
    name: str
    category: str


class PendingEvent(BaseModel):
    id: int
    title: str
    club_id: int
    club_name: str | None = None
    event_date: date
    event_time: time


class PendingOut(BaseModel):
    clubs: list[PendingClub]
    events: list[PendingEvent]
