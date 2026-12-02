from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.validation import InputModel
from app.modules.clubs.models import CORE_TEAM_DEPARTMENTS  # noqa: F401


class MembershipJoinOut(BaseModel):
    status: Literal["approved"]


class MemberOut(BaseModel):
    student_id: int
    full_name: str
    department: str
    status: str


class CoreApplyIn(InputModel):
    department: str = Field(max_length=50)


class CoreApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    club_id: int
    student_id: int
    department: str  # başvurulan birim (Event, Design ...)
    status: str
    applied_at: datetime | None = None
    # Kulüp yöneticisinin başvuru listesinde doldurulur (onay/red ekranı için)
    student_name: str = ""
    student_department: str = ""


class MyCoreApplicationOut(BaseModel):
    id: int
    club_id: int
    club_name: str
    department: str
    status: str  # pending | approved | rejected
    applied_at: datetime
