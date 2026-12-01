from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Competition = Literal["TÜBİTAK", "TEKNOFEST", "Diğer"]


class TeamCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    competition: Competition = "Diğer"
    description: str = Field(default="", max_length=3000)
    needed_roles: list[str] = Field(default_factory=list, max_length=10)
    needed_count: int = Field(default=1, ge=1, le=20)


class TeamOut(BaseModel):
    id: int
    title: str
    competition: str
    description: str
    needed_roles: list[str]
    needed_count: int
    accepted_count: int
    status: str
    owner_name: str
    created_at: datetime
    # yalnızca ilan sahibi ve kabul edilenlere dolu gelir (FR-32)
    contact_email: str | None = None
    members: list[str] | None = None
    is_owner: bool = False  # B7: ön yüz "Sahibi" görünümünü buna göre açar
    my_request_status: str | None = None  # görüntüleyenin isteği: pending|approved|rejected|null


class TeamPage(BaseModel):
    items: list[TeamOut]
    total: int
    page: int
    size: int


class JoinIn(BaseModel):
    message: str = Field(default="", max_length=1000)


class TeamJoinPendingOut(BaseModel):
    status: Literal["pending"]


class TeamJoinApprovedOut(BaseModel):
    status: Literal["approved"]


class TeamJoinRejectedOut(BaseModel):
    status: Literal["rejected"]


class JoinRequestOut(BaseModel):
    id: int
    team_id: int
    student_id: int
    student_name: str
    message: str
    status: str
    applied_at: datetime
