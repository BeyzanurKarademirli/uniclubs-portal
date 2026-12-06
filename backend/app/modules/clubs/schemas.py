from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator

from app.core.validation import DESCRIPTION_MAX, InputModel, Password, url_len


def _http_only(v):
    if v is not None and str(v).split(":", 1)[0] not in ("http", "https"):
        raise ValueError("Yalnızca http/https")
    return v


class ClubOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    logo: str | None
    category: str
    is_active: bool
    is_approved: bool
    is_recruiting: bool
    is_core_team_recruiting: bool
    website_url: str | None
    member_count: int = 0
    is_member: bool | None = None  # giriş yapmış öğrenci için; ziyaretçide null
    manager_email: str | None = None  # yalnızca sistem yöneticisine dolu


class ClubCreate(InputModel):
    name: str = Field(min_length=2, max_length=150)
    description: str = Field(default="", max_length=DESCRIPTION_MAX)
    category: str = Field(default="General", min_length=1, max_length=60)
    website_url: HttpUrl | None = None
    manager_email: EmailStr
    # Verilirse yeni yönetici hesabı açılır; boş bırakılırsa bu e-postayla kayıtlı
    # var olan hesap yönetici yapılır (FR-06, B6).
    manager_password: Password | None = Field(default=None, min_length=8, max_length=72)

    _chk = field_validator("website_url")(_http_only)
    _len = field_validator("website_url")(url_len(500))


class ClubUpdate(InputModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    category: str | None = Field(default=None, min_length=1, max_length=60)
    website_url: HttpUrl | None = None
    is_recruiting: bool | None = None
    is_core_team_recruiting: bool | None = None
    is_active: bool | None = None

    _chk = field_validator("website_url")(_http_only)
    _len = field_validator("website_url")(url_len(500))


class ManagerAssignIn(InputModel):
    email: EmailStr


class Page(BaseModel):
    items: list[ClubOut]
    total: int
    page: int
    size: int
