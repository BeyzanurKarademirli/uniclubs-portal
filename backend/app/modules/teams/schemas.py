from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.validation import InputModel

Competition = Literal["TÜBİTAK", "TEKNOFEST", "Diğer"]


class TeamCreate(InputModel):
    title: str = Field(min_length=2, max_length=200)
    competition: Competition = "Diğer"
    description: str = Field(default="", max_length=3000)
    needed_roles: list[str] = Field(default_factory=list, max_length=10)
    needed_count: int = Field(default=1, ge=1, le=20)

    @field_validator("needed_roles")
    @classmethod
    def _roles(cls, v: list[str]) -> list[str]:
        """Roller virgülle saklanır (needed_roles String(300)): rol adındaki virgül listeyi
        bölmesin, her rol ≤ 50 karakter, birleşik metin ≤ 300 karakter (aksi 500 verirdi)."""
        roles = [r.replace(",", " ").strip() for r in v if r.replace(",", "").strip()]
        if any(len(r) > 50 for r in roles):
            raise ValueError("Her rol en fazla 50 karakter olabilir")
        if len(",".join(roles)) > 300:
            raise ValueError("Roller toplamda en fazla 300 karakter olabilir")
        return roles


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


class JoinIn(InputModel):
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
