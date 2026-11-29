from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.modules.clubs.models import CORE_TEAM_DEPARTMENTS  # noqa: F401


class MemberOut(BaseModel):
    student_id: int
    full_name: str
    department: str
    status: str


class CoreApplyIn(BaseModel):
    department: str


class CoreApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    club_id: int
    student_id: int
    department: str
    status: str


class MyCoreApplicationOut(BaseModel):
    id: int
    club_id: int
    club_name: str
    department: str
    status: str  # pending | approved | rejected
    applied_at: datetime
